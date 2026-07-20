from copy import deepcopy
from unittest.mock import patch, MagicMock

import pytest

from config import ConfigError
from dart_client import DartApiError
from yf_client import YfDataError
from valuation import Peer
from main import (
    main, run, build_peer_from_ticker, _gather_candidate_summaries, SHORTLIST_MULTIPLE,
)

SAMPLE_FINANCIALS = {
    "total_assets": {"current": 1000.0, "prior": 900.0},
    "total_liabilities": {"current": 400.0, "prior": 350.0},
    "cash_and_equivalents": {"current": 50.0, "prior": 40.0},
    "total_debt": {"current": 100.0, "prior": 85.0},
    "operating_income": {"current": 60.0, "prior": 55.0, "prior2": 50.0},
    "depreciation_amortization": {"current": 10.0, "prior": 9.0, "prior2": 8.0},
}

SAMPLE_TICKER_INFO = {
    "market_cap": 3000.0, "currency": "USD", "financial_currency": "USD", "name": "Apple Inc.",
}

SAMPLE_TARGET_INFO = {
    "market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics",
}


def _passthrough_rank(target_summary, candidates, count):
    """Stands in for the embedding model: keeps screen order, honours count."""
    return candidates[:count]


def _sample_peer(ticker="AAPL"):
    return Peer(
        ticker=ticker, name=ticker, country="us", currency="USD", market_cap=3000.0,
        total_debt=100.0, cash=50.0, total_assets=5000.0, total_liabilities=2000.0,
        ebitda=120.0, ev=3050.0, ev_ebitda=25.4, year_used="current",
        excluded=False, exclude_reason=None,
    )


@patch("main.get_ticker_info", return_value={"market_cap": 3000.0, "currency": "KRW", "name": "Samsung Electronics"})
@patch("main.get_financials")
@patch("main.get_corp_code", return_value="00126380")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
def test_build_peer_from_ticker_uses_dart_for_korean_ticker(
    mock_extract, mock_fetch, mock_corp_code, mock_yf_financials, mock_ticker_info,
):
    corp_code_map = {"005930": "00126380"}

    peer = build_peer_from_ticker("005930.KS", "kr", "dummy-key", corp_code_map, industry="Semiconductors")

    mock_corp_code.assert_called_once_with("005930", "dummy-key", corp_code_map)
    mock_yf_financials.assert_not_called()
    assert peer.ticker == "005930.KS"
    assert peer.country == "kr"
    assert peer.currency == "KRW"
    assert peer.name == "Samsung Electronics"
    assert peer.industry == "Semiconductors"


@patch("main.get_ticker_info", return_value=SAMPLE_TICKER_INFO)
@patch("main.get_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code")
def test_build_peer_from_ticker_uses_yfinance_for_foreign_ticker(
    mock_corp_code, mock_yf_financials, mock_ticker_info,
):
    peer = build_peer_from_ticker("AAPL", "us", "dummy-key", {}, industry="Technology")

    mock_corp_code.assert_not_called()
    mock_yf_financials.assert_called_once_with("AAPL")
    assert peer.ticker == "AAPL"
    assert peer.country == "us"
    assert peer.currency == "USD"
    assert peer.name == "Apple Inc."
    assert peer.industry == "Technology"
    assert peer.excluded is False


@patch("main.get_ticker_info", return_value={
    "market_cap": 1.6e16, "currency": "COP", "financial_currency": "USD", "name": "Apple Inc.",
})
@patch("main.get_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code")
def test_build_peer_from_ticker_excludes_cross_listing_with_mismatched_currency(
    mock_corp_code, mock_yf_financials, mock_ticker_info,
):
    peer = build_peer_from_ticker("AAPLCO.CL", "co", "dummy-key", {}, industry="Consumer Electronics")

    assert peer.excluded is True
    assert peer.ev_ebitda is None


@patch("main.get_ticker_info", return_value={
    "market_cap": 3000.0, "currency": "KRW", "financial_currency": "UNKNOWN",
    "name": "LG Electronics Inc.",
})
@patch("main.get_financials")
@patch("main.get_corp_code", return_value="00401731")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
def test_build_peer_from_ticker_treats_dart_financials_as_krw(
    mock_extract, mock_fetch, mock_corp_code, mock_yf_financials, mock_ticker_info,
):
    """DART statements are KRW by construction, so a sparse yfinance
    financialCurrency must not exclude an otherwise valid Korean peer."""
    peer = build_peer_from_ticker("066570.KS", "kr", "dummy-key", {}, industry="Consumer Electronics")

    assert peer.excluded is False
    assert peer.ev_ebitda is not None


