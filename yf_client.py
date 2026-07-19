import yfinance as yf


class YfDataError(Exception):
    pass


def to_yf_ticker(stock_code: str, market: str = "KS") -> str:
    """Converts a 6-digit Korean stock code into a yfinance ticker symbol.

    market: "KS" for KOSPI, "KQ" for KOSDAQ.
    """
    return f"{stock_code}.{market}"


def get_sector_industry(ticker: str) -> dict:
    """Returns {"sector": str, "industry": str} for the given yfinance ticker.

    Raises YfDataError if sector/industry info is unavailable.
    """
    info = yf.Ticker(ticker).info
    sector = info.get("sector")
    industry = info.get("industry")
    if not sector or not industry:
        raise YfDataError(f"No sector/industry info available for ticker {ticker}")
    return {"sector": sector, "industry": industry}


def get_market_cap(ticker: str) -> float:
    """Returns the market capitalization for the given ticker.

    Raises YfDataError if market cap is unavailable.
    """
    info = yf.Ticker(ticker).info
    market_cap = info.get("marketCap")
    if market_cap is None:
        raise YfDataError(f"No market cap available for ticker {ticker}")
    return float(market_cap)


def get_currency(ticker: str) -> str:
    """Returns the reporting currency code (e.g. "USD", "KRW") for the given
    ticker, or "UNKNOWN" if yfinance has no currency info for it."""
    info = yf.Ticker(ticker).info
    return info.get("currency") or "UNKNOWN"


def get_business_summary(ticker: str) -> str:
    """Returns the yfinance "longBusinessSummary" for the given ticker, or ""
    if unavailable."""
    info = yf.Ticker(ticker).info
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
    info = yf.Ticker(ticker).info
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


def screen_peers(sector: str, count: int, exclude_ticker: str) -> list[dict]:
    """Screens for the top `count` distinct companies by market cap within
    `sector` (a broad yfinance sector such as "Technology" — broader than
    the narrower `industry` classification, which can incorrectly split a
    company's true competitors into a different industry bucket), excluding
    `exclude_ticker` (the target company itself) and deduplicating multiple
    listings of the same company (cross-listed tickers, preferred vs common
    shares) down to their highest-market-cap listing.

    Returns a list of dicts: {"ticker": str, "market_cap": float, "country": str}
    ordered by market cap descending. May return fewer than `count` items if
    the screener has fewer distinct-company matches.
    """
    query = yf.EquityQuery("eq", ["sector", sector])
    response = yf.screen(query, sortField="intradaymarketcap", sortAsc=False, size=count + 1)
    quotes = response.get("quotes", [])

    peers = []
    seen_companies = set()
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
        "operating_income": _two_year_row(income_stmt, "Operating Income"),
        "depreciation_amortization": _two_year_row(cashflow, "Depreciation And Amortization"),
    }


def get_depreciation_amortization(ticker: str, fiscal_year: str) -> dict:
    """Returns {"current": float|None, "prior": float|None} depreciation and
    amortization from yfinance's cash flow statement for `fiscal_year` and the
    year before it.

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
    }


def _amount_for_year(df, row_name: str, year: int) -> float | None:
    """Returns the value of `row_name` in the column whose fiscal year-end
    falls in `year`, or None if the row or that year is missing."""
    if df is None or df.empty or row_name not in df.index:
        return None
    row = df.loc[row_name]
    for column, value in row.items():
        if getattr(column, "year", None) != year:
            continue
        return None if value is None or _is_nan(value) else float(value)
    return None


def _two_year_row(df, row_name: str) -> dict:
    """Extracts the current and prior year value of `row_name` from a
    yfinance financial statement DataFrame (rows=line items, columns=
    fiscal year-end dates, most recent first). Returns None for a year
    when the row or column is missing.
    """
    if df is None or df.empty or row_name not in df.index:
        return {"current": None, "prior": None}
    row = df.loc[row_name]
    current = row.iloc[0] if len(row) > 0 else None
    prior = row.iloc[1] if len(row) > 1 else None
    return {
        "current": float(current) if current is not None and not _is_nan(current) else None,
        "prior": float(prior) if prior is not None and not _is_nan(prior) else None,
    }


def _is_nan(value) -> bool:
    try:
        return value != value  # NaN check without importing math/pandas
    except TypeError:
        return False
