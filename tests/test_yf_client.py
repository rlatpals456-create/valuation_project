from unittest.mock import patch, MagicMock

import pandas as pd
import pytest

from yf_client import (
    to_yf_ticker, get_sector_industry, get_market_cap, get_currency, get_business_summary,
    get_ticker_info, YfDataError, screen_peers, get_financials, get_depreciation_amortization,
)


def _cashflow_df(rows: dict, years: list[int]):
    return pd.DataFrame(rows, index=[pd.Timestamp(f"{y}-12-31") for y in years]).T


@patch("yf_client.yf.Ticker")
def test_get_depreciation_amortization_selects_columns_by_fiscal_year(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.cashflow = _cashflow_df(
        {"Depreciation And Amortization": [46.9, 40.1, 38.0]}, [2025, 2024, 2023],
    )
    mock_ticker_cls.return_value = mock_ticker

    result = get_depreciation_amortization("005930.KS", "2025")

    assert result == {"current": 46.9, "prior": 40.1, "prior2": 38.0}


@patch("yf_client.yf.Ticker")
def test_get_depreciation_amortization_matches_year_not_column_position(mock_ticker_cls):
    """The requested fiscal year may not be yfinance's most recent column."""
    mock_ticker = MagicMock()
    mock_ticker.cashflow = _cashflow_df(
        {"Depreciation And Amortization": [50.0, 46.9, 40.1, 38.0]}, [2026, 2025, 2024, 2023],
    )
    mock_ticker_cls.return_value = mock_ticker

    result = get_depreciation_amortization("005930.KS", "2025")

    assert result == {"current": 46.9, "prior": 40.1, "prior2": 38.0}


@patch("yf_client.yf.Ticker")
def test_get_depreciation_amortization_returns_none_when_year_absent(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.cashflow = _cashflow_df(
        {"Depreciation And Amortization": [38.0]}, [2020],  # outside the 2023-2025 window
    )
    mock_ticker_cls.return_value = mock_ticker

    assert get_depreciation_amortization("005930.KS", "2025") == {"current": None, "prior": None, "prior2": None}


@patch("yf_client.yf.Ticker")
def test_get_depreciation_amortization_returns_none_when_row_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.cashflow = _cashflow_df({"Free Cash Flow": [1.0]}, [2025])
    mock_ticker_cls.return_value = mock_ticker

    assert get_depreciation_amortization("005930.KS", "2025") == {"current": None, "prior": None, "prior2": None}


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


@patch("yf_client.yf.Ticker")
def test_get_business_summary_returns_value(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"longBusinessSummary": "Apple designs and sells consumer electronics."}
    mock_ticker_cls.return_value = mock_ticker

    assert get_business_summary("AAPL") == "Apple designs and sells consumer electronics."


@patch("yf_client.yf.Ticker")
def test_get_business_summary_defaults_to_empty_string_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {}
    mock_ticker_cls.return_value = mock_ticker

    assert get_business_summary("UNKNOWN") == ""


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_returns_market_cap_currency_and_name(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {
        "marketCap": 3_000_000.0, "currency": "USD", "financialCurrency": "USD",
        "longName": "Apple Inc.",
    }
    mock_ticker_cls.return_value = mock_ticker

    result = get_ticker_info("AAPL")

    assert result == {
        "market_cap": 3_000_000.0, "currency": "USD", "financial_currency": "USD",
        "name": "Apple Inc.",
    }
    mock_ticker_cls.assert_called_once_with("AAPL")


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_reports_financial_currency_of_cross_listing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {
        "marketCap": 1.6e16, "currency": "COP", "financialCurrency": "USD",
        "longName": "Apple Inc.",
    }
    mock_ticker_cls.return_value = mock_ticker

    result = get_ticker_info("AAPLCO.CL")

    assert result["currency"] == "COP"
    assert result["financial_currency"] == "USD"


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_defaults_financial_currency_to_unknown_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"marketCap": 100.0, "currency": "KRW", "longName": "Some Corp"}
    mock_ticker_cls.return_value = mock_ticker

    result = get_ticker_info("SOME")

    assert result["financial_currency"] == "UNKNOWN"


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_raises_when_market_cap_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"currency": "USD", "longName": "Apple Inc."}
    mock_ticker_cls.return_value = mock_ticker

    with pytest.raises(YfDataError):
        get_ticker_info("AAPL")


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_defaults_currency_to_unknown_when_missing(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"marketCap": 100.0, "longName": "Some Corp"}
    mock_ticker_cls.return_value = mock_ticker

    result = get_ticker_info("SOME")

    assert result["currency"] == "UNKNOWN"


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_falls_back_to_short_name(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"marketCap": 100.0, "currency": "KRW", "shortName": "Short Corp"}
    mock_ticker_cls.return_value = mock_ticker

    assert get_ticker_info("SOME")["name"] == "Short Corp"


@patch("yf_client.yf.Ticker")
def test_get_ticker_info_falls_back_to_the_ticker_when_unnamed(mock_ticker_cls):
    mock_ticker = MagicMock()
    mock_ticker.info = {"marketCap": 100.0, "currency": "KRW"}
    mock_ticker_cls.return_value = mock_ticker

    assert get_ticker_info("SOME")["name"] == "SOME"


def _quote(symbol, market_cap, market, currency, financial_currency=None, name=None):
    return {
        "symbol": symbol,
        "marketCap": market_cap,
        "market": market,
        "currency": currency,
        "financialCurrency": currency if financial_currency is None else financial_currency,
        "longName": name or symbol,
    }


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_excludes_target_and_limits_count(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            {"symbol": "005930.KS", "marketCap": 500, "market": "kr_market", "longName": "Samsung Electronics Co., Ltd.", "currency": "KRW", "financialCurrency": "KRW"},
            {"symbol": "AAPL", "marketCap": 3000, "market": "us_market", "longName": "Apple Inc.", "currency": "USD", "financialCurrency": "USD"},
            {"symbol": "TSM", "marketCap": 600, "market": "tw_market", "longName": "Taiwan Semiconductor Manufacturing Company Limited", "currency": "TWD", "financialCurrency": "TWD"},
        ]
    }

    result = screen_peers("Technology", count=2, exclude_ticker="005930.KS")

    assert result == [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "US"},
        {"ticker": "TSM", "market_cap": 600.0, "country": "TW"},
    ]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_returns_fewer_when_not_enough_candidates(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [{"symbol": "AAPL", "marketCap": 3000, "market": "us_market", "longName": "Apple Inc.", "currency": "USD", "financialCurrency": "USD"}]
    }

    result = screen_peers("Semiconductors", count=5, exclude_ticker="005930.KS")

    assert len(result) == 1


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_country_defaults_to_unknown_when_market_missing(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [{"symbol": "AAPL", "marketCap": 3000, "longName": "Apple Inc.", "currency": "USD", "financialCurrency": "USD"}]
    }

    result = screen_peers("Semiconductors", count=1, exclude_ticker="005930.KS")

    assert result == [{"ticker": "AAPL", "market_cap": 3000.0, "country": "UNKNOWN"}]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_dedupes_same_company_across_cross_listed_tickers(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            {"symbol": "AAPL", "marketCap": 3000, "market": "us_market", "longName": "Apple Inc.", "currency": "USD", "financialCurrency": "USD"},
            {"symbol": "AAPL.MX", "marketCap": 2900, "market": "mx_market", "longName": "Apple Inc.", "currency": "MXN", "financialCurrency": "MXN"},
            {"symbol": "005930.KS", "marketCap": 500, "market": "kr_market", "longName": "Samsung Electronics Co., Ltd.", "currency": "KRW", "financialCurrency": "KRW"},
            {"symbol": "005935.KS", "marketCap": 480, "market": "kr_market", "longName": "Samsung Electronics Co., Ltd.", "currency": "KRW", "financialCurrency": "KRW"},
        ]
    }

    result = screen_peers("Semiconductors", count=5, exclude_ticker="NONE.KS")

    assert result == [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "US"},
        {"ticker": "005930.KS", "market_cap": 500.0, "country": "KR"},
    ]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_dedup_falls_back_to_short_name_then_symbol(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            {"symbol": "AAA", "marketCap": 100, "market": "us_market", "shortName": "Some Corp", "currency": "USD", "financialCurrency": "USD"},
            {"symbol": "AAA.MX", "marketCap": 90, "market": "mx_market", "shortName": "Some Corp", "currency": "MXN", "financialCurrency": "MXN"},
            {"symbol": "BBB", "marketCap": 80, "market": "us_market", "currency": "USD", "financialCurrency": "USD"},
            {"symbol": "CCC", "marketCap": 70, "market": "us_market", "currency": "USD", "financialCurrency": "USD"},
        ]
    }

    result = screen_peers("Semiconductors", count=5, exclude_ticker="NONE.KS")

    assert [p["ticker"] for p in result] == ["AAA", "BBB", "CCC"]



