import functools

import yfinance as yf

from parallel import map_concurrently


class YfDataError(Exception):
    pass


@functools.lru_cache(maxsize=None)
def _info(ticker: str) -> dict:
    """Returns yfinance's `.info` payload for `ticker`, fetched at most once
    per process.

    A single valuation touches the same ticker from several angles — sector,
    market cap, reporting currency, business summary — and a peer that
    survives similarity ranking is looked up again to build its Peer. Each of
    those is one HTTP round-trip against the same payload, so they are
    memoized rather than refetched. Call `clear_info_cache()` to drop it.
    """
    return yf.Ticker(ticker).info


def clear_info_cache() -> None:
    """Drops the memoized `.info` payloads. Tests use this to keep cases
    independent; a CLI run is short-lived enough not to need it."""
    _info.cache_clear()


def to_yf_ticker(stock_code: str, market: str = "KS") -> str:
    """Converts a 6-digit Korean stock code into a yfinance ticker symbol.

    market: "KS" for KOSPI, "KQ" for KOSDAQ.
    """
    return f"{stock_code}.{market}"


def get_sector_industry(ticker: str) -> dict:
    """Returns {"sector": str, "industry": str} for the given yfinance ticker.

    Raises YfDataError if sector/industry info is unavailable.
    """
    info = _info(ticker)
    sector = info.get("sector")
    industry = info.get("industry")
    if not sector or not industry:
        raise YfDataError(f"No sector/industry info available for ticker {ticker}")
    return {"sector": sector, "industry": industry}


def get_market_cap(ticker: str) -> float:
    """Returns the market capitalization for the given ticker.

    Raises YfDataError if market cap is unavailable.
    """
    info = _info(ticker)
    market_cap = info.get("marketCap")
    if market_cap is None:
        raise YfDataError(f"No market cap available for ticker {ticker}")
    return float(market_cap)


def get_currency(ticker: str) -> str:
    """Returns the reporting currency code (e.g. "USD", "KRW") for the given
    ticker, or "UNKNOWN" if yfinance has no currency info for it."""
    info = _info(ticker)
    return info.get("currency") or "UNKNOWN"


def get_business_summary(ticker: str) -> str:
    """Returns the yfinance "longBusinessSummary" for the given ticker, or ""
    if unavailable."""
    info = _info(ticker)
    return info.get("longBusinessSummary") or ""


def get_ticker_info(ticker: str) -> dict:
    """Returns {"market_cap": float, "currency": str, "financial_currency": str,
    "name": str} for the given ticker, fetching yfinance's `.info` payload only
    once.

    "currency" is the currency the shares trade in (so market cap is quoted in
    it), while "financial_currency" is the currency the company reports its
    financial statements in. These differ on cross-listings — Apple on the
    Colombian exchange quotes in COP but still reports in USD — and mixing the
    two produces a meaningless EV/EBITDA multiple.

    Raises YfDataError if market cap is unavailable. Both currencies default to
    "UNKNOWN" and name falls back to the ticker symbol itself when yfinance
    has no long/short name for it.
    """
    info = _info(ticker)
    market_cap = info.get("marketCap")
    if market_cap is None:
        raise YfDataError(f"No market cap available for ticker {ticker}")
    currency = info.get("currency") or "UNKNOWN"
    financial_currency = info.get("financialCurrency") or "UNKNOWN"
    name = info.get("longName") or info.get("shortName") or ticker
    return {
        "market_cap": float(market_cap),
        "currency": currency,
        "financial_currency": financial_currency,
        "name": name,
    }


def _country_from_market(market: str | None) -> str:
    """Extracts a country code from yfinance's screener "market" field
    (e.g. "kr_market" -> "KR"). The screener's "region" field is NOT usable
    for this: it always echoes back the request's own default region
    parameter ("US"), not the equity's actual country. Returns "UNKNOWN" if
    market is missing or doesn't match the expected "<code>_market" shape.
    """
    if not market or not market.endswith("_market"):
        return "UNKNOWN"
    code = market[: -len("_market")]
    return code.upper() if code else "UNKNOWN"


