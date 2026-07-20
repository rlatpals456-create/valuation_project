import pytest

from peer_profile import financial_profile, rank_by_financial_similarity
from valuation import Peer


def _peer(ticker, ebitda, ebitda_prior, da, total_debt=0.0, cash=0.0):
    return Peer(
        ticker=ticker, name=ticker, country="kr", currency="KRW", market_cap=1000.0,
        total_debt=total_debt, cash=cash, total_assets=None, total_liabilities=None,
        ebitda=ebitda, ev=1000.0, ev_ebitda=1000.0 / ebitda if ebitda else None,
        year_used="current", excluded=False, exclude_reason=None,
        ebitda_prior=ebitda_prior, da=da, ebitda_current=ebitda,
    )


def test_financial_profile_is_dimensionless_so_currencies_never_have_to_be_converted():
    """The same company reported in a currency 1000x smaller must profile
    identically — peers span six currencies and the code holds no FX rates."""
    krw = _peer("A", 100_000.0, 80_000.0, 40_000.0, total_debt=200_000.0, cash=50_000.0)
    usd = _peer("A", 100.0, 80.0, 40.0, total_debt=200.0, cash=50.0)

    assert financial_profile(krw) == financial_profile(usd)


def test_financial_profile_measures_growth_capital_intensity_and_leverage():
    peer = _peer("A", 100.0, 80.0, 40.0, total_debt=250.0, cash=50.0)

    profile = financial_profile(peer)

    assert profile["ebitda_growth"] == pytest.approx(0.25)
    assert profile["da_intensity"] == pytest.approx(0.4)
    assert profile["net_debt_to_ebitda"] == pytest.approx(2.0)


def test_financial_profile_is_none_when_a_component_cannot_be_computed():
    assert financial_profile(_peer("A", 100.0, None, 40.0)) is None
    assert financial_profile(_peer("A", 100.0, 80.0, None)) is None
    assert financial_profile(_peer("A", None, 80.0, 40.0)) is None
    assert financial_profile(_peer("A", 0.0, 80.0, 40.0)) is None


def test_rank_by_financial_similarity_prefers_the_peer_with_the_closest_profile():
    """A fab owner and an equipment maker can carry the same business
    description while converting EBITDA into value on completely different
    terms. D&A intensity is what separates them."""
    target = _peer("TARGET", 100.0, 80.0, 45.0)
    fab_owner = _peer("FAB", 200.0, 160.0, 88.0)      # D&A 44%, growth 25%
    equipment = _peer("EQUIP", 50.0, 20.0, 2.0)       # D&A 4%, growth 150%

    ranked = rank_by_financial_similarity(target, [equipment, fab_owner], count=2)

    assert [p.ticker for p in ranked] == ["FAB", "EQUIP"]


def test_rank_by_financial_similarity_limits_to_count():
    target = _peer("TARGET", 100.0, 80.0, 45.0)
    peers = [
        _peer("NEAR", 100.0, 80.0, 44.0),
        _peer("MID", 100.0, 80.0, 30.0),
        _peer("FAR", 100.0, 20.0, 2.0),
    ]

    ranked = rank_by_financial_similarity(target, peers, count=2)

    assert [p.ticker for p in ranked] == ["NEAR", "MID"]


def test_rank_by_financial_similarity_keeps_unprofilable_peers_as_a_last_resort():
    """A peer whose prior year is missing is still a usable comparable — it
    just can't be ranked, so it sits behind everything that can."""
    target = _peer("TARGET", 100.0, 80.0, 45.0)
    profilable = _peer("GOOD", 100.0, 80.0, 44.0)
    unprofilable = _peer("UNKNOWN", 100.0, None, 44.0)

    ranked = rank_by_financial_similarity(target, [unprofilable, profilable], count=2)

    assert [p.ticker for p in ranked] == ["GOOD", "UNKNOWN"]


def test_rank_by_financial_similarity_falls_back_to_input_order_without_a_target_profile():
    """No target profile means no distance to rank on; the text-similarity
    order it arrived in is the best remaining signal."""
    target = _peer("TARGET", 100.0, None, 45.0)
    peers = [_peer("A", 100.0, 80.0, 44.0), _peer("B", 100.0, 80.0, 2.0)]

    ranked = rank_by_financial_similarity(target, peers, count=2)

    assert [p.ticker for p in ranked] == ["A", "B"]


def test_financial_profile_reads_trailing_figures_not_the_normalized_multiple_base():
    """`ebitda` is a three-year mean once normalization is on, while
    `ebitda_prior` and `da` are single years. Mixing the two bases makes
    "growth" the change from one year to a three-year average, which is not a
    growth rate at all — the profile describes the business, so it stays
    entirely on trailing figures."""
    peer = _peer("A", ebitda=60.0, ebitda_prior=80.0, da=40.0)
    peer.ebitda_current = 100.0

    profile = financial_profile(peer)

    assert profile["ebitda_growth"] == pytest.approx(0.25)   # (100-80)/80
    assert profile["da_intensity"] == pytest.approx(0.4)     # 40/100
