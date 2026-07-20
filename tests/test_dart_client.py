import io
import zipfile
from unittest.mock import patch, MagicMock

import pytest
import requests

from dart_client import fetch_corp_code_map, get_corp_code, DartApiError, fetch_account_items, extract_financials

SAMPLE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<result>
    <list>
        <corp_code>00126380</corp_code>
        <corp_name>Samsung Electronics</corp_name>
        <stock_code>005930</stock_code>
        <modify_date>20240101</modify_date>
    </list>
    <list>
        <corp_code>00164779</corp_code>
        <corp_name>Samsung Life Insurance Unlisted Sub</corp_name>
        <stock_code></stock_code>
        <modify_date>20240101</modify_date>
    </list>
</result>
"""


def _zip_bytes(xml_content: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("CORPCODE.xml", xml_content)
    return buf.getvalue()


def _mock_response():
    mock_response = MagicMock()
    mock_response.content = _zip_bytes(SAMPLE_XML)
    mock_response.headers = {"Content-Type": "application/zip"}
    mock_response.raise_for_status = MagicMock()
    return mock_response


@patch("dart_client.requests.get")
def test_fetch_corp_code_map_parses_zip(mock_get):
    mock_get.return_value = _mock_response()

    result = fetch_corp_code_map("dummy-key")

    assert result == {"005930": "00126380"}


@patch("dart_client.requests.get")
def test_get_corp_code_found(mock_get):
    mock_get.return_value = _mock_response()

    assert get_corp_code("005930", "dummy-key") == "00126380"


@patch("dart_client.requests.get")
def test_get_corp_code_not_found_raises(mock_get):
    mock_get.return_value = _mock_response()

    with pytest.raises(DartApiError):
        get_corp_code("999999", "dummy-key")


@patch("dart_client.fetch_corp_code_map")
def test_get_corp_code_uses_provided_map_without_fetching(mock_fetch_map):
    corp_code = get_corp_code("005930", "dummy-key", corp_code_map={"005930": "00126380"})

    assert corp_code == "00126380"
    mock_fetch_map.assert_not_called()


@patch("dart_client.fetch_corp_code_map")
def test_get_corp_code_falls_back_to_fetching_when_map_not_provided(mock_fetch_map):
    mock_fetch_map.return_value = {"005930": "00126380"}

    corp_code = get_corp_code("005930", "dummy-key")

    assert corp_code == "00126380"
    mock_fetch_map.assert_called_once_with("dummy-key")


@patch("dart_client.fetch_corp_code_map")
def test_get_corp_code_not_found_in_provided_map_raises(mock_fetch_map):
    with pytest.raises(DartApiError):
        get_corp_code("999999", "dummy-key", corp_code_map={"005930": "00126380"})
    mock_fetch_map.assert_not_called()


def _account(sj_div, account_nm, thstrm, frmtrm):
    return {
        "sj_div": sj_div,
        "account_nm": account_nm,
        "thstrm_amount": thstrm,
        "frmtrm_amount": frmtrm,
    }


SAMPLE_ACCOUNTS = [
    _account("BS", "자산총계", "1000000", "900000"),
    _account("BS", "부채총계", "400000", "350000"),
    _account("BS", "현금및현금성자산", "50000", "40000"),
    _account("BS", "단기차입금", "20000", "15000"),
    _account("BS", "장기차입금", "80000", "70000"),
    _account("IS", "영업이익", "60000", "-5000"),
    _account("CF", "감가상각비", "10000", "9000"),
]


@patch("dart_client.requests.get")
def test_fetch_account_items_returns_list(mock_get):
    mock_response = MagicMock()
    mock_response.json.return_value = {"status": "000", "message": "정상", "list": SAMPLE_ACCOUNTS}
    mock_response.raise_for_status = MagicMock()
    mock_get.return_value = mock_response

    result = fetch_account_items("00126380", "dummy-key", "2023")

    assert result == SAMPLE_ACCOUNTS


@patch("dart_client.requests.get")
def test_fetch_account_items_raises_on_error_status(mock_get):
    mock_response = MagicMock()
    mock_response.json.return_value = {"status": "013", "message": "조회된 데이터가 없습니다."}
    mock_response.raise_for_status = MagicMock()
    mock_get.return_value = mock_response

    with pytest.raises(DartApiError):
        fetch_account_items("00000000", "dummy-key", "2023")


def test_extract_financials_current_and_prior_year():
    result = extract_financials(SAMPLE_ACCOUNTS)

    assert result["total_assets"] == {"current": 1_000_000.0, "prior": 900_000.0}
    assert result["total_liabilities"] == {"current": 400_000.0, "prior": 350_000.0}
    assert result["cash_and_equivalents"] == {"current": 50_000.0, "prior": 40_000.0}
    assert result["total_debt"] == {"current": 100_000.0, "prior": 85_000.0}
    assert result["operating_income"] == {"current": 60_000.0, "prior": -5_000.0, "prior2": None}
    assert result["depreciation_amortization"] == {"current": 10_000.0, "prior": 9_000.0, "prior2": None}


def test_extract_financials_missing_field_returns_none():
    accounts_without_da = [a for a in SAMPLE_ACCOUNTS if a["account_nm"] != "감가상각비"]
    result = extract_financials(accounts_without_da)
    assert result["depreciation_amortization"] == {"current": None, "prior": None, "prior2": None}


def test_extract_financials_reads_three_years_of_flows_for_normalization():
    """A single year's operating income is wherever the cycle happens to sit —
    SK hynix swung +47tn, +23tn, -7.7tn across three filings. Normalizing needs
    all three; the balance sheet stays point-in-time because EV is."""
    items = [
        {"sj_nm": "손익계산서", "account_nm": "영업이익",
         "thstrm_amount": "60000", "frmtrm_amount": "-5000", "bfefrmtrm_amount": "30000"},
        {"sj_nm": "현금흐름표", "account_nm": "감가상각비",
         "thstrm_amount": "10000", "frmtrm_amount": "9000", "bfefrmtrm_amount": "8000"},
    ]

    result = extract_financials(items)

    assert result["operating_income"] == {
        "current": 60_000.0, "prior": -5_000.0, "prior2": 30_000.0,
    }
    assert result["depreciation_amortization"] == {
        "current": 10_000.0, "prior": 9_000.0, "prior2": 8_000.0,
    }


def test_extract_financials_leaves_balance_sheet_items_on_two_years():
    items = [
        {"sj_nm": "재무상태표", "account_nm": "자산총계",
         "thstrm_amount": "1000", "frmtrm_amount": "900", "bfefrmtrm_amount": "800"},
    ]

    assert set(extract_financials(items)["total_assets"]) == {"current", "prior"}


def test_network_failures_do_not_leak_the_api_key():
    """requests puts the failing URL — query string and all — into the
    exception message, so a DART timeout printed the key into the terminal and
    into any log the run was piped to."""
    key = "0123456789abcdef0123456789abcdef01234567"
    with patch("dart_client.requests.get") as mock_get:
        mock_get.side_effect = requests.ConnectTimeout(
            f"HTTPSConnectionPool(host='opendart.fss.or.kr', port=443): "
            f"Max retries exceeded with url: /api/corpCode.xml?crtfc_key={key}"
        )

        with pytest.raises(DartApiError) as exc:
            fetch_corp_code_map(key)

    assert key not in str(exc.value)
    assert "opendart.fss.or.kr" in str(exc.value)


def test_account_item_network_failures_do_not_leak_the_api_key():
    key = "0123456789abcdef0123456789abcdef01234567"
    with patch("dart_client.requests.get") as mock_get:
        mock_get.side_effect = requests.ConnectTimeout(f"boom crtfc_key={key}")

        with pytest.raises(DartApiError) as exc:
            fetch_account_items("00126380", key, "2025")

    assert key not in str(exc.value)