DART_FINANCIALS_WITHOUT_DA = {
    **SAMPLE_FINANCIALS,
    "depreciation_amortization": {"current": None, "prior": None, "prior2": None},
}


@patch("main.get_depreciation_amortization", return_value={"current": 30.0, "prior": 25.0, "prior2": 20.0})
@patch("main.get_ticker_info", return_value={
    "market_cap": 3000.0, "currency": "KRW", "financial_currency": "KRW", "name": "Samsung",
})
@patch("main.get_corp_code", return_value="00126380")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", side_effect=lambda *_: deepcopy(DART_FINANCIALS_WITHOUT_DA))
def test_build_peer_from_ticker_backfills_missing_da_from_yfinance(
    mock_extract, mock_fetch, mock_corp_code, mock_ticker_info, mock_da,
):
    """DART's statements aggregate D&A into a lump 조정 line for some filers,
    so EBITDA would silently collapse to operating income without a backfill."""
    peer = build_peer_from_ticker("005930.KS", "kr", "dummy-key", {}, industry="Semiconductors")

    mock_da.assert_called_once()
    # mid-cycle of (60+30), (55+25), (50+20)
    assert peer.ebitda == 80.0


@patch("main.get_depreciation_amortization")
@patch("main.get_ticker_info", return_value={
    "market_cap": 3000.0, "currency": "KRW", "financial_currency": "KRW", "name": "Samsung",
})
@patch("main.get_corp_code", return_value="00126380")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=dict(SAMPLE_FINANCIALS))
def test_build_peer_from_ticker_prefers_dart_da_over_yfinance(
    mock_extract, mock_fetch, mock_corp_code, mock_ticker_info, mock_da,
):
    peer = build_peer_from_ticker("005930.KS", "kr", "dummy-key", {}, industry="Semiconductors")

    mock_da.assert_not_called()
    # mid-cycle of (60+10), (55+9), (50+8)
    assert peer.ebitda == 64.0


