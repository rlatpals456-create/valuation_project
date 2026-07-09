from unittest.mock import patch, MagicMock

import pytest

from yf_client import to_yf_ticker, get_sector_industry, get_market_cap, get_currency, YfDataError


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
