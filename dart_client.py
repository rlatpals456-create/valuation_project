import io
import zipfile
import xml.etree.ElementTree as ET

import requests

CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"


class DartApiError(Exception):
    pass


def _get(url: str, params: dict, api_key: str):
    """Calls DART, converting transport failures into DartApiError with the
    API key stripped out.

    requests embeds the failing URL — query string included — in its exception
    message, so an unwrapped timeout printed the key straight to the terminal
    and into whatever log the run was piped to.
    """
    try:
        return requests.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        raise DartApiError(
            f"DART 요청 실패 ({url}): {str(exc).replace(api_key, '<redacted>')}"
        ) from None


def fetch_corp_code_map(api_key: str) -> dict[str, str]:
    """Downloads DART's corp code list and returns a dict mapping
    6-digit stock_code -> 8-digit corp_code for all companies that have
    a stock_code (i.e., are listed).
    """
    response = _get(CORP_CODE_URL, {"crtfc_key": api_key}, api_key)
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


def get_corp_code(stock_code: str, api_key: str, corp_code_map: dict[str, str] | None = None) -> str:
    """Returns the DART corp_code for a given 6-digit stock code.

    If `corp_code_map` is provided, it is used directly instead of downloading
    a fresh copy of DART's corp code archive. Pass the map once per run (see
    fetch_corp_code_map) to avoid re-downloading it for every lookup.

    Raises DartApiError if the stock code is not found in DART's listing.
    """
    if corp_code_map is None:
        corp_code_map = fetch_corp_code_map(api_key)
    corp_code = corp_code_map.get(stock_code)
    if corp_code is None:
        raise DartApiError(f"Stock code {stock_code} not found in DART corp code list")
    return corp_code


FINANCIAL_STATEMENT_URL = "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json"

TOTAL_ASSETS_NAMES = ["자산총계"]
TOTAL_LIABILITIES_NAMES = ["부채총계"]
OPERATING_INCOME_NAMES = ["영업이익", "영업이익(손실)"]
CASH_NAMES = ["현금및현금성자산"]
DEBT_ITEM_NAMES = [
    "단기차입금", "유동성장기차입금", "유동성사채", "장기차입금", "사채",
    "유동성장기부채",
]
DEPRECIATION_AMORTIZATION_NAMES = [
    "감가상각비", "유형자산감가상각비", "무형자산상각비",
]


def fetch_account_items(
    corp_code: str, api_key: str, year: str, fs_div: str = "CFS", reprt_code: str = "11011"
) -> list[dict]:
    """Calls DART's fnlttSinglAcntAll.json and returns the raw account list.

    fs_div: "CFS" for consolidated statements, "OFS" for standalone.
    reprt_code: "11011" is the annual report.
    """
    response = _get(
        FINANCIAL_STATEMENT_URL,
        {
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bsns_year": year,
            "reprt_code": reprt_code,
            "fs_div": fs_div,
        },
        api_key,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "000":
        raise DartApiError(
            f"DART API error {payload.get('status')}: {payload.get('message')}"
        )
    return payload.get("list", [])


def _parse_amount(raw: str | None) -> float | None:
    if raw is None or raw == "":
        return None
    return float(raw.replace(",", ""))


def _first_match_amount(items: list[dict], names: list[str], amount_key: str) -> float | None:
    for item in items:
        if item.get("account_nm") in names:
            return _parse_amount(item.get(amount_key))
    return None


def _sum_match_amount(items: list[dict], names: list[str], amount_key: str) -> float | None:
    total = 0.0
    found_any = False
    for item in items:
        if item.get("account_nm") in names:
            amount = _parse_amount(item.get(amount_key))
            if amount is not None:
                total += amount
                found_any = True
    return total if found_any else None


def extract_financials(account_items: list[dict]) -> dict:
    """Extracts standardized financial figures from a raw DART account item
    list.

    Returns a dict of dicts, e.g.:
        {"total_assets": {"current": 123.0, "prior": 110.0}, ...}
    Each leaf value is a float or None if that line item wasn't found.

    Income-statement and cash-flow lines (operating income, D&A) also carry
    "prior2", the third year DART serves, because a single year's earnings is
    wherever the cycle happens to sit. Balance-sheet lines carry two years
    only: debt and cash enter EV at their current value, not an average.
    """
    fields = {
        "total_assets": TOTAL_ASSETS_NAMES,
        "total_liabilities": TOTAL_LIABILITIES_NAMES,
        "operating_income": OPERATING_INCOME_NAMES,
        "cash_and_equivalents": CASH_NAMES,
    }
    result: dict = {}
    for field_name, names in fields.items():
        result[field_name] = {
            "current": _first_match_amount(account_items, names, "thstrm_amount"),
            "prior": _first_match_amount(account_items, names, "frmtrm_amount"),
        }
    result["total_debt"] = {
        "current": _sum_match_amount(account_items, DEBT_ITEM_NAMES, "thstrm_amount"),
        "prior": _sum_match_amount(account_items, DEBT_ITEM_NAMES, "frmtrm_amount"),
    }
    result["depreciation_amortization"] = {
        "current": _sum_match_amount(account_items, DEPRECIATION_AMORTIZATION_NAMES, "thstrm_amount"),
        "prior": _sum_match_amount(account_items, DEPRECIATION_AMORTIZATION_NAMES, "frmtrm_amount"),
    }
    # Flows carry a third year so EBITDA can be normalized over a cycle;
    # balance-sheet items stay point-in-time, since EV is measured today.
    result["operating_income"]["prior2"] = _first_match_amount(
        account_items, OPERATING_INCOME_NAMES, "bfefrmtrm_amount",
    )
    result["depreciation_amortization"]["prior2"] = _sum_match_amount(
        account_items, DEPRECIATION_AMORTIZATION_NAMES, "bfefrmtrm_amount",
    )
    return result