@patch("main.get_depreciation_amortization", side_effect=YfDataError("no cashflow"))
@patch("main.get_ticker_info", return_value={
    "market_cap": 3000.0, "currency": "KRW", "financial_currency": "KRW", "name": "Samsung",
})
@patch("main.get_corp_code", return_value="00126380")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", side_effect=lambda *_: deepcopy(DART_FINANCIALS_WITHOUT_DA))
def test_build_peer_from_ticker_survives_yfinance_da_failure(
    mock_extract, mock_fetch, mock_corp_code, mock_ticker_info, mock_da,
):
    """A backfill failure must degrade to the operating-income approximation,
    not drop an otherwise valid peer."""
    peer = build_peer_from_ticker("005930.KS", "kr", "dummy-key", {}, industry="Semiconductors")

    # degrades to operating income alone, still averaged: (60+55+50)/3
    assert peer.ebitda == 55.0
    assert peer.excluded is False


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers", return_value=[{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}])
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.get_depreciation_amortization", return_value={"current": 30.0, "prior": 25.0, "prior2": 20.0})
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", side_effect=lambda *_: deepcopy(DART_FINANCIALS_WITHOUT_DA))
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value={
    "market_cap": 500_000.0, "currency": "KRW", "financial_currency": "KRW", "name": "Samsung",
})
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_backfills_target_da_from_yfinance(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_da, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export,
):
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    valuation = mock_export.call_args[0][0]
    assert valuation.target_ebitda == 80.0


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_produces_output_file(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export,
):
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_build_peer.return_value = _sample_peer()

    output_path = run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    assert output_path == "out.xlsx"
    mock_export.assert_called_once()


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_when_fewer_peers_found_than_requested(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export, capsys,
):
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "5", "--output", "out.xlsx"])

    captured = capsys.readouterr()
    assert "요청한 동종기업 수(5)보다 적은 1개만 조회됨" in captured.err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_when_fewer_than_two_valid_peers(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export, capsys,
):
    excluded_peer = Peer(
        ticker="BAD", name="BAD", country="kr", currency="KRW", market_cap=100.0,
        total_debt=10.0, cash=5.0, total_assets=None, total_liabilities=None,
        ebitda=-5.0, ev=105.0, ev_ebitda=None, year_used="current",
        excluded=True, exclude_reason="2개년 연속 EBITDA 적자",
    )
    mock_screen.return_value = [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us"},
        {"ticker": "BAD", "market_cap": 100.0, "country": "kr"},
    ]
    mock_build_peer.side_effect = [_sample_peer(), excluded_peer]

    run(["--target", "005930", "--peer-count", "2", "--output", "out.xlsx"])

    captured = capsys.readouterr()
    assert "유효한 동종기업이 1개뿐" in captured.err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_skips_peer_that_raises_and_continues(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export, capsys,
):
    """Fix 1: a single peer raising a known error must not kill the whole run;
    it should be skipped with a stderr warning naming the ticker, and the run
    should complete using the remaining peers."""
    mock_screen.return_value = [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us"},
        {"ticker": "BADPEER", "market_cap": 100.0, "country": "kr"},
        {"ticker": "MSFT", "market_cap": 2000.0, "country": "us"},
    ]
    mock_build_peer.side_effect = [
        _sample_peer("AAPL"),
        YfDataError("no market cap"),
        _sample_peer("MSFT"),
    ]

    output_path = run(["--target", "005930", "--peer-count", "3", "--output", "out.xlsx"])

    assert output_path == "out.xlsx"
    captured = capsys.readouterr()
    assert "경고: BADPEER 동종기업 데이터 조회 실패, 건너뜀" in captured.err
    assert "no market cap" in captured.err
    # export_to_excel should have been called with only the 2 surviving peers
    mock_export.assert_called_once()
    exported_peers = mock_export.call_args.args[1]
    assert [p.ticker for p in exported_peers] == ["AAPL", "MSFT"]


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
@pytest.mark.parametrize(
    "exception_cls",
    [DartApiError, YfDataError, ValueError, TypeError],
)
def test_run_skips_peer_raising_any_of_the_expected_exception_types(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export, exception_cls,
):
    mock_screen.return_value = [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us"},
        {"ticker": "BADPEER", "market_cap": 100.0, "country": "kr"},
    ]
    mock_build_peer.side_effect = [_sample_peer("AAPL"), exception_cls("boom")]

    output_path = run(["--target", "005930", "--peer-count", "2", "--output", "out.xlsx"])

    assert output_path == "out.xlsx"


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_fetches_corp_code_map_once_regardless_of_peer_count(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export,
):
    """Fix 2: fetch_corp_code_map should be called exactly once per run, not
    once per peer."""
    mock_screen.return_value = [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us"},
        {"ticker": "MSFT", "market_cap": 2000.0, "country": "us"},
        {"ticker": "GOOG", "market_cap": 1000.0, "country": "us"},
    ]
    mock_build_peer.side_effect = [
        _sample_peer("AAPL"), _sample_peer("MSFT"), _sample_peer("GOOG"),
    ]

    run(["--target", "005930", "--peer-count", "3", "--output", "out.xlsx"])

    mock_map.assert_called_once_with("dummy-key")


@patch("main.export_to_excel")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380", "111111": "00000001", "222222": "00000002"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_reuses_corp_code_map_for_target_and_every_korean_peer(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_yf_financials,
    mock_extract, mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_export,
):
    """Fix 2 (integration-level): with build_peer_from_ticker NOT mocked, the
    same corp_code_map fetched once at the top of run() must be threaded into
    every get_corp_code call (target + each Korean peer)."""
    mock_corp_code.return_value = "00000001"
    mock_screen.return_value = [
        {"ticker": "111111.KS", "market_cap": 3000.0, "country": "kr"},
        {"ticker": "222222.KS", "market_cap": 2000.0, "country": "kr"},
    ]

    run(["--target", "005930", "--peer-count", "2", "--output", "out.xlsx"])

    assert mock_map.call_count == 1
    # target + 2 peers = 3 get_corp_code calls, all using the same map instance
    assert mock_corp_code.call_count == 3
    for call in mock_corp_code.call_args_list:
        assert call.args[2] == mock_map.return_value


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials")
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_raises_value_error_when_target_ebitda_unavailable(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_screen, mock_build_peer, mock_export,
):
    """Fix 4: if the target's own EBITDA can't be computed (no operating
    income line item), run() should raise a clean ValueError instead of
    letting value_target() blow up with a raw TypeError."""
    financials_without_operating_income = dict(SAMPLE_FINANCIALS)
    financials_without_operating_income["operating_income"] = {"current": None, "prior": None}
    mock_extract.return_value = financials_without_operating_income

    with pytest.raises(ValueError, match="목표기업의 EBITDA를 계산할 수 없습니다"):
        run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_export.assert_not_called()


