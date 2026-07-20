from valuation import compute_ebitda, compute_ev, build_peer


def _financials(op_income_cur, da_cur, op_income_prior, da_prior, total_debt=100.0, cash=50.0, assets=1000.0, liabilities=400.0, prior_total_debt=None, prior_cash=None, op_income_prior2=None, da_prior2=None):
    if prior_total_debt is None:
        prior_total_debt = total_debt
    if prior_cash is None:
        prior_cash = cash
    # EBITDA is normalized over three years, so the helper repeats the prior
    # year by default: a flat series keeps cases that aren't about the cycle
    # reading the same as they did on a single year.
    if op_income_prior2 is None:
        op_income_prior2 = op_income_prior
    if da_prior2 is None:
        da_prior2 = da_prior
    return {
        "operating_income": {"current": op_income_cur, "prior": op_income_prior, "prior2": op_income_prior2},
        "depreciation_amortization": {"current": da_cur, "prior": da_prior, "prior2": da_prior2},
        "total_debt": {"current": total_debt, "prior": prior_total_debt},
        "cash_and_equivalents": {"current": cash, "prior": prior_cash},
        "total_assets": {"current": assets, "prior": assets},
        "total_liabilities": {"current": liabilities, "prior": liabilities},
    }


def test_compute_ebitda_adds_da():
    assert compute_ebitda(100.0, 20.0) == 120.0


def test_compute_ebitda_falls_back_to_operating_income_when_da_missing():
    assert compute_ebitda(100.0, None) == 100.0


def test_compute_ebitda_returns_none_when_operating_income_missing():
    assert compute_ebitda(None, 20.0) is None


def test_compute_ev():
    assert compute_ev(market_cap=1000.0, total_debt=200.0, cash=50.0) == 1150.0


def test_build_peer_uses_current_year_when_ebitda_positive():
    peer = build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
    )
    assert peer.year_used == "3개년 평균"
    # mid-cycle of (100+20), (90+15), (90+15)
    assert peer.ebitda == 110.0
    assert peer.excluded is False
    assert peer.ev == 1000.0 + 100.0 - 50.0
    assert peer.ev_ebitda == peer.ev / 110.0
    assert peer.industry == ""


def test_build_peer_sets_industry_when_provided():
    peer = build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
        industry="Consumer Electronics",
    )
    assert peer.industry == "Consumer Electronics"


def test_peer_industry_defaults_to_empty_string_when_not_passed():
    peer = Peer(
        ticker="T", name="T", country="kr", currency="KRW", market_cap=0.0,
        total_debt=0.0, cash=0.0, total_assets=None, total_liabilities=None,
        ebitda=100.0, ev=0.0, ev_ebitda=10.0, year_used="current",
        excluded=False, exclude_reason=None,
    )
    assert peer.industry == ""


def test_build_peer_computes_ev_from_current_year_debt_and_cash():
    """EBITDA is averaged across the cycle but EV is not: debt and cash enter
    at today's value, so a very different prior year must not leak in."""
    peer = build_peer(
        "TEST", "Test Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(
            op_income_cur=40.0, da_cur=10.0, op_income_prior=40.0, da_prior=10.0,
            total_debt=100.0, cash=50.0,
            prior_total_debt=999.0, prior_cash=999.0,
        ),
    )

    assert peer.ev == 500.0 + 100.0 - 50.0


def test_build_peer_warns_when_da_missing_for_current_year(capsys):
    build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=None, op_income_prior=90.0, da_prior=15.0),
    )
    captured = capsys.readouterr()
    assert "AAPL" in captured.err
    assert "감가상각비" in captured.err


def test_build_peer_no_warning_when_da_present(capsys):
    build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
    )
    captured = capsys.readouterr()
    assert captured.err == ""


import pytest

from valuation import (
    Peer, average_ev_ebitda, multiple_stats, normalized_ebitda, value_target,
)


def _peer(ev_ebitda, excluded=False):
    return Peer(
        ticker="T", name="T", country="kr", currency="KRW", market_cap=0.0,
        total_debt=0.0, cash=0.0, total_assets=None, total_liabilities=None,
        ebitda=100.0, ev=0.0, ev_ebitda=ev_ebitda, year_used="current",
        excluded=excluded, exclude_reason="reason" if excluded else None,
    )


def test_average_ev_ebitda_ignores_excluded_peers():
    peers = [_peer(10.0), _peer(20.0), _peer(None, excluded=True)]
    assert average_ev_ebitda(peers) == 15.0


def test_average_ev_ebitda_raises_when_no_valid_peers():
    peers = [_peer(None, excluded=True)]
    with pytest.raises(ValueError):
        average_ev_ebitda(peers)