@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_queries_each_region_within_the_sector(mock_query_cls, mock_screen):
    """The screener sorts on raw market cap without normalizing currency, so a
    single global query is dominated by whichever markets quote in the largest
    numbers. Screening region by region keeps each ranking internally
    comparable."""
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {"quotes": []}

    screen_peers("Technology", count=5, exclude_ticker="NONE.KS", regions=("us", "kr"))

    calls = [c.args for c in mock_query_cls.call_args_list]
    assert ("eq", ["sector", "Technology"]) in calls
    assert ("eq", ["region", "us"]) in calls
    assert ("eq", ["region", "kr"]) in calls
    assert mock_screen.call_count == 2


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_excludes_listings_quoted_in_a_different_currency_than_they_report(
    mock_query_cls, mock_screen,
):
    """A CEDEAR quotes in ARS while its issuer still reports in USD. Its market
    cap is therefore not comparable to its own financials, and downstream
    valuation excludes it anyway — so it must never displace the primary
    listing in the candidate pool."""
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            _quote("INTC.BA", 30_115_792_683_008, "ar_market", "ARS", "USD", name="Intel Corporation"),
            _quote("INTC", 477_671_030_784, "us_market", "USD", name="Intel Corporation"),
        ]
    }

    result = screen_peers("Technology", count=5, exclude_ticker="NONE.KS", regions=("us",))

    assert [p["ticker"] for p in result] == ["INTC"]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_excludes_other_listings_of_the_target_company(
    mock_query_cls, mock_screen,
):
    """Samsung's preferred share carries the same company name as its common
    share, so valuing 005930.KS against 005935.KS would compare the target to
    itself. Excluding the target by symbol alone lets its other listings
    through, because the loop skipped it before recording its company key."""
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            _quote("005930.KS", 1_674_473, "kr_market", "KRW", name="Samsung Electronics Co., Ltd."),
            _quote("005935.KS", 1_134_913, "kr_market", "KRW", name="Samsung Electronics Co., Ltd."),
            _quote("000660.KS", 1_307_552, "kr_market", "KRW", name="SK hynix Inc."),
        ]
    }

    result = screen_peers("Technology", count=5, exclude_ticker="005930.KS", regions=("kr",))

    assert [p["ticker"] for p in result] == ["000660.KS"]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_excludes_the_target_company_even_when_its_own_listing_never_screens(
    mock_query_cls, mock_screen,
):
    """Deriving the target's company identity from the screened quotes only
    works while the target itself ranks into the pool. A KOSDAQ target, or one
    outside PEER_REGIONS, never appears — and its preferred share would then be
    valued against it. The caller already knows the company name, so it says
    so rather than letting it be inferred."""
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {
        "quotes": [
            _quote("005935.KS", 1_134_913, "kr_market", "KRW", name="Samsung Electronics Co., Ltd."),
            _quote("000660.KS", 1_307_552, "kr_market", "KRW", name="SK hynix Inc."),
        ]
    }

    result = screen_peers(
        "Technology", count=5, exclude_ticker="005930.KS",
        exclude_company="Samsung Electronics Co., Ltd.", regions=("kr",),
    )

    assert [p["ticker"] for p in result] == ["000660.KS"]


