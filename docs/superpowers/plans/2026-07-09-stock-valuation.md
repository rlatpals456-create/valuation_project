# Stock Valuation Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python CLI that values a Korean listed target company by applying the
average EV/EBITDA multiple of an auto-selected global peer group, and writes the result
to a 2-sheet Excel workbook.

**Architecture:** Six flat modules at the project root (`config`, `dart_client`,
`yf_client`, `valuation`, `excel_export`, `main`), each with one responsibility and a
matching `tests/test_*.py`. All external HTTP/library calls (DART REST API, yfinance) are
mocked in tests — no test hits the network.

**Tech Stack:** Python 3.11+, `requests`, `yfinance`, `pandas`, `openpyxl`, `pytest`.

## Global Constraints

- Project root: `C:\Users\ksm15\.local\bin\stock-valuation` (new local-only git repo, no remote).
- Target company input is always a 6-digit Korean stock code; peers may be Korean or foreign.
- DART annual report code is `11011`; consolidated statements (`fs_div="CFS"`) are the default.
- EV formula: `EV = market_cap + total_debt - cash_and_equivalents`.
- EBITDA formula: `operating_income + depreciation_and_amortization`, falling back to
  `operating_income` alone when D&A is unavailable (with a stderr warning).
- Negative-EBITDA fallback (peers only): if current-year EBITDA < 0, use prior-year EBITDA;
  if prior-year EBITDA is also < 0 or unavailable, exclude the peer from the average.
- Default peer count is 15, overridable via `--peer-count`.
- Foreign peers' total assets/liabilities are shown in local currency (no FX conversion).
- No test may perform real network I/O — all of `requests.get`, `yfinance.Ticker`,
  `yfinance.screen`, and `yfinance.EquityQuery` are mocked via `unittest.mock.patch`.

---

## Task 1: Project scaffolding + config module

**Files:**
- Create: `requirements.txt`
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `load_dart_api_key(env_path: str | None = None) -> str`, `class ConfigError(Exception)`

- [ ] **Step 1: Create scaffolding files**

`requirements.txt`:
```
requests>=2.31
yfinance>=0.2.40
pandas>=2.0
openpyxl>=3.1
pytest>=8.0
```

`pyproject.toml`:
```toml
[tool.pytest.ini_options]
pythonpath = ["."]
testpaths = ["tests"]
```

`.gitignore`:
```
__pycache__/
*.pyc
.venv/
venv/
.env
*.xlsx
```

- [ ] **Step 2: Write failing tests for config.py**

`tests/test_config.py`:
```python
import pytest

from config import load_dart_api_key, ConfigError


def test_load_dart_api_key_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DART_API_KEY", "test-key-123")
    result = load_dart_api_key(env_path=str(tmp_path / "nonexistent.env"))
    assert result == "test-key-123"


def test_load_dart_api_key_from_dotenv_file(monkeypatch, tmp_path):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DART_API_KEY=from-dotenv-456\n", encoding="utf-8")
    result = load_dart_api_key(env_path=str(env_file))
    assert result == "from-dotenv-456"


def test_load_dart_api_key_missing_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        load_dart_api_key(env_path=str(tmp_path / "nonexistent.env"))
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'config'`

- [ ] **Step 4: Implement config.py**

```python
import os
from pathlib import Path


class ConfigError(Exception):
    pass


def load_dart_api_key(env_path: str | None = None) -> str:
    """Loads DART_API_KEY from a .env file (if present) and the environment.

    Raises ConfigError if the key is missing or empty.
    """
    _load_dotenv_if_present(env_path)
    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "DART_API_KEY is not set. Set it as an environment variable "
            "or in a .env file in the project root."
        )
    return api_key


def _load_dotenv_if_present(env_path: str | None) -> None:
    path = Path(env_path) if env_path else Path(".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_config.py -v`
Expected: 3 passed

- [ ] **Step 6: Commit**

```bash
git add requirements.txt pyproject.toml .gitignore config.py tests/test_config.py
git commit -m "feat: add project scaffolding and DART API key config loader"
```

---

## Task 2: DART client — corp code lookup

**Files:**
- Create: `dart_client.py`
- Test: `tests/test_dart_client.py`

**Interfaces:**
- Consumes: nothing from earlier tasks
- Produces: `class DartApiError(Exception)`, `fetch_corp_code_map(api_key: str) -> dict[str, str]`,
  `get_corp_code(stock_code: str, api_key: str) -> str`

- [ ] **Step 1: Write failing tests**

`tests/test_dart_client.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_dart_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'dart_client'`