def _company_dedup_key(quote: dict) -> str:
    """Returns a key identifying the underlying company for a screener quote,
    so cross-listed tickers of the same company (different exchanges,
    preferred vs common shares) can be deduplicated. Falls back to the
    ticker symbol when no company name is available, so unnamed quotes are
    never merged with each other.
    """
    name = quote.get("longName") or quote.get("shortName")
    return name if name else quote.get("symbol", "")


PEER_REGIONS = ("us", "kr", "jp", "tw", "cn", "nl", "in")


def _is_currency_consistent(quote: dict) -> bool:
    """True when a listing's quote currency matches the currency its issuer
    reports financials in.

    Cross-listings fail this: a CEDEAR on Buenos Aires quotes in ARS while
    Intel still reports in USD, so its market cap and its financials cannot be
    combined into an EV. Such listings are excluded during valuation anyway —
    dropping them at screen time stops them from crowding the primary listing
    out of the candidate pool.
    """
    currency = quote.get("currency")
    return bool(currency) and currency == quote.get("financialCurrency")


def _screen_region(sector: str, region: str, count: int) -> list[dict]:
    """Returns the currency-consistent quotes for `sector` in a single
    `region`, highest market cap first."""
    query = yf.EquityQuery("and", [
        yf.EquityQuery("eq", ["sector", sector]),
        yf.EquityQuery("eq", ["region", region]),
    ])
    response = yf.screen(query, sortField="intradaymarketcap", sortAsc=False, size=count + 1)
    return [q for q in response.get("quotes", []) if _is_currency_consistent(q)]


def _interleave(groups: list[list[dict]]) -> list[dict]:
    """Flattens per-region quote lists round-robin, so the pool reflects every
    market rather than being filled by whichever one is listed first."""
    merged = []
    for rank in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if rank < len(group):
                merged.append(group[rank])
    return merged


def screen_peers(
    sector: str,
    count: int,
    exclude_ticker: str,
    exclude_company: str = "",
    regions: tuple[str, ...] = PEER_REGIONS,
) -> list[dict]:
    """Screens each region in `regions` for the largest companies in `sector`
    (a broad yfinance sector such as "Technology" — broader than the narrower
    `industry` classification, which can incorrectly split a company's true
    competitors into a different industry bucket) and merges them into a
    single candidate pool of up to `count` companies.

    Screening per region rather than globally is what makes the ranking
    meaningful: the screener sorts on raw market cap without normalizing
    currency, so one global query returns whichever markets quote in the
    largest numbers — Samsung's 1,674,473,665,200,128 KRW outranks NVIDIA's
    4,912,260,841,472 USD, burying every US company thousands of rows deep.
    Within a region the quotes share a currency, so the ordering holds.

    `exclude_ticker` (the target company itself) is dropped along with every
    other listing of `exclude_company`, as are listings
    whose quote and reporting currencies disagree, and multiple listings of
    the same company (cross-listed tickers, preferred vs common shares) are
    deduplicated down to their highest-market-cap listing.

    Returns a list of dicts: {"ticker": str, "market_cap": float, "country": str}.
    May return fewer than `count` items if the screener has fewer matches.
    """
    quotes = _interleave(
        map_concurrently(lambda region: _screen_region(sector, region, count), regions)
    )

    peers = []
    # Seeded with the target's own company so its other listings — notably a
    # Korean preferred share, which carries the same company name as the
    # common share — can't come back as a peer and be valued against itself.
    # `exclude_company` is what makes this hold in general: reading the name
    # off the target's own screened quote only works while the target ranks
    # into the pool, which a KOSDAQ target, or one outside `regions`, never
    # does — leaving the guard weakest where it matters most.
    seen_companies = {
        _company_dedup_key(q) for q in quotes if q.get("symbol") == exclude_ticker
    }
    if exclude_company:
        seen_companies.add(exclude_company)
    for quote in quotes:
        ticker = quote.get("symbol")
        if not ticker or ticker == exclude_ticker:
            continue
        company_key = _company_dedup_key(quote)
        if company_key in seen_companies:
            continue
        seen_companies.add(company_key)
        peers.append({
            "ticker": ticker,
            "market_cap": float(quote.get("marketCap", 0)),
            "country": _country_from_market(quote.get("market")),
        })
        if len(peers) == count:
            break
    return peers


