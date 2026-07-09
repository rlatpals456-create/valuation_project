import io
import zipfile
from unittest.mock import patch, MagicMock

import pytest

from dart_client import fetch_corp_code_map, get_corp_code, DartApiError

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
