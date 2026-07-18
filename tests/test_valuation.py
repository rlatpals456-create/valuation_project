from valuation import compute_ebitda, compute_ev, build_peer


def _financials(op_income_cur, da_cur, op_income_prior, da_prior, total_debt=100.0, cash=50.0, assets=1000.0, liabilities=400.0, prior_total_debt=None, prior_cash=None):
    if prior_total_debt is None:
        prior_total_debt = total_debt
    if prior_cash is None:
        prior_cash = cash
    return {
        "operating_income": {"current": op_income_cur, "prior": op_income_prior},
        "depreciation_amortization": {"current": da_cur, "prior": da_prior},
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
    assert peer.year_used == "current"
    assert peer.ebitda == 120.0
    assert peer.excluded is False
    assert peer.ev == 1000.0 + 100.0 - 50.0
    assert peer.ev_ebitda == peer.ev / 120.0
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


def test_build_peer_falls_back_to_prior_year_when_current_ebitda_negative():
    peer = build_peer(
        "XYZ", "XYZ Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(op_income_cur=-30.0, da_cur=5.0, op_income_prior=40.0, da_prior=10.0),
    )
    assert peer.year_used == "prior"
    assert peer.ebitda == 50.0
    assert peer.excluded is False


def test_build_peer_uses_current_year_debt_and_cash_even_when_ebitda_falls_back_to_prior():
    # This test verifies that EV is always computed from current-year debt/cash,
    # even when EBITDA falls back to prior year due to negative current EBITDA.
    # We use deliberately different current vs prior values to catch any regression
    # that might accidentally use prior-year debt/cash with the fallback.
    peer = build_peer(
        "TEST", "Test Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(
            op_income_cur=-30.0, da_cur=5.0,      # Negative current EBITDA triggers fallback
            op_income_prior=40.0, da_prior=10.0,  # Positive prior EBITDA allows fallback
            total_debt=100.0, cash=50.0,          # Current year debt/cash
            prior_total_debt=999.0, prior_cash=999.0  # Very different prior values
        ),
    )
    assert peer.year_used == "prior"
    assert peer.ebitda == 50.0  # Uses prior-year EBITDA (40 + 10)
    assert peer.excluded is False
    # EV must use current-year debt/cash: 500 + 100 - 50 = 550
    # If a regression used prior-year debt/cash, it would be: 500 + 999 - 999 = 500
    assert peer.ev == 550.0


def test_build_peer_excluded_when_both_years_negative():
    peer = build_peer(
        "BAD", "Bad Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(op_income_cur=-30.0, da_cur=5.0, op_income_prior=-40.0, da_prior=10.0),
    )
    assert peer.excluded is True
    assert peer.exclude_reason == "2개년 연속 EBITDA 적자"
    assert peer.ev_ebitda is None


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

from valuation import Peer, average_ev_ebitda, value_target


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
    assert peer.ev_ebitda == peer.ev / 120.0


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