def get_financials(ticker: str) -> dict:
    """Returns standardized financial figures for the current and prior
    fiscal year from yfinance, in the same shape as
    dart_client.extract_financials's return value.
    """
    t = yf.Ticker(ticker)
    balance_sheet = t.balance_sheet
    income_stmt = t.income_stmt
    cashflow = t.cashflow

    return {
        "total_assets": _two_year_row(balance_sheet, "Total Assets"),
        "total_liabilities": _two_year_row(balance_sheet, "Total Liabilities Net Minority Interest"),
        "cash_and_equivalents": _two_year_row(balance_sheet, "Cash And Cash Equivalents"),
        "total_debt": _two_year_row(balance_sheet, "Total Debt"),
        "operating_income": _three_year_row(income_stmt, "Operating Income"),
        "depreciation_amortization": _three_year_row(cashflow, "Depreciation And Amortization"),
    }


def get_depreciation_amortization(ticker: str, fiscal_year: str) -> dict:
    """Returns {"current": float|None, "prior": float|None, "prior2": float|None}
    depreciation and amortization from yfinance's cash flow statement for
    `fiscal_year` and the two years before it — the whole window EBITDA is
    normalized over, since Korean filers leave D&A out of DART entirely.

    Used to fill the gap left by DART, whose statements roll D&A into a single
    aggregate 조정 line for filers such as Samsung Electronics — leaving EBITDA
    to silently collapse to operating income. Columns are matched on their
    fiscal year rather than by position, since yfinance's most recent column
    isn't necessarily the year DART was queried for. Returns None for a year
    that yfinance doesn't cover.
    """
    cashflow = yf.Ticker(ticker).cashflow
    year = int(fiscal_year)
    return {
        "current": _amount_for_year(cashflow, "Depreciation And Amortization", year),
        "prior": _amount_for_year(cashflow, "Depreciation And Amortization", year - 1),
        "prior2": _amount_for_year(cashflow, "Depreciation And Amortization", year - 2),
    }


def _statement_row(df, row_name: str):
    """Returns the `row_name` row of a yfinance statement DataFrame, or None
    when the frame or that line item is absent."""
    if df is None or df.empty or row_name not in df.index:
        return None
    return df.loc[row_name]


def _amount(value) -> float | None:
    """Coerces a statement cell to float, treating missing and NaN alike as
    "not reported"."""
    return None if value is None or _is_nan(value) else float(value)


def _amount_for_year(df, row_name: str, year: int) -> float | None:
    """Returns the value of `row_name` in the column whose fiscal year-end
    falls in `year`, or None if the row or that year is missing."""
    row = _statement_row(df, row_name)
    if row is None:
        return None
    for column, value in row.items():
        if getattr(column, "year", None) == year:
            return _amount(value)
    return None


def _three_year_row(df, row_name: str) -> dict:
    """Like `_two_year_row`, plus the year before those two.

    Income-statement and cash-flow lines need the third year so EBITDA can be
    normalized across a cycle rather than read off whichever year happens to
    be most recent.
    """
    years = _two_year_row(df, row_name)
    row = _statement_row(df, row_name)
    years["prior2"] = _amount(row.iloc[2]) if row is not None and len(row) > 2 else None
    return years


def _two_year_row(df, row_name: str) -> dict:
    """Extracts the current and prior year value of `row_name` from a
    yfinance financial statement DataFrame (rows=line items, columns=
    fiscal year-end dates, most recent first). Returns None for a year
    when the row or column is missing.
    """
    row = _statement_row(df, row_name)
    if row is None:
        return {"current": None, "prior": None}
    return {
        "current": _amount(row.iloc[0]) if len(row) > 0 else None,
        "prior": _amount(row.iloc[1]) if len(row) > 1 else None,
    }


def _is_nan(value) -> bool:
    try:
        return value != value  # NaN check without importing math/pandas
    except TypeError:
        return False
