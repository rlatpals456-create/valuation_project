import statistics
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
    # Kept for financial-profile ranking, which compares peers on growth and
    # capital intensity rather than on the multiple they already produce.
    # These stay single-year even though `ebitda` is normalized: a growth rate
    # measured from one year to a three-year mean would not be a growth rate.
    ebitda_current: float | None = None
    ebitda_prior: float | None = None
    da: float | None = None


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


NORMALIZATION_YEARS = ("current", "prior", "prior2")


def normalized_ebitda(financials: dict) -> float | None:
    """Returns mid-cycle EBITDA: the mean of EBITDA across the three reported
    years. Returns None if any year is missing.

    A single year's earnings is wherever the cycle happens to sit, and in
    semiconductors that is a swing of several times over — SK hynix filed
    +47.2tn, +23.5tn and -7.7tn KRW of operating income across three years.
    Read off the latest year alone, the multiple falls exactly when earnings
    peak, so the richest moment in the cycle reads as the cheapest.

    The loss year is averaged in rather than skipped: a trough is part of the
    cycle being normalized, not an anomaly to route around.

    None rather than a shorter average, because a peer normalized over two
    years produces a multiple that cannot be compared with one normalized
    over three.
    """
    operating_income = financials["operating_income"]
    depreciation = financials["depreciation_amortization"]
    yearly = []
    for year in NORMALIZATION_YEARS:
        ebitda = compute_ebitda(operating_income.get(year), depreciation.get(year))
        if ebitda is None:
            return None
        yearly.append(ebitda)
    return sum(yearly) / len(yearly)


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
    normalization rule: EBITDA is the mean of the three reported years, so
    the multiple reflects mid-cycle earnings rather than whichever year was
    filed most recently. A peer is excluded when those three years average to
    a loss, or when three years cannot be assembled at all. EV is always
    computed from current-year total_debt/cash, since EV is measured today.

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
    prior_ebitda_reported = compute_ebitda(financials["operating_income"]["prior"], prior_da)

    ebitda = normalized_ebitda(financials)
    year_used = "3개년 평균"
    excluded = False
    exclude_reason = None

    if ebitda is None:
        excluded = True
        exclude_reason = "3개년 실적을 확보하지 못해 정규화 불가"
        ebitda = current_ebitda
        year_used = "current"
    elif ebitda < 0:
        excluded = True
        exclude_reason = "3개년 평균 EBITDA 적자"

    if current_da is None:
        print(
            f"경고: {ticker} 감가상각비 데이터 없음, 영업이익만으로 EBITDA 근사",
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
        ebitda_current=current_ebitda,
        ebitda_prior=prior_ebitda_reported,
        da=current_da,
    )


# Above this, the middle half of the peer multiples already spans more than
# half the median — the peers disagree too much for a single multiple to mean
# anything, and the valuation must be read as a range instead of a number.
HIGH_DISPERSION = 0.5


@dataclass
class TargetValuation:
    corp_name: str
    ticker: str
    industry: str
    peer_count_used: int
    average_ev_ebitda: float
    median_ev_ebitda: float
    q1_ev_ebitda: float
    q3_ev_ebitda: float
    dispersion: float
    target_ebitda: float
    implied_ev: float
    target_net_debt: float
    implied_equity_value: float
    implied_equity_value_low: float
    implied_equity_value_high: float

    @property
    def dispersion_is_high(self) -> bool:
        return self.dispersion > HIGH_DISPERSION

    @property
    def dispersion_warning(self) -> str | None:
        """The one wording of the "these peers disagree too much" caveat, so
        the workbook and the console can't drift apart on it."""
        if not self.dispersion_is_high:
            return None
        return (
            f"동종기업 배수 분산이 큽니다 "
            f"(사분위 범위 / 중앙값 = {self.dispersion:.2f}). "
            f"중앙값 {self.median_ev_ebitda:.2f}배 기준 추정치보다 "
            f"가치 범위 {self.implied_equity_value_low:,.0f} ~ "
            f"{self.implied_equity_value_high:,.0f}를 근거로 판단하십시오."
        )


def _valid_multiples(peers: list[Peer]) -> list[float]:
    valid = [p.ev_ebitda for p in peers if not p.excluded and p.ev_ebitda is not None]
    if not valid:
        raise ValueError("No valid peers with a computable EV/EBITDA multiple")
    return valid


def average_ev_ebitda(peers: list[Peer]) -> float:
    """Arithmetic mean of ev_ebitda across non-excluded peers.

    Reported for reference only. The mean is not used to value the target: a
    single high-growth peer pulls it far above the rest, and peer multiples in
    a sector routinely span an order of magnitude.

    Raises ValueError if no valid peers remain.
    """
    valid = _valid_multiples(peers)
    return sum(valid) / len(valid)


def _quartiles(sorted_multiples: list[float]) -> tuple[float, float, float]:
    """Returns (q1, median, q3). A single multiple has no quartiles to speak
    of, so it stands in for all three."""
    if len(sorted_multiples) == 1:
        only = sorted_multiples[0]
        return only, only, only
    q1, median, q3 = statistics.quantiles(sorted_multiples, n=4, method="inclusive")
    return q1, median, q3


def multiple_stats(peers: list[Peer]) -> dict:
    """Summarizes the non-excluded peers' EV/EBITDA multiples as
    {"count", "mean", "median", "q1", "q3"}.

    The median is the representative multiple because the distribution is
    right-skewed: within one correctly-identified sector, a foundry, a memory
    maker and an equipment supplier are priced on different growth and capital
    intensity, so the mean tracks whichever peer is most richly valued rather
    than the centre of the set.

    With a single valid peer there are no quartiles, so its own multiple
    stands in for all three.

    Raises ValueError if no valid peers remain.
    """
    valid = sorted(_valid_multiples(peers))
    q1, median, q3 = _quartiles(valid)
    return {
        "count": len(valid),
        "mean": average_ev_ebitda(peers),
        "median": median,
        "q1": q1,
        "q3": q3,
    }


def value_target(
    corp_name: str,
    ticker: str,
    industry: str,
    peers: list[Peer],
    target_ebitda: float,
    target_total_debt: float,
    target_cash: float,
) -> TargetValuation:
    stats = multiple_stats(peers)
    target_net_debt = target_total_debt - target_cash
    implied_ev = stats["median"] * target_ebitda
    dispersion = (stats["q3"] - stats["q1"]) / stats["median"] if stats["median"] else 0.0

    return TargetValuation(
        corp_name=corp_name,
        ticker=ticker,
        industry=industry,
        peer_count_used=sum(1 for p in peers if not p.excluded),
        average_ev_ebitda=stats["mean"],
        median_ev_ebitda=stats["median"],
        q1_ev_ebitda=stats["q1"],
        q3_ev_ebitda=stats["q3"],
        dispersion=dispersion,
        target_ebitda=target_ebitda,
        implied_ev=implied_ev,
        target_net_debt=target_net_debt,
        implied_equity_value=implied_ev - target_net_debt,
        implied_equity_value_low=stats["q1"] * target_ebitda - target_net_debt,
        implied_equity_value_high=stats["q3"] * target_ebitda - target_net_debt,
    )
