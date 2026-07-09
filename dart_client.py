import io
import zipfile
import xml.etree.ElementTree as ET

import requests

CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"


class DartApiError(Exception):
    pass


def fetch_corp_code_map(api_key: str) -> dict[str, str]:
    """Downloads DART's corp code list and returns a dict mapping
    6-digit stock_code -> 8-digit corp_code for all companies that have
    a stock_code (i.e., are listed).
    """
    response = requests.get(CORP_CODE_URL, params={"crtfc_key": api_key}, timeout=30)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "")
    if "zip" not in content_type and response.content[:2] != b"PK":
        raise DartApiError(
            f"Expected a ZIP file from DART corpCode API, got: {response.text[:200]}"
        )
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        xml_bytes = zf.read("CORPCODE.xml")
    root = ET.fromstring(xml_bytes)
    stock_code_to_corp_code: dict[str, str] = {}
    for item in root.iter("list"):
        stock_code = (item.findtext("stock_code") or "").strip()
        corp_code = (item.findtext("corp_code") or "").strip()
        if stock_code:
            stock_code_to_corp_code[stock_code] = corp_code
    return stock_code_to_corp_code


def get_corp_code(stock_code: str, api_key: str) -> str:
    """Returns the DART corp_code for a given 6-digit stock code.

    Raises DartApiError if the stock code is not found in DART's listing.
    """
    corp_map = fetch_corp_code_map(api_key)
    corp_code = corp_map.get(stock_code)
    if corp_code is None:
        raise DartApiError(f"Stock code {stock_code} not found in DART corp code list")
    return corp_code
