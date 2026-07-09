from unittest.mock import patch, MagicMock

import pytest

from yf_client import to_yf_ticker, get_sector_industry, get_market_cap, get_currency, YfDataError, screen_peers


def test_to_yf_ticker_kospi():
    assert to_yf_ticker("005930", market="KS") == "005930.KS"


def test_to_yf_ticker_kosdaq():
    assert to_yf_ticker("035720", market="KQ") == "035720.KQ"


@patch("yf_client.yf.Ticker")
def test_get_sector_industry_returns_dict(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"sector": "Technology", "industry": "Semiconductors"}
    mock_ticker_cls.return_value = mock_ticker

    result = get_sector_industry("005930.KS")

    assert result == {"sector": "Technology", "industry": "Semiconductors"}


@patch("yf_client.yf.Ticker")
def test_get_sector_industry_raises_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"sector": None, "industry": None}
    mock_ticker_cls.return_value = mock_ticker

    with pytest.raises(YfDataError):
        get_sector_industry("UNKNOWN")


@patch("yf_client.yf.Ticker")
def test_get_market_cap_returns_float(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"marketCap": 500_000_000_000}
    mock_ticker_cls.return_value = mock_ticker

    assert get_market_cap("005930.KS") == 500_000_000_000.0


@patch("yf_client.yf.Ticker")
def test_get_market_cap_raises_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {}
    mock_ticker_cls.return_value = mock_ticker

    with pytest.raises(YfDataError):
        get_market_cap("UNKNOWN")


@patch("yf_client.yf.Ticker")
def test_get_currency_returns_value(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"currency": "USD"}
    mock_ticker_cls.return_value = mock_ticker

    assert get_currency("AAPL") == "USD"


@patch("yf_client.yf.Ticker")
def test_get_currency_defaults_to_unknown_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {}
    mock_ticker_cls.return_value = mock_ticker

    assert get_currency("UNKNOWN_TICKER") == "UNKNOWN"


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_excludes_target_and_limits_count(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            {"symbol": "005930.KS", "marketCap": 500, "region": "kr"},
            {"symbol": "AAPL", "marketCap": 3000, "region": "us"},
            {"symbol": "TSM", "marketCap": 600, "region": "tw"},
        ]
    }

    result = screen_peers("Semiconductors", count=2, exclude_ticker="005930.KS")

    assert result == [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us"},
        {"ticker": "TSM", "market_cap": 600.0, "country": "tw"},
    ]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_returns_fewer_when_not_enough_candidates(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {"quotes": [{"symbol": "AAPL", "marketCap": 3000, "region": "us"}]}

    result = screen_peers("Semiconductors", count=5, exclude_ticker="005930.KS")

    assert len(result) == 1