def test_value_target_computes_implied_equity_value():
    peers = [_peer(10.0), _peer(20.0)]
    result = value_target(
        corp_name="Test Corp", ticker="005930", industry="Semiconductors",
        peers=peers, target_ebitda=1000.0, target_total_debt=500.0, target_cash=200.0,
    )
    assert result.average_ev_ebitda == 15.0
    assert result.implied_ev == 15000.0
    assert result.target_net_debt == 300.0
    assert result.implied_equity_value == 14700.0
    assert result.peer_count_used == 2


def test_build_peer_excludes_peer_when_market_cap_currency_differs_from_financials():
    peer = build_peer(
        "AAPLCO.CL", "Apple Inc.", "co", "COP", market_cap=1.6e16,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
        financial_currency="USD",
    )
    assert peer.excluded is True
    assert peer.ev_ebitda is None
    assert "COP" in peer.exclude_reason and "USD" in peer.exclude_reason


def test_build_peer_keeps_peer_when_market_cap_and_financials_share_currency():
    peer = build_peer(
        "6758.T", "Sony Group Corporation", "jp", "JPY", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
        financial_currency="JPY",
    )
    assert peer.excluded is False
    assert peer.ev_ebitda == peer.ev / 110.0


def test_build_peer_excludes_peer_when_financial_currency_unverifiable():
    peer = build_peer(
        "SOME", "Some Corp", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
        financial_currency="UNKNOWN",
    )
    assert peer.excluded is True
    assert peer.ev_ebitda is None


def test_build_peer_currency_mismatch_reason_takes_precedence_over_ebitda_loss():
    peer = build_peer(
        "AAPLCO.CL", "Apple Inc.", "co", "COP", market_cap=1.6e16,
        financials=_financials(op_income_cur=-100.0, da_cur=20.0, op_income_prior=-90.0, da_prior=15.0),
        financial_currency="USD",
    )
    assert peer.excluded is True
    assert "통화 불일치" in peer.exclude_reason


# --- median-based valuation with a dispersion band -------------------------

SKEWED_MULTIPLES = [17.06, 17.86, 21.98, 24.76, 53.10, 86.43, 87.07, 132.73]


def test_multiple_stats_reports_median_and_quartiles():
    """The real SK hynix peer set: eight correctly-selected semiconductor
    peers whose multiples still span 17x to 133x."""
    stats = multiple_stats([_peer(m) for m in SKEWED_MULTIPLES])

    assert stats["count"] == 8
    assert stats["median"] == pytest.approx(38.93)
    assert stats["q1"] == pytest.approx(20.95)
    assert stats["q3"] == pytest.approx(86.59)
    assert stats["mean"] == pytest.approx(55.12375)


def test_value_target_uses_the_median_not_the_mean():
    """A single 132x outlier drags the mean 42% above the median, and with it
    the whole implied valuation."""
    result = value_target(
        corp_name="T", ticker="000660", industry="Semiconductors",
        peers=[_peer(m) for m in SKEWED_MULTIPLES],
        target_ebitda=100.0, target_total_debt=0.0, target_cash=0.0,
    )

    assert result.median_ev_ebitda == pytest.approx(38.93)
    assert result.implied_ev == pytest.approx(3893.0)
    assert result.average_ev_ebitda == pytest.approx(55.12375)


def test_value_target_reports_an_equity_value_band_from_the_quartiles():
    result = value_target(
        corp_name="T", ticker="000660", industry="Semiconductors",
        peers=[_peer(m) for m in SKEWED_MULTIPLES],
        target_ebitda=100.0, target_total_debt=300.0, target_cash=100.0,
    )

    assert result.implied_equity_value_low == pytest.approx(20.95 * 100.0 - 200.0)
    assert result.implied_equity_value_high == pytest.approx(86.59 * 100.0 - 200.0)


def test_value_target_flags_a_peer_set_too_dispersed_to_support_a_point_estimate():
    result = value_target(
        corp_name="T", ticker="000660", industry="Semiconductors",
        peers=[_peer(m) for m in SKEWED_MULTIPLES],
        target_ebitda=100.0, target_total_debt=0.0, target_cash=0.0,
    )

    assert result.dispersion == pytest.approx((86.59 - 20.95) / 38.93)
    assert result.dispersion_is_high is True


def test_value_target_does_not_flag_a_tightly_clustered_peer_set():
    result = value_target(
        corp_name="T", ticker="000660", industry="Semiconductors",
        peers=[_peer(m) for m in (19.5, 20.0, 20.5, 21.0)],
        target_ebitda=100.0, target_total_debt=0.0, target_cash=0.0,
    )

    assert result.dispersion_is_high is False