@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_interleaves_regions_so_one_market_cannot_fill_the_pool(
    mock_query_cls, mock_screen,
):
    """Concatenating regions in order would let the first region consume the
    whole pool. Round-robin keeps every market represented."""
    mock_query_cls.return_value = "mock-query"
    mock_screen.side_effect = [
        {"quotes": [
            _quote("US1", 900, "us_market", "USD"),
            _quote("US2", 800, "us_market", "USD"),
            _quote("US3", 700, "us_market", "USD"),
        ]},
        {"quotes": [
            _quote("KR1", 600, "kr_market", "KRW"),
            _quote("KR2", 500, "kr_market", "KRW"),
        ]},
    ]

    result = screen_peers("Technology", count=4, exclude_ticker="NONE.KS", regions=("us", "kr"))

    assert [p["ticker"] for p in result] == ["US1", "KR1", "US2", "KR2"]


@patch("yf_client.yf.Ticker")
def test_get_financials_extracts_current_and_prior_year(mock_ticker_cls):
    balance_sheet = pd.DataFrame(
        {
            pd.Timestamp("2023-12-31"): {
                "Total Assets": 1000.0,
                "Total Liabilities Net Minority Interest": 400.0,
                "Cash And Cash Equivalents": 50.0,
                "Total Debt": 100.0,
            },
            pd.Timestamp("2022-12-31"): {
                "Total Assets": 900.0,
                "Total Liabilities Net Minority Interest": 350.0,
                "Cash And Cash Equivalents": 40.0,
                "Total Debt": 85.0,
            },
        }
    )
    income_stmt = pd.DataFrame(
        {
            pd.Timestamp("2023-12-31"): {"Operating Income": 60.0},
            pd.Timestamp("2022-12-31"): {"Operating Income": -5.0},
        }
    )
    cashflow = pd.DataFrame(
        {
            pd.Timestamp("2023-12-31"): {"Depreciation And Amortization": 10.0},
            pd.Timestamp("2022-12-31"): {"Depreciation And Amortization": 9.0},
        }
    )

    mock_ticker = MagicMock()
    mock_ticker.balance_sheet = balance_sheet
    mock_ticker.income_stmt = income_stmt
    mock_ticker.cashflow = cashflow
    mock_ticker_cls.return_value = mock_ticker

    result = get_financials("AAPL")

    assert result["total_assets"] == {"current": 1000.0, "prior": 900.0}
    assert result["total_liabilities"] == {"current": 400.0, "prior": 350.0}
    assert result["cash_and_equivalents"] == {"current": 50.0, "prior": 40.0}
    assert result["total_debt"] == {"current": 100.0, "prior": 85.0}
    assert result["operating_income"] == {"current": 60.0, "prior": -5.0, "prior2": None}
    assert result["depreciation_amortization"] == {"current": 10.0, "prior": 9.0, "prior2": None}