@patch("main.run")
def test_main_exits_cleanly_when_target_ebitda_unavailable(mock_run, capsys):
    """Fix 4 (main() integration): the ValueError raised by run() for a
    missing target EBITDA must be caught by main()'s existing exception
    tuple, not propagate as an uncaught error."""
    mock_run.side_effect = ValueError("005930: 목표기업의 EBITDA를 계산할 수 없습니다 (영업이익 데이터 없음)")

    with patch("main.sys.argv", ["main.py", "--target", "005930"]):
        with pytest.raises(SystemExit) as exc_info:
            main()

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "목표기업의 EBITDA를 계산할 수 없습니다" in captured.err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_passes_target_industry_and_name_to_build_peer_calls(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export,
):
    """Fix 5: the target's industry (from get_sector_industry) should be
    passed through to every build_peer_from_ticker call, and the target's
    own Peer should use the real company name from get_ticker_info."""
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_build_peer.assert_called_once_with(
        "AAPL", "us", "dummy-key", mock_map.return_value, industry="Semiconductors",
    )
    exported_valuation = mock_export.call_args.args[0]
    assert exported_valuation.corp_name == "005930"


@patch("main.get_business_summary")
def test_gather_candidate_summaries_skips_candidates_without_summary(mock_summary, capsys):
    mock_summary.side_effect = ["a summary", "", "another summary"]
    candidates = [
        {"ticker": "AAA", "market_cap": 1.0, "country": "US"},
        {"ticker": "BBB", "market_cap": 2.0, "country": "US"},
        {"ticker": "CCC", "market_cap": 3.0, "country": "US"},
    ]

    result = _gather_candidate_summaries(candidates)

    assert [c["ticker"] for c in result] == ["AAA", "CCC"]
    assert result[0]["summary"] == "a summary"
    captured = capsys.readouterr()
    assert "경고: BBB 사업설명 없음, 유사도 비교에서 제외" in captured.err


@patch("main.export_to_excel")
@patch("main.screen_peers")
@patch("main.get_business_summary", return_value="")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_raises_value_error_when_target_business_summary_unavailable(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_export,
):
    """Similarity ranking is meaningless without the target's own business
    description, so run() must fail cleanly rather than screen a pool it
    cannot rank."""
    with pytest.raises(ValueError, match="목표기업의 사업설명을 가져올 수 없어"):
        run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_screen.assert_not_called()
    mock_export.assert_not_called()


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.rank_by_similarity")
@patch("main.screen_peers")
@patch("main.get_business_summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_screens_by_sector_then_ranks_candidate_pool_by_similarity(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_build_peer, mock_export,
):
    """Locks in the new wiring: screen_peers is called with the target's
    *sector* (not industry) over a broad pool, and rank_by_similarity narrows
    that pool down to --peer-count using the business summaries."""
    mock_business_summary.side_effect = ["target summary", "candidate summary"]
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    ranked = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us", "summary": "candidate summary"}]
    mock_rank.return_value = ranked
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_screen.assert_called_once_with(
        "Technology", count=60, exclude_ticker="005930.KS",
        exclude_company="Samsung Electronics",
    )
    mock_rank.assert_called_once_with("target summary", ranked, count=SHORTLIST_MULTIPLE)


