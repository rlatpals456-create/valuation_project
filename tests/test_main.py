from unittest.mock import patch, MagicMock

import pytest

from config import ConfigError
from dart_client import DartApiError
from yf_client import YfDataError
from valuation import Peer
from main import main, run, build_peer_from_ticker

SAMPLE_FINANCIALS = {
    "total_assets": {"current": 1000.0, "prior": 900.0},
    "total_liabilities": {"current": 400.0, "prior": 350.0},
    "cash_and_equivalents": {"current": 50.0, "prior": 40.0},
    "total_debt": {"current": 100.0, "prior": 85.0},
    "operating_income": {"current": 60.0, "prior": 55.0},
    "depreciation_amortization": {"current": 10.0, "prior": 9.0},
}


def _sample_peer(ticker="AAPL"):
    return Peer(
        ticker=ticker, name=ticker, country="us", currency="USD", market_cap=3000.0,
        total_debt=100.0, cash=50.0, total_assets=5000.0, total_liabilities=2000.0,
        ebitda=120.0, ev=3050.0, ev_ebitda=25.4, year_used="current",
        excluded=False, exclude_reason=None,
    )


@patch("main.get_currency", return_value="KRW")
@patch("main.get_financials")
@patch("main.get_corp_code", return_value="00126380")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_market_cap", return_value=3000.0)
def test_build_peer_from_ticker_uses_dart_for_korean_ticker(
    mock_cap, mock_extract, mock_fetch, mock_corp_code, mock_yf_financials, mock_currency,
):
    peer = build_peer_from_ticker("005930.KS", "kr", "dummy-key")

    mock_corp_code.assert_called_once_with("005930", "dummy-key")
    mock_yf_financials.assert_not_called()
    assert peer.ticker == "005930.KS"
    assert peer.country == "kr"
    assert peer.currency == "KRW"


@patch("main.get_currency", return_value="USD")
@patch("main.get_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code")
@patch("main.get_market_cap", return_value=3000.0)
def test_build_peer_from_ticker_uses_yfinance_for_foreign_ticker(
    mock_cap, mock_corp_code, mock_yf_financials, mock_currency,
):
    peer = build_peer_from_ticker("AAPL", "us", "dummy-key")

    mock_corp_code.assert_not_called()
    mock_yf_financials.assert_called_once_with("AAPL")
    assert peer.ticker == "AAPL"
    assert peer.country == "us"
    assert peer.currency == "USD"


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_market_cap", return_value=500_000.0)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_produces_output_file(
    mock_key, mock_sector, mock_cap, mock_corp_code, mock_extract,
    mock_fetch, mock_screen, mock_build_peer, mock_export,
):
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_build_peer.return_value = _sample_peer()

    output_path = run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    assert output_path == "out.xlsx"
    mock_export.assert_called_once()


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_market_cap", return_value=500_000.0)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_when_fewer_peers_found_than_requested(
    mock_key, mock_sector, mock_cap, mock_corp_code, mock_extract,
    mock_fetch, mock_screen, mock_build_peer, mock_export, capsys,
):
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "5", "--output", "out.xlsx"])

    captured = capsys.readouterr()
    assert "요청한 동종기업 수(5)보다 적은 1개만 조회됨" in captured.err


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_market_cap", return_value=500_000.0)
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_warns_when_fewer_than_two_valid_peers(
    mock_key, mock_sector, mock_cap, mock_corp_code, mock_extract,
    mock_fetch, mock_screen, mock_build_peer, mock_export, capsys,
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
