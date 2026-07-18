import sys
from dataclasses import dataclass


@dataclass
class Peer:
    ticker: str
    name: str
    country: str
    currency: str
    market_cap: float
    total_debt: float
    cash: float
    total_assets: float | None
    total_liabilities: float | None
    ebitda: float | None
    ev: float
    ev_ebitda: float | None
    year_used: str  # "current" or "prior"
    excluded: bool
    exclude_reason: str | None
    industry: str = ""


def compute_ebitda(operating_income: float | None, depreciation_amortization: float | None) -> float | None:
    """Returns operating_income + D&A, or just operating_income if D&A is
    unavailable. Returns None if operating_income itself is unavailable."""
    if operating_income is None:
        return None
    if depreciation_amortization is None:
        return operating_income
    return operating_income + depreciation_amortization


def compute_ev(market_cap: float, total_debt: float, cash: float) -> float:
    return market_cap + total_debt - cash


def build_peer(
    ticker: str,
    name: str,
    country: str,
    currency: str,
    market_cap: float,
    financials: dict,
    industry: str = "",
    financial_currency: str | None = None,
) -> Peer:
    """Builds a Peer from raw financial figures (in the shape returned by
    dart_client.extract_financials / yf_client.get_financials), applying the
    negative-EBITDA fallback rule:
      - if current-year EBITDA < 0, use prior-year EBITDA instead
      - if prior-year EBITDA is also < 0 or unavailable, exclude the peer
    EV is always computed from current-year total_debt/cash.

    `financial_currency` is the currency `financials` is denominated in. When
    it differs from `currency` (the currency market_cap is quoted in) the peer
    is excluded: EV would add figures in two currencies, so the resulting
    multiple is arithmetically meaningless. Pass "UNKNOWN" when the reporting
    currency can't be determined — unverifiable peers are excluded too, rather
    than silently skewing the peer average. Passing None skips the check.
    """
    total_debt = financials["total_debt"]["current"] or 0.0
    cash = financials["cash_and_equivalents"]["current"] or 0.0
    ev = compute_ev(market_cap, total_debt, cash)

    current_da = financials["depreciation_amortization"]["current"]
    prior_da = financials["depreciation_amortization"]["prior"]
    current_ebitda = compute_ebitda(financials["operating_income"]["current"], current_da)

    year_used = "current"
    ebitda = current_ebitda
    excluded = False
    exclude_reason = None
    da_used = current_da

    if ebitda is None or ebitda < 0:
        prior_ebitda = compute_ebitda(financials["operating_income"]["prior"], prior_da)
        if prior_ebitda is None or prior_ebitda < 0:
            excluded = True
            exclude_reason = "2개년 연속 EBITDA 적자"
            ebitda = current_ebitda
            year_used = "current"
            da_used = current_da
        else:
            ebitda = prior_ebitda
            year_used = "prior"
            da_used = prior_da

    if da_used is None:
        print(
            f"경고: {ticker} {year_used}년도 감가상각비 데이터 없음, "
            "영업이익만으로 EBITDA 근사",
            file=sys.stderr,
        )

    if financial_currency is not None and financial_currency != currency:
        excluded = True
        exclude_reason = (
            f"통화 불일치: 시가총액 {currency} vs 재무제표 {financial_currency}"
        )

    ev_ebitda = None if (excluded or ebitda is None or ebitda == 0) else ev / ebitda

    return Peer(
        ticker=ticker,
        name=name,
        country=country,
        currency=currency,
        market_cap=market_cap,
        total_debt=total_debt,
        cash=cash,
        total_assets=financials["total_assets"]["current"],
        total_liabilities=financials["total_liabilities"]["current"],
        ebitda=ebitda,
        ev=ev,
        ev_ebitda=ev_ebitda,
        year_used=year_used,
        excluded=excluded,
        exclude_reason=exclude_reason,
        industry=industry,
    )


@dataclass
class TargetValuation:
    corp_name: str
    ticker: str
    industry: str
    peer_count_used: int
    average_ev_ebitda: float
    target_ebitda: float
    implied_ev: float
    target_net_debt: float
    implied_equity_value: float


def average_ev_ebitda(peers: list[Peer]) -> float:
    """Arithmetic mean of ev_ebitda across non-excluded peers.

    Raises ValueError if no valid peers remain.
    """
    valid = [p.ev_ebitda for p in peers if not p.excluded and p.ev_ebitda is not None]
    if not valid:
        raise ValueError("No valid peers with a computable EV/EBITDA multiple")
    return sum(valid) / len(valid)


def value_target(
    corp_name: str,
    ticker: str,
    industry: str,
    peers: list[Peer],
    target_ebitda: float,
    target_total_debt: float,
    target_cash: float,
) -> TargetValuation:
    avg_multiple = average_ev_ebitda(peers)
    implied_ev = avg_multiple * target_ebitda
    target_net_debt = target_total_debt - target_cash
    implied_equity_value = implied_ev - target_net_debt
    peer_count_used = sum(1 for p in peers if not p.excluded)

    return TargetValuation(
        corp_name=corp_name,
        ticker=ticker,
        industry=industry,
        peer_count_used=peer_count_used,
        average_ev_ebitda=avg_multiple,
        target_ebitda=target_ebitda,
        implied_ev=implied_ev,
        target_net_debt=target_net_debt,
        implied_equity_value=implied_equity_value,
    )
