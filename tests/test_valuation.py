from valuation import compute_ebitda, compute_ev, build_peer


def _financials(op_income_cur, da_cur, op_income_prior, da_prior, total_debt=100.0, cash=50.0, assets=1000.0, liabilities=400.0):
    return {
        "operating_income": {"current": op_income_cur, "prior": op_income_prior},
        "depreciation_amortization": {"current": da_cur, "prior": da_prior},
        "total_debt": {"current": total_debt, "prior": total_debt},
        "cash_and_equivalents": {"current": cash, "prior": cash},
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


def test_build_peer_falls_back_to_prior_year_when_current_ebitda_negative():
    peer = build_peer(
        "XYZ", "XYZ Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(op_income_cur=-30.0, da_cur=5.0, op_income_prior=40.0, da_prior=10.0),
    )
    assert peer.year_used == "prior"
    assert peer.ebitda == 50.0
    assert peer.excluded is False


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