- [ ] **Step 3: Implement dart_client.py (corp code lookup section)**

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_dart_client.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add dart_client.py tests/test_dart_client.py
git commit -m "feat: add DART corp code lookup"
```

---

## Task 3: DART client — financial statement fetch + extraction

**Files:**
- Modify: `dart_client.py`
- Modify: `tests/test_dart_client.py`

**Interfaces:**
- Consumes: `DartApiError` from Task 2
- Produces:
  - `fetch_account_items(corp_code: str, api_key: str, year: str, fs_div: str = "CFS", reprt_code: str = "11011") -> list[dict]`
  - `extract_financials(account_items: list[dict]) -> dict` returning
    `{"total_assets": {"current": float|None, "prior": float|None}, "total_liabilities": {...},
    "operating_income": {...}, "cash_and_equivalents": {...}, "total_debt": {...},
    "depreciation_amortization": {...}}`

- [ ] **Step 1: Add failing tests**

Append to `tests/test_dart_client.py`:
```python
from dart_client import fetch_account_items, extract_financials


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
    assert result["operating_income"] == {"current": 60_000.0, "prior": -5_000.0}
    assert result["depreciation_amortization"] == {"current": 10_000.0, "prior": 9_000.0}


def test_extract_financials_missing_field_returns_none():
    accounts_without_da = [a for a in SAMPLE_ACCOUNTS if a["account_nm"] != "감가상각비"]
    result = extract_financials(accounts_without_da)
    assert result["depreciation_amortization"] == {"current": None, "prior": None}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_dart_client.py -v`
Expected: FAIL with `ImportError: cannot import name 'fetch_account_items'`

- [ ] **Step 3: Implement in dart_client.py**

Append to `dart_client.py`:
```python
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
    response = requests.get(
        FINANCIAL_STATEMENT_URL,
        params={
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bsns_year": year,
            "reprt_code": reprt_code,
            "fs_div": fs_div,
        },
        timeout=30,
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
    """Extracts standardized financial figures for both the current and
    prior year from a raw DART account item list.

    Returns a dict of dicts, e.g.:
        {"total_assets": {"current": 123.0, "prior": 110.0}, ...}
    Each leaf value is a float or None if that line item wasn't found.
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
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_dart_client.py -v`
Expected: 7 passed

- [ ] **Step 5: Commit**

```bash
git add dart_client.py tests/test_dart_client.py
git commit -m "feat: add DART financial statement fetch and field extraction"
```

---

## Task 4: yfinance client — sector/industry + market cap

**Files:**
- Create: `yf_client.py`
- Test: `tests/test_yf_client.py`

**Interfaces:**
- Produces:
  - `class YfDataError(Exception)`
  - `to_yf_ticker(stock_code: str, market: str = "KS") -> str`
  - `get_sector_industry(ticker: str) -> dict` returning `{"sector": str, "industry": str}`
  - `get_market_cap(ticker: str) -> float`
  - `get_currency(ticker: str) -> str` (returns `"UNKNOWN"` if not present in yfinance info)

- [ ] **Step 1: Write failing tests**

`tests/test_yf_client.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_yf_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'yf_client'`

- [ ] **Step 3: Implement yf_client.py**

```python
import yfinance as yf


class YfDataError(Exception):
    pass


def to_yf_ticker(stock_code: str, market: str = "KS") -> str:
    """Converts a 6-digit Korean stock code into a yfinance ticker symbol.

    market: "KS" for KOSPI, "KQ" for KOSDAQ.
    """
    return f"{stock_code}.{market}"


def get_sector_industry(ticker: str) -> dict:
    """Returns {"sector": str, "industry": str} for the given yfinance ticker.

    Raises YfDataError if sector/industry info is unavailable.
    """
    info = yf.Ticker(ticker).info
    sector = info.get("sector")
    industry = info.get("industry")
    if not sector or not industry:
        raise YfDataError(f"No sector/industry info available for ticker {ticker}")
    return {"sector": sector, "industry": industry}


def get_market_cap(ticker: str) -> float:
    """Returns the market capitalization for the given ticker.

    Raises YfDataError if market cap is unavailable.
    """
    info = yf.Ticker(ticker).info
    market_cap = info.get("marketCap")
    if market_cap is None:
        raise YfDataError(f"No market cap available for ticker {ticker}")
    return float(market_cap)


def get_currency(ticker: str) -> str:
    """Returns the reporting currency code (e.g. "USD", "KRW") for the given
    ticker, or "UNKNOWN" if yfinance has no currency info for it."""
    info = yf.Ticker(ticker).info
    return info.get("currency") or "UNKNOWN"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_yf_client.py -v`
Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
git add yf_client.py tests/test_yf_client.py
git commit -m "feat: add yfinance sector/industry and market cap lookup"
```

---

## Task 5: yfinance client — peer screener

**Files:**
- Modify: `yf_client.py`
- Modify: `tests/test_yf_client.py`

**Interfaces:**
- Consumes: nothing new
- Produces: `screen_peers(industry: str, count: int, exclude_ticker: str) -> list[dict]`
  returning `[{"ticker": str, "market_cap": float, "country": str}, ...]` sorted by
  market cap descending, length <= `count`.

- [ ] **Step 1: Add failing tests**

Append to `tests/test_yf_client.py`:
```python
from yf_client import screen_peers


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_yf_client.py -v`
Expected: FAIL with `ImportError: cannot import name 'screen_peers'`

- [ ] **Step 3: Implement in yf_client.py**

Append to `yf_client.py`:
```python
def screen_peers(industry: str, count: int, exclude_ticker: str) -> list[dict]:
    """Screens for the top `count` companies by market cap within `industry`,
    excluding `exclude_ticker` (the target company itself).

    Returns a list of dicts: {"ticker": str, "market_cap": float, "country": str}
    ordered by market cap descending. May return fewer than `count` items if
    the screener has fewer matches.
    """
    query = yf.EquityQuery("eq", ["industry", industry])
    response = yf.screen(query, sortField="intradaymarketcap", sortAsc=False, size=count + 1)
    quotes = response.get("quotes", [])

    peers = []
    for quote in quotes:
        ticker = quote.get("symbol")
        if not ticker or ticker == exclude_ticker:
            continue
        peers.append({
            "ticker": ticker,
            "market_cap": float(quote.get("marketCap", 0)),
            "country": quote.get("region", "UNKNOWN"),
        })
        if len(peers) == count:
            break
    return peers
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_yf_client.py -v`
Expected: 10 passed

- [ ] **Step 5: Commit**

```bash
git add yf_client.py tests/test_yf_client.py
git commit -m "feat: add yfinance industry peer screener"
```

---

## Task 6: yfinance client — financial statement extraction

**Files:**
- Modify: `yf_client.py`
- Modify: `tests/test_yf_client.py`

**Interfaces:**
- Consumes: nothing new
- Produces: `get_financials(ticker: str) -> dict` returning the same shape as
  `dart_client.extract_financials`.

- [ ] **Step 1: Add failing tests**

Append to `tests/test_yf_client.py`:
```python
import pandas as pd

from yf_client import get_financials


def test_get_financials_extracts_current_and_prior_year():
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

    with patch("yf_client.yf.Ticker") as mock_ticker_cls:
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
    assert result["operating_income"] == {"current": 60.0, "prior": -5.0}
    assert result["depreciation_amortization"] == {"current": 10.0, "prior": 9.0}


def test_get_financials_missing_row_returns_none():
    balance_sheet = pd.DataFrame({pd.Timestamp("2023-12-31"): {"Total Assets": 1000.0}})
    empty = pd.DataFrame()

    with patch("yf_client.yf.Ticker") as mock_ticker_cls:
        mock_ticker = MagicMock()
        mock_ticker.balance_sheet = balance_sheet
        mock_ticker.income_stmt = empty
        mock_ticker.cashflow = empty
        mock_ticker_cls.return_value = mock_ticker

        result = get_financials("AAPL")

    assert result["operating_income"] == {"current": None, "prior": None}
    assert result["depreciation_amortization"] == {"current": None, "prior": None}
```

Note: `pd` and `patch`/`MagicMock` are already imported near the top of
`tests/test_yf_client.py` from earlier tasks — add `import pandas as pd` alongside the
existing imports.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_yf_client.py -v`
Expected: FAIL with `ImportError: cannot import name 'get_financials'`

- [ ] **Step 3: Implement in yf_client.py**

Append to `yf_client.py`:
```python
def get_financials(ticker: str) -> dict:
    """Returns standardized financial figures for the current and prior
    fiscal year from yfinance, in the same shape as
    dart_client.extract_financials's return value.
    """
    t = yf.Ticker(ticker)
    balance_sheet = t.balance_sheet
    income_stmt = t.income_stmt
    cashflow = t.cashflow

    return {
        "total_assets": _two_year_row(balance_sheet, "Total Assets"),
        "total_liabilities": _two_year_row(balance_sheet, "Total Liabilities Net Minority Interest"),
        "cash_and_equivalents": _two_year_row(balance_sheet, "Cash And Cash Equivalents"),
        "total_debt": _two_year_row(balance_sheet, "Total Debt"),
        "operating_income": _two_year_row(income_stmt, "Operating Income"),
        "depreciation_amortization": _two_year_row(cashflow, "Depreciation And Amortization"),
    }


def _two_year_row(df, row_name: str) -> dict:
    """Extracts the current and prior year value of `row_name` from a
    yfinance financial statement DataFrame (rows=line items, columns=
    fiscal year-end dates, most recent first). Returns None for a year
    when the row or column is missing.
    """
    if df is None or df.empty or row_name not in df.index:
        return {"current": None, "prior": None}
    row = df.loc[row_name]
    current = row.iloc[0] if len(row) > 0 else None
    prior = row.iloc[1] if len(row) > 1 else None
    return {
        "current": float(current) if current is not None and not _is_nan(current) else None,
        "prior": float(prior) if prior is not None and not _is_nan(prior) else None,
    }


def _is_nan(value) -> bool:
    try:
        return value != value  # NaN check without importing math/pandas
    except TypeError:
        return False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_yf_client.py -v`
Expected: 12 passed

- [ ] **Step 5: Commit**

```bash
git add yf_client.py tests/test_yf_client.py
git commit -m "feat: add yfinance financial statement extraction"
```

---

## Task 7: Valuation core — Peer, EBITDA, EV, negative-EBITDA fallback

**Files:**
- Create: `valuation.py`
- Test: `tests/test_valuation.py`

**Interfaces:**
- Consumes: financials dict shape from Tasks 3/6 (`{"total_assets": {"current":..,"prior":..}, ...}`)
- Produces:
  - `@dataclass Peer` with fields `ticker, name, country, currency, market_cap, total_debt,
    cash, total_assets, total_liabilities, ebitda, ev, ev_ebitda, year_used, excluded,
    exclude_reason`
  - `compute_ebitda(operating_income: float | None, depreciation_amortization: float | None) -> float | None`
  - `compute_ev(market_cap: float, total_debt: float, cash: float) -> float`
  - `build_peer(ticker: str, name: str, country: str, currency: str, market_cap: float, financials: dict) -> Peer`

- [ ] **Step 1: Write failing tests**

`tests/test_valuation.py`:
```python
from valuation import compute_ebitda, compute_ev, build_peer


def _financials(op_income_cur, da_cur, op_income_prior, da_prior, total_debt=100.0, cash=50.0, assets=1000.0, liabilities=400.0):
    return {
        "operating_income": {"current": op_income_cur, "prior": op_income_prior},
        "depreciation_amortization": {"current": da_cur, "prior": da_prior},
        "total_debt": {"current": total_debt, "prior": total_debt},
        "cash_and_equivalents": {"current": cash, "prior": cash},
        "total_assets": {"current": assets, "prior": assets},
        "total_liabilities": {"current": liabilities, "prior": liabilities},
    }


def test_compute_ebitda_adds_da():
    assert compute_ebitda(100.0, 20.0) == 120.0


def test_compute_ebitda_falls_back_to_operating_income_when_da_missing():
    assert compute_ebitda(100.0, None) == 100.0


def test_compute_ebitda_returns_none_when_operating_income_missing():
    assert compute_ebitda(None, 20.0) is None


def test_compute_ev():
    assert compute_ev(market_cap=1000.0, total_debt=200.0, cash=50.0) == 1150.0


def test_build_peer_uses_current_year_when_ebitda_positive():
    peer = build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
    )
    assert peer.year_used == "current"
    assert peer.ebitda == 120.0
    assert peer.excluded is False
    assert peer.ev == 1000.0 + 100.0 - 50.0
    assert peer.ev_ebitda == peer.ev / 120.0


def test_build_peer_falls_back_to_prior_year_when_current_ebitda_negative():
    peer = build_peer(
        "XYZ", "XYZ Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(op_income_cur=-30.0, da_cur=5.0, op_income_prior=40.0, da_prior=10.0),
    )
    assert peer.year_used == "prior"
    assert peer.ebitda == 50.0
    assert peer.excluded is False


def test_build_peer_excluded_when_both_years_negative():
    peer = build_peer(
        "BAD", "Bad Corp", "kr", "KRW", market_cap=500.0,
        financials=_financials(op_income_cur=-30.0, da_cur=5.0, op_income_prior=-40.0, da_prior=10.0),
    )
    assert peer.excluded is True
    assert peer.exclude_reason == "2개년 연속 EBITDA 적자"
    assert peer.ev_ebitda is None


def test_build_peer_warns_when_da_missing_for_current_year(capsys):
    build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=None, op_income_prior=90.0, da_prior=15.0),
    )
    captured = capsys.readouterr()
    assert "AAPL" in captured.err
    assert "감가상각비" in captured.err


def test_build_peer_no_warning_when_da_present(capsys):
    build_peer(
        "AAPL", "Apple", "us", "USD", market_cap=1000.0,
        financials=_financials(op_income_cur=100.0, da_cur=20.0, op_income_prior=90.0, da_prior=15.0),
    )
    captured = capsys.readouterr()
    assert captured.err == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_valuation.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'valuation'`

- [ ] **Step 3: Implement valuation.py**

```python
import sys
from dataclasses import dataclass


@dataclass
class Peer:
    ticker: str
    name: str
    country: str
    currency: str
    market_cap: float
    total_debt: float
    cash: float
    total_assets: float | None
    total_liabilities: float | None
    ebitda: float | None
    ev: float
    ev_ebitda: float | None
    year_used: str  # "current" or "prior"
    excluded: bool
    exclude_reason: str | None


def compute_ebitda(operating_income: float | None, depreciation_amortization: float | None) -> float | None:
    """Returns operating_income + D&A, or just operating_income if D&A is
    unavailable. Returns None if operating_income itself is unavailable."""
    if operating_income is None:
        return None
    if depreciation_amortization is None:
        return operating_income
    return operating_income + depreciation_amortization


def compute_ev(market_cap: float, total_debt: float, cash: float) -> float:
    return market_cap + total_debt - cash


def build_peer(
    ticker: str,
    name: str,
    country: str,
    currency: str,
    market_cap: float,
    financials: dict,
) -> Peer:
    """Builds a Peer from raw financial figures (in the shape returned by
    dart_client.extract_financials / yf_client.get_financials), applying the
    negative-EBITDA fallback rule:
      - if current-year EBITDA < 0, use prior-year EBITDA instead
      - if prior-year EBITDA is also < 0 or unavailable, exclude the peer
    EV is always computed from current-year total_debt/cash.
    """
    total_debt = financials["total_debt"]["current"] or 0.0
    cash = financials["cash_and_equivalents"]["current"] or 0.0
    ev = compute_ev(market_cap, total_debt, cash)

    current_da = financials["depreciation_amortization"]["current"]
    prior_da = financials["depreciation_amortization"]["prior"]
    current_ebitda = compute_ebitda(financials["operating_income"]["current"], current_da)

    year_used = "current"
    ebitda = current_ebitda
    excluded = False
    exclude_reason = None
    da_used = current_da

    if ebitda is None or ebitda < 0:
        prior_ebitda = compute_ebitda(financials["operating_income"]["prior"], prior_da)
        if prior_ebitda is None or prior_ebitda < 0:
            excluded = True
            exclude_reason = "2개년 연속 EBITDA 적자"
            ebitda = current_ebitda
            year_used = "current"
            da_used = current_da
        else:
            ebitda = prior_ebitda
            year_used = "prior"
            da_used = prior_da

    if da_used is None:
        print(
            f"경고: {ticker} {year_used}년도 감가상각비 데이터 없음, "
            "영업이익만으로 EBITDA 근사",
            file=sys.stderr,
        )

    ev_ebitda = None if (excluded or ebitda is None or ebitda == 0) else ev / ebitda

    return Peer(
        ticker=ticker,
        name=name,
        country=country,
        currency=currency,
        market_cap=market_cap,
        total_debt=total_debt,
        cash=cash,
        total_assets=financials["total_assets"]["current"],
        total_liabilities=financials["total_liabilities"]["current"],
        ebitda=ebitda,
        ev=ev,
        ev_ebitda=ev_ebitda,
        year_used=year_used,
        excluded=excluded,
        exclude_reason=exclude_reason,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_valuation.py -v`
Expected: 9 passed

- [ ] **Step 5: Commit**

```bash
git add valuation.py tests/test_valuation.py
git commit -m "feat: add Peer model with EV/EBITDA and negative-EBITDA fallback"
```

---

## Task 8: Valuation core — average multiple + target valuation

**Files:**
- Modify: `valuation.py`
- Modify: `tests/test_valuation.py`

**Interfaces:**
- Consumes: `Peer` from Task 7
- Produces:
  - `@dataclass TargetValuation` with fields `corp_name, ticker, industry, peer_count_used,
    average_ev_ebitda, target_ebitda, implied_ev, target_net_debt, implied_equity_value`
  - `average_ev_ebitda(peers: list[Peer]) -> float` (raises `ValueError` if no valid peers)
  - `value_target(corp_name: str, ticker: str, industry: str, peers: list[Peer],
    target_ebitda: float, target_total_debt: float, target_cash: float) -> TargetValuation`

- [ ] **Step 1: Add failing tests**

Append to `tests/test_valuation.py`:
```python
import pytest

from valuation import Peer, average_ev_ebitda, value_target


def _peer(ev_ebitda, excluded=False):
    return Peer(
        ticker="T", name="T", country="kr", currency="KRW", market_cap=0.0,
        total_debt=0.0, cash=0.0, total_assets=None, total_liabilities=None,
        ebitda=100.0, ev=0.0, ev_ebitda=ev_ebitda, year_used="current",
        excluded=excluded, exclude_reason="reason" if excluded else None,
    )


def test_average_ev_ebitda_ignores_excluded_peers():
    peers = [_peer(10.0), _peer(20.0), _peer(None, excluded=True)]
    assert average_ev_ebitda(peers) == 15.0


def test_average_ev_ebitda_raises_when_no_valid_peers():
    peers = [_peer(None, excluded=True)]
    with pytest.raises(ValueError):
        average_ev_ebitda(peers)


def test_value_target_computes_implied_equity_value():
    peers = [_peer(10.0), _peer(20.0)]
    result = value_target(
        corp_name="Test Corp", ticker="005930", industry="Semiconductors",
        peers=peers, target_ebitda=1000.0, target_total_debt=500.0, target_cash=200.0,
    )
    assert result.average_ev_ebitda == 15.0
    assert result.implied_ev == 15000.0
    assert result.target_net_debt == 300.0
    assert result.implied_equity_value == 14700.0
    assert result.peer_count_used == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_valuation.py -v`
Expected: FAIL with `ImportError: cannot import name 'average_ev_ebitda'`

- [ ] **Step 3: Implement in valuation.py**

Append to `valuation.py`:
```python
@dataclass
class TargetValuation:
    corp_name: str
    ticker: str
    industry: str
    peer_count_used: int
    average_ev_ebitda: float
    target_ebitda: float
    implied_ev: float
    target_net_debt: float
    implied_equity_value: float


def average_ev_ebitda(peers: list[Peer]) -> float:
    """Arithmetic mean of ev_ebitda across non-excluded peers.

    Raises ValueError if no valid peers remain.
    """
    valid = [p.ev_ebitda for p in peers if not p.excluded and p.ev_ebitda is not None]
    if not valid:
        raise ValueError("No valid peers with a computable EV/EBITDA multiple")
    return sum(valid) / len(valid)


def value_target(
    corp_name: str,
    ticker: str,
    industry: str,
    peers: list[Peer],
    target_ebitda: float,
    target_total_debt: float,
    target_cash: float,
) -> TargetValuation:
    avg_multiple = average_ev_ebitda(peers)
    implied_ev = avg_multiple * target_ebitda
    target_net_debt = target_total_debt - target_cash
    implied_equity_value = implied_ev - target_net_debt
    peer_count_used = sum(1 for p in peers if not p.excluded)

    return TargetValuation(
        corp_name=corp_name,
        ticker=ticker,
        industry=industry,
        peer_count_used=peer_count_used,
        average_ev_ebitda=avg_multiple,
        target_ebitda=target_ebitda,
        implied_ev=implied_ev,
        target_net_debt=target_net_debt,
        implied_equity_value=implied_equity_value,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_valuation.py -v`
Expected: 12 passed

- [ ] **Step 5: Commit**

```bash
git add valuation.py tests/test_valuation.py
git commit -m "feat: add average EV/EBITDA and target valuation calculation"
```

---

## Task 9: Excel export

**Files:**
- Create: `excel_export.py`
- Test: `tests/test_excel_export.py`

**Interfaces:**
- Consumes: `Peer`, `TargetValuation` from Tasks 7/8
- Produces: `export_to_excel(valuation: TargetValuation, peers: list[Peer], output_path: str) -> None`

- [ ] **Step 1: Write failing tests**

`tests/test_excel_export.py`:
```python
from openpyxl import load_workbook

from valuation import Peer, TargetValuation
from excel_export import export_to_excel


def _sample_peer():
    return Peer(
        ticker="AAPL", name="Apple", country="us", currency="USD",
        market_cap=3000.0, total_debt=100.0, cash=50.0, total_assets=5000.0,
        total_liabilities=2000.0, ebitda=120.0, ev=3050.0, ev_ebitda=25.4,
        year_used="current", excluded=False, exclude_reason=None,
    )


def _sample_valuation():
    return TargetValuation(
        corp_name="Test Corp", ticker="005930", industry="Semiconductors",
        peer_count_used=1, average_ev_ebitda=25.4, target_ebitda=1000.0,
        implied_ev=25400.0, target_net_debt=300.0, implied_equity_value=25100.0,
    )


def test_export_to_excel_creates_two_sheets(tmp_path):
    output_path = tmp_path / "result.xlsx"

    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    workbook = load_workbook(output_path)
    assert workbook.sheetnames == ["요약", "동종기업 상세"]


def test_export_to_excel_summary_sheet_contents(tmp_path):
    output_path = tmp_path / "result.xlsx"
    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    workbook = load_workbook(output_path)
    summary = workbook["요약"]
    rows = list(summary.iter_rows(values_only=True))
    assert rows[0] == ("항목", "값")
    assert ("추정 지분(자본)가치", 25100.0) in rows


def test_export_to_excel_detail_sheet_contents(tmp_path):
    output_path = tmp_path / "result.xlsx"
    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    workbook = load_workbook(output_path)
    detail = workbook["동종기업 상세"]
    rows = list(detail.iter_rows(values_only=True))
    assert rows[0][0] == "기업명"
    assert rows[1][0] == "Apple"
    assert rows[1][9] == 25.4  # EV/EBITDA column
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_excel_export.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'excel_export'`

- [ ] **Step 3: Implement excel_export.py**

```python
from openpyxl import Workbook

from valuation import Peer, TargetValuation

SUMMARY_HEADERS = ["항목", "값"]
DETAIL_HEADERS = [
    "기업명", "티커", "국가", "통화", "시가총액", "총차입금", "현금성자산",
    "EV", "EBITDA", "EV/EBITDA", "사용연도", "총자산", "총부채", "제외여부", "제외사유",
]


def export_to_excel(valuation: TargetValuation, peers: list[Peer], output_path: str) -> None:
    workbook = Workbook()
    _write_summary_sheet(workbook.active, valuation)
    detail_sheet = workbook.create_sheet("동종기업 상세")
    _write_detail_sheet(detail_sheet, peers)
    workbook.save(output_path)


def _write_summary_sheet(sheet, valuation: TargetValuation) -> None:
    sheet.title = "요약"
    sheet.append(SUMMARY_HEADERS)
    rows = [
        ("목표기업명", valuation.corp_name),
        ("종목코드", valuation.ticker),
        ("업종", valuation.industry),
        ("사용된 동종기업 수 (제외 후)", valuation.peer_count_used),
        ("평균 EV/EBITDA", valuation.average_ev_ebitda),
        ("목표기업 EBITDA", valuation.target_ebitda),
        ("추정 EV", valuation.implied_ev),
        ("목표기업 순차입금", valuation.target_net_debt),
        ("추정 지분(자본)가치", valuation.implied_equity_value),
    ]
    for row in rows:
        sheet.append(row)


def _write_detail_sheet(sheet, peers: list[Peer]) -> None:
    sheet.append(DETAIL_HEADERS)
    for peer in peers:
        sheet.append([
            peer.name, peer.ticker, peer.country, peer.currency,
            peer.market_cap, peer.total_debt, peer.cash, peer.ev, peer.ebitda,
            peer.ev_ebitda, peer.year_used, peer.total_assets,
            peer.total_liabilities, peer.excluded, peer.exclude_reason,
        ])
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_excel_export.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add excel_export.py tests/test_excel_export.py
git commit -m "feat: add 2-sheet Excel export"
```

---

## Task 10: CLI orchestration (main.py)

**Files:**
- Create: `main.py`
- Test: `tests/test_main.py`

**Interfaces:**
- Consumes:
  - `config.load_dart_api_key`, `config.ConfigError`
  - `dart_client.get_corp_code`, `dart_client.fetch_account_items`,
    `dart_client.extract_financials`, `dart_client.DartApiError`
  - `yf_client.to_yf_ticker`, `yf_client.get_sector_industry`, `yf_client.get_market_cap`,
    `yf_client.get_currency`, `yf_client.screen_peers`, `yf_client.get_financials`,
    `yf_client.YfDataError`
  - `valuation.build_peer`, `valuation.value_target`, `valuation.Peer`
  - `excel_export.export_to_excel`
- Produces: `parse_args(argv: list[str]) -> argparse.Namespace`,
  `is_korean_ticker(ticker: str) -> bool`,
  `build_peer_from_ticker(ticker: str, country: str, api_key: str) -> Peer`,
  `run(argv: list[str]) -> str` (returns output file path), `main() -> None`

- [ ] **Step 1: Write failing tests**

`tests/test_main.py`:
```python
from unittest.mock import patch, MagicMock

from valuation import Peer
from main import run, build_peer_from_ticker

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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_main.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'main'`

- [ ] **Step 3: Implement main.py**

```python
import argparse
import sys
from datetime import date

from config import load_dart_api_key, ConfigError
from dart_client import get_corp_code, fetch_account_items, extract_financials, DartApiError
from yf_client import (
    to_yf_ticker, get_sector_industry, get_market_cap, get_currency, screen_peers,
    get_financials, YfDataError,
)
from valuation import build_peer, value_target, Peer
from excel_export import export_to_excel

MOST_RECENT_FISCAL_YEAR = str(date.today().year - 1)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="동종기업 비교를 통한 기업가치 평가")
    parser.add_argument("--target", required=True, help="평가 대상 6자리 종목코드")
    parser.add_argument("--peer-count", type=int, default=15, help="동종기업 개수 (기본 15)")
    parser.add_argument("--output", default=None, help="결과 엑셀 파일 경로")
    return parser.parse_args(argv)


def is_korean_ticker(ticker: str) -> bool:
    return ticker.endswith(".KS") or ticker.endswith(".KQ")


def build_peer_from_ticker(ticker: str, country: str, api_key: str) -> Peer:
    market_cap = get_market_cap(ticker)
    currency = get_currency(ticker)
    if is_korean_ticker(ticker):
        stock_code = ticker.split(".")[0]
        corp_code = get_corp_code(stock_code, api_key)
        accounts = fetch_account_items(corp_code, api_key, MOST_RECENT_FISCAL_YEAR)
        financials = extract_financials(accounts)
    else:
        financials = get_financials(ticker)
    return build_peer(ticker, ticker, country, currency, market_cap, financials)


def run(argv: list[str]) -> str:
    args = parse_args(argv)
    api_key = load_dart_api_key()

    target_ticker = to_yf_ticker(args.target)
    sector_industry = get_sector_industry(target_ticker)
    corp_code = get_corp_code(args.target, api_key)
    target_accounts = fetch_account_items(corp_code, api_key, MOST_RECENT_FISCAL_YEAR)
    target_financials = extract_financials(target_accounts)
    target_peer = build_peer(
        target_ticker, args.target, "kr", "KRW",
        get_market_cap(target_ticker), target_financials,
    )

    peer_candidates = screen_peers(
        sector_industry["industry"], count=args.peer_count, exclude_ticker=target_ticker,
    )
    if len(peer_candidates) < args.peer_count:
        print(
            f"경고: 요청한 동종기업 수({args.peer_count})보다 적은 "
            f"{len(peer_candidates)}개만 조회됨",
            file=sys.stderr,
        )
    peers = [build_peer_from_ticker(p["ticker"], p["country"], api_key) for p in peer_candidates]

    valuation = value_target(
        corp_name=args.target,
        ticker=args.target,
        industry=sector_industry["industry"],
        peers=peers,
        target_ebitda=target_peer.ebitda,
        target_total_debt=target_financials["total_debt"]["current"] or 0.0,
        target_cash=target_financials["cash_and_equivalents"]["current"] or 0.0,
    )
    if valuation.peer_count_used < 2:
        print(
            f"경고: 유효한 동종기업이 {valuation.peer_count_used}개뿐이라 "
            "평균 배수의 신뢰도가 낮을 수 있음",
            file=sys.stderr,
        )

    output_path = args.output or f"valuation_{args.target}_{date.today():%Y%m%d}.xlsx"
    export_to_excel(valuation, peers, output_path)
    return output_path


def main() -> None:
    try:
        output_path = run(sys.argv[1:])
    except (ConfigError, DartApiError, YfDataError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"완료: {output_path}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_main.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add main.py tests/test_main.py
git commit -m "feat: add CLI orchestration for peer valuation workflow"
```

---

## Task 11: Full test suite verification + README

**Files:**
- Create: `README.md`

**Interfaces:**
- Consumes: nothing new (documentation only)

- [ ] **Step 1: Run the full test suite**

Run: `pytest -v`
Expected: all tests across `tests/test_config.py`, `tests/test_dart_client.py`,
`tests/test_yf_client.py`, `tests/test_valuation.py`, `tests/test_excel_export.py`,
`tests/test_main.py` pass (42 passed).

- [ ] **Step 2: Write README.md**

```markdown
# stock-valuation

동종기업(피어그룹)의 EV/EBITDA 배수를 활용해 한국 상장사의 기업가치를 추정하고
엑셀로 출력하는 CLI 도구.

## 설치

pip install -r requirements.txt

## 설정

DART_API_KEY 환경변수 또는 프로젝트 루트의 .env 파일에 발급받은 DART Open API 키를 설정한다.

    DART_API_KEY=발급받은_키

## 실행

    python main.py --target 005930 --peer-count 15 --output result.xlsx

- --target: 평가 대상 한국 상장사 6자리 종목코드 (필수)
- --peer-count: 동종기업 개수, 기본값 15
- --output: 결과 엑셀 파일 경로, 기본값 valuation_<종목코드>_<날짜>.xlsx

## 테스트

    pytest -v

## 알려진 제약

- yfinance는 비공식 라이브러리로 Yahoo Finance 내부 API를 사용하므로 스펙 변경이나
  호출 차단 위험이 있다.
- DART 재무제표의 감가상각비 계정 태깅이 기업마다 상이해 EBITDA 산출 정확도에
  편차가 있을 수 있다.
```

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add README with setup and usage instructions"
```