@patch("yf_client.yf.Ticker")
def test_get_financials_missing_row_returns_none(mock_ticker_cls):
    balance_sheet = pd.DataFrame({pd.Timestamp("2023-12-31"): {"Total Assets": 1000.0}})
    empty = pd.DataFrame()

    mock_ticker = MagicMock()
    mock_ticker.balance_sheet = balance_sheet
    mock_ticker.income_stmt = empty
    mock_ticker.cashflow = empty
    mock_ticker_cls.return_value = mock_ticker

    result = get_financials("AAPL")

    assert result["operating_income"] == {"current": None, "prior": None, "prior2": None}
    assert result["depreciation_amortization"] == {"current": None, "prior": None, "prior2": None}


@patch("yf_client.yf.Ticker")
def test_get_financials_nan_cell_returns_none(mock_ticker_cls):
    balance_sheet = pd.DataFrame(
        {
            pd.Timestamp("2023-12-31"): {
                "Total Assets": 1000.0,
                "Total Liabilities Net Minority Interest": 400.0,
                "Cash And Cash Equivalents": 50.0,
            },
            pd.Timestamp("2022-12-31"): {
                "Total Assets": float("nan"),  # NaN value for prior year
                "Total Liabilities Net Minority Interest": 350.0,
                "Cash And Cash Equivalents": 40.0,
            },
        }
    )
    income_stmt = pd.DataFrame()
    cashflow = pd.DataFrame()

    mock_ticker = MagicMock()
    mock_ticker.balance_sheet = balance_sheet
    mock_ticker.income_stmt = income_stmt
    mock_ticker.cashflow = cashflow
    mock_ticker_cls.return_value = mock_ticker

    result = get_financials("AAPL")

    # NaN cell should resolve to None
    assert result["total_assets"] == {"current": 1000.0, "prior": None}
    # Non-NaN cells should resolve normally
    assert result["total_liabilities"] == {"current": 400.0, "prior": 350.0}
    assert result["cash_and_equivalents"] == {"current": 50.0, "prior": 40.0}


@patch("yf_client.yf.Ticker")
def test_get_depreciation_amortization_covers_three_years_for_normalization(mock_ticker_cls):
    """Korean filers leave D&A out of the statements DART serves, so the whole
    normalization window has to come from the cash flow statement — a missing
    third year would exclude the target from its own valuation."""
    mock_ticker = MagicMock()
    mock_ticker.cashflow = _cashflow_df(
        {"Depreciation And Amortization": [46.9, 40.1, 38.0]}, [2025, 2024, 2023],
    )
    mock_ticker_cls.return_value = mock_ticker

    result = get_depreciation_amortization("005930.KS", "2025")

    assert result == {"current": 46.9, "prior": 40.1, "prior2": 38.0}