@pytest.mark.parametrize(
    "exception_cls,message",
    [
        (ConfigError, "DART API 키가 설정되지 않았습니다"),
        (DartApiError, "DART API 호출 실패"),
        (YfDataError, "yfinance 데이터 조회 실패"),
        (ValueError, "잘못된 값"),
    ],
)
@patch("main.run")
def test_main_exits_with_code_1_on_known_exceptions(
    mock_run, exception_cls, message, capsys,
):
    mock_run.side_effect = exception_cls(message)

    with patch("main.sys.argv", ["main.py", "--target", "005930"]):
        with pytest.raises(SystemExit) as exc_info:
            main()

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert f"오류: {message}" in captured.err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_on_stderr_when_peer_multiples_are_too_dispersed(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export, capsys,
):
    """The dispersion warning must reach someone who never opens the workbook."""
    def _peer_with_multiple(ticker, multiple):
        peer = _sample_peer(ticker)
        peer.ev_ebitda = multiple
        return peer

    mock_screen.return_value = [
        {"ticker": t, "market_cap": 100.0, "country": "us"}
        for t in ("A", "B", "C", "D")
    ]
    mock_build_peer.side_effect = [
        _peer_with_multiple("A", 10.0), _peer_with_multiple("B", 12.0),
        _peer_with_multiple("C", 80.0), _peer_with_multiple("D", 130.0),
    ]

    run(["--target", "005930", "--peer-count", "4", "--output", "out.xlsx"])

    assert "동종기업 배수 분산이 큽니다" in capsys.readouterr().err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_shortlists_by_text_then_narrows_by_financial_profile(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_rank, mock_screen, mock_build_peer, mock_export,
):
    """Text similarity picks a business-alike shortlist wider than the peer
    count; the financial profile then decides which of those actually price
    on comparable terms."""
    mock_screen.return_value = [
        {"ticker": t, "market_cap": 100.0, "country": "us"} for t in "ABCDEF"
    ]
    mock_build_peer.side_effect = lambda ticker, *a, **k: _sample_peer(ticker)

    run(["--target", "005930", "--peer-count", "2", "--output", "out.xlsx"])

    # shortlist is SHORTLIST_MULTIPLE x the peer count, not the peer count
    assert mock_rank.call_args.kwargs["count"] == 2 * SHORTLIST_MULTIPLE
    # every shortlisted candidate is priced, but only peer_count survive
    assert mock_build_peer.call_count == 6
    assert len(mock_export.call_args.args[1]) == 2


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.rank_by_similarity")
@patch("main.screen_peers")
@patch("main.get_business_summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Consumer Electronics"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_ranks_against_a_supplied_profile_instead_of_the_filed_summary(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_build_peer, mock_export,
):
    """Samsung's filed summary lists refrigerators and washing machines, so
    similarity ranking returns Sony and LG rather than memory makers. The
    profile lets the caller state which business is being valued."""
    mock_business_summary.return_value = "refrigerators, washing machines, vacuum cleaners"
    mock_screen.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us"}]
    mock_rank.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us", "summary": "memory"}]
    mock_build_peer.return_value = _sample_peer("MU")

    run([
        "--target", "005930", "--peer-count", "1", "--output", "out.xlsx",
        "--profile", "semiconductor memory: DRAM, NAND, HBM",
    ])

    assert mock_rank.call_args.args[0] == "semiconductor memory: DRAM, NAND, HBM"


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.rank_by_similarity")
@patch("main.screen_peers")
@patch("main.get_business_summary", return_value="")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_with_a_profile_does_not_need_a_filed_summary(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_build_peer, mock_export,
):
    """A missing summary is fatal only because ranking has nothing to match
    on. A supplied profile removes that dependency entirely."""
    mock_screen.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us"}]
    mock_rank.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us", "summary": "memory"}]
    mock_build_peer.return_value = _sample_peer("MU")

    assert run([
        "--target", "005930", "--peer-count", "1", "--output", "out.xlsx",
        "--profile", "semiconductor memory",
    ]) == "out.xlsx"


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.rank_by_similarity")
@patch("main.screen_peers")
@patch("main.get_business_summary", return_value="anything")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_that_a_profile_does_not_carve_out_a_division(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_build_peer, mock_export, capsys,
):
    """The profile steers peer selection only — the whole company's EBITDA is
    still what gets multiplied, so a conglomerate's other divisions are priced
    on the chosen peers' multiple too."""
    mock_screen.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us"}]
    mock_rank.return_value = [{"ticker": "MU", "market_cap": 100.0, "country": "us", "summary": "memory"}]
    mock_build_peer.return_value = _sample_peer("MU")

    run([
        "--target", "005930", "--peer-count", "1", "--output", "out.xlsx",
        "--profile", "semiconductor memory",
    ])

    assert "전사 EBITDA" in capsys.readouterr().err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.rank_by_financial_similarity")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.screen_peers")
@patch("main.get_business_summary", return_value="anything")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value=SAMPLE_TARGET_INFO)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_skips_the_financial_rerank_when_a_profile_overrides_the_business(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_financial_rank,
    mock_build_peer, mock_export,
):
    """The financial rerank assumes the target's own figures describe the
    business being valued. A profile says they don't. Ranking Samsung's
    blended conglomerate financials against pure memory makers threw out the
    very peers the profile brought in — Micron and SK hynix — for Sony and
    Hon Hai."""
    mock_screen.return_value = [
        {"ticker": t, "market_cap": 100.0, "country": "us"} for t in ("MU", "SONY")
    ]
    mock_build_peer.side_effect = lambda ticker, *a, **k: _sample_peer(ticker)

    run([
        "--target", "005930", "--peer-count", "2", "--output", "out.xlsx",
        "--profile", "semiconductor memory",
    ])

    mock_financial_rank.assert_not_called()
    assert [p.ticker for p in mock_export.call_args.args[1]] == ["MU", "SONY"]