def test_value_target_degrades_to_the_single_multiple_when_only_one_peer_is_valid():
    """statistics.quantiles needs at least two points; one peer must still
    produce a valuation rather than crashing."""
    result = value_target(
        corp_name="T", ticker="000660", industry="Semiconductors",
        peers=[_peer(20.0), _peer(None, excluded=True)],
        target_ebitda=100.0, target_total_debt=0.0, target_cash=0.0,
    )

    assert result.median_ev_ebitda == 20.0
    assert result.implied_equity_value_low == result.implied_equity_value_high
    assert result.dispersion == 0.0
    assert result.dispersion_is_high is False


# --- financial profile inputs on Peer ---------------------------------------

def _profile_financials(op_current, op_prior, da_current, da_prior, debt=100.0, cash=40.0):
    return {
        "total_assets": {"current": 1000.0, "prior": 900.0},
        "total_liabilities": {"current": 400.0, "prior": 350.0},
        "cash_and_equivalents": {"current": cash, "prior": 30.0},
        "total_debt": {"current": debt, "prior": 85.0},
        "operating_income": {"current": op_current, "prior": op_prior},
        "depreciation_amortization": {"current": da_current, "prior": da_prior},
    }


def test_build_peer_records_prior_ebitda_and_da_for_profiling():
    """Ranking peers on capital intensity and growth needs both years'
    EBITDA and the D&A that went into it, not just the multiple."""
    peer = build_peer(
        "T", "T", "kr", "KRW", 1000.0, _profile_financials(60.0, 50.0, 10.0, 8.0),
    )

    assert peer.ebitda == 70.0
    assert peer.ebitda_prior == 58.0
    assert peer.da == 10.0


def test_build_peer_prior_ebitda_is_none_when_prior_operating_income_missing():
    peer = build_peer(
        "T", "T", "kr", "KRW", 1000.0, _profile_financials(60.0, None, 10.0, None),
    )

    assert peer.ebitda_prior is None


# --- normalized (mid-cycle) EBITDA ------------------------------------------

def _cyclical(op=(47.2, 23.5, -7.7), da=(13.0, 12.0, 11.0), debt=100.0, cash=40.0):
    return {
        "total_assets": {"current": 1000.0, "prior": 900.0},
        "total_liabilities": {"current": 400.0, "prior": 350.0},
        "cash_and_equivalents": {"current": cash, "prior": 30.0},
        "total_debt": {"current": debt, "prior": 85.0},
        "operating_income": {"current": op[0], "prior": op[1], "prior2": op[2]},
        "depreciation_amortization": {"current": da[0], "prior": da[1], "prior2": da[2]},
    }


def test_normalized_ebitda_averages_three_years_including_the_loss_year():
    """SK hynix's real filings: +47.2tn, +23.5tn, -7.7tn. The loss year belongs
    in the average — smoothing the cycle is the whole point, so the old
    "skip the bad year" rule would defeat it."""
    assert normalized_ebitda(_cyclical()) == pytest.approx(
        ((47.2 + 13.0) + (23.5 + 12.0) + (-7.7 + 11.0)) / 3
    )


def test_normalized_ebitda_is_none_when_the_third_year_is_missing():
    """A peer normalized over two years isn't comparable to one normalized
    over three, so it is not silently averaged over a shorter window."""
    assert normalized_ebitda(_cyclical(op=(47.2, 23.5, None))) is None


def test_build_peer_prices_on_mid_cycle_earnings_not_the_latest_year():
    peer = build_peer("T", "T", "kr", "KRW", 1000.0, _cyclical())

    mid_cycle = ((47.2 + 13.0) + (23.5 + 12.0) + (-7.7 + 11.0)) / 3
    assert peer.ebitda == pytest.approx(mid_cycle)
    assert peer.ev_ebitda == pytest.approx((1000.0 + 100.0 - 40.0) / mid_cycle)
    assert peer.excluded is False


def test_build_peer_at_a_cycle_peak_no_longer_looks_cheap():
    """The bias normalization exists to remove: trailing earnings at a peak
    inflate the denominator, so the multiple reads low exactly when the shares
    are dearest."""
    peak = build_peer("T", "T", "kr", "KRW", 1000.0, _cyclical())
    trailing_multiple = (1000.0 + 100.0 - 40.0) / (47.2 + 13.0)

    assert peak.ev_ebitda > trailing_multiple


def test_build_peer_excluded_when_mid_cycle_ebitda_is_negative():
    peer = build_peer("T", "T", "kr", "KRW", 1000.0, _cyclical(op=(-10.0, -20.0, -30.0), da=(1.0, 1.0, 1.0)))

    assert peer.excluded is True
    assert "EBITDA" in peer.exclude_reason


def test_build_peer_excluded_when_it_cannot_be_normalized():
    peer = build_peer("T", "T", "kr", "KRW", 1000.0, _cyclical(op=(47.2, 23.5, None)))

    assert peer.excluded is True
    assert "3개년" in peer.exclude_reason
