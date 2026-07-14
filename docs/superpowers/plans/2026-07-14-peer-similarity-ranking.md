# Peer Similarity Ranking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace exact `industry`-string peer screening with a two-stage approach — broaden the screen to the target's `sector`, then re-rank the broader candidate pool by embedding-based semantic similarity of business descriptions — so that peers Yahoo's narrow industry taxonomy incorrectly excludes (e.g. TSM/Intel as Samsung Electronics peers) are recovered.

**Architecture:** `yf_client.screen_peers` is repurposed to query by `sector` instead of `industry` (same dedup/country logic, reused as-is). A new `peer_similarity.py` module embeds business summaries with a local `sentence-transformers` model and ranks candidates by cosine similarity to the target. `main.py`'s `run()` wires these together: fetch target's business summary, screen a broad pool (`BROAD_POOL_SIZE` candidates) by sector, fetch each candidate's business summary, then rank and truncate to `--peer-count`.

**Tech Stack:** Python, yfinance, `sentence-transformers` (new dependency, local CPU model `all-MiniLM-L6-v2`), numpy, pytest with `unittest.mock`.

## Global Constraints

- `BROAD_POOL_SIZE = 60` (bounds extra yfinance `.info` calls for business summaries).
- Embedding model: `sentence-transformers`'s `all-MiniLM-L6-v2`, loaded lazily as a module-level singleton, embeddings normalized so cosine similarity reduces to a dot product.
- Target business summary missing → raise `ValueError` immediately (mirrors the existing "목표기업의 EBITDA를 계산할 수 없습니다" pattern): `"{target}: 목표기업의 사업설명을 가져올 수 없어 유사도 기반 동종기업 선별이 불가능합니다"`.
- A candidate's business summary missing → skip that candidate only, print `"경고: {ticker} 사업설명 없음, 유사도 비교에서 제외"` to stderr, continue processing the rest (never crash the whole run for one bad candidate).
- No application-level text truncation for overlong business summaries — `sentence-transformers` truncates internally at its own token limit.
- `screen_peers`'s existing country-derivation (`_country_from_market`) and cross-listing dedup (`_company_dedup_key`) logic must be preserved unchanged — only the query field (`industry` → `sector`) and parameter name change.

---

### Task 1: `get_business_summary` in yf_client.py

**Files:**
- Modify: `yf_client.py`
- Test: `tests/test_yf_client.py`

**Interfaces:**
- Consumes: `yf.Ticker` (existing pattern, same as `get_currency`/`get_ticker_info`).
- Produces: `get_business_summary(ticker: str) -> str` — used by `main.py`'s `run()` and `_gather_candidate_summaries()` in Task 4.

- [ ] **Step 1: Add the failing tests**

Add to `tests/test_yf_client.py`, right after the `test_get_currency_defaults_to_unknown_when_missing` test (and add `get_business_summary` to the existing `from yf_client import (...)` line at the top of the file):

```python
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_yf_client.py -k get_business_summary -v`
Expected: FAIL — `ImportError: cannot import name 'get_business_summary'`.

- [ ] **Step 3: Implement**

Add to `yf_client.py`, right after `get_currency`:

```python
def get_business_summary(ticker: str) -> str:
    """Returns the yfinance "longBusinessSummary" for the given ticker, or ""
    if unavailable."""
    info = yf.Ticker(ticker).info
    return info.get("longBusinessSummary") or ""
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/test_yf_client.py -k get_business_summary -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add yf_client.py tests/test_yf_client.py
git commit -m "Add get_business_summary to yf_client"
```

---

### Task 2: Repurpose screen_peers to query by sector

**Files:**
- Modify: `yf_client.py`
- Test: `tests/test_yf_client.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `screen_peers(sector: str, count: int, exclude_ticker: str) -> list[dict]` (parameter renamed from `industry`; same return shape `{"ticker", "market_cap", "country"}` as before) — used by `main.py`'s `run()` in Task 4.

- [ ] **Step 1: Add a failing test locking in the sector-based query**

Add to `tests/test_yf_client.py`, right after `test_screen_peers_dedup_falls_back_to_short_name_then_symbol`:

```python
@patch("yf_client.yf.screen")
@patch("yf_client.yf.EquityQuery")
def test_screen_peers_queries_by_sector_not_industry(mock_query_cls, mock_screen):
    mock_query_cls.return_value = "mock-query"
    mock_screen.return_value = {"quotes": []}

    screen_peers("Technology", count=5, exclude_ticker="NONE.KS")

    mock_query_cls.assert_called_once_with("eq", ["sector", "Technology"])
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_yf_client.py -k queries_by_sector -v`
Expected: FAIL — `AssertionError` because the current implementation calls `EquityQuery("eq", ["industry", "Technology"])`, not `["sector", "Technology"]`.

- [ ] **Step 3: Implement**

In `yf_client.py`, replace the `screen_peers` function (keep `_country_from_market` and `_company_dedup_key` exactly as they are) with:

```python
def screen_peers(sector: str, count: int, exclude_ticker: str) -> list[dict]:
    """Screens for the top `count` distinct companies by market cap within
    `sector` (a broad yfinance sector such as "Technology" — broader than
    the narrower `industry` classification, which can incorrectly split a
    company's true competitors into a different industry bucket), excluding
    `exclude_ticker` (the target company itself) and deduplicating multiple
    listings of the same company (cross-listed tickers, preferred vs common
    shares) down to their highest-market-cap listing.

    Returns a list of dicts: {"ticker": str, "market_cap": float, "country": str}
    ordered by market cap descending. May return fewer than `count` items if
    the screener has fewer distinct-company matches.
    """
    query = yf.EquityQuery("eq", ["sector", sector])
    response = yf.screen(query, sortField="intradaymarketcap", sortAsc=False, size=count + 1)
    quotes = response.get("quotes", [])

    peers = []
    seen_companies = set()
    for quote in quotes:
        ticker = quote.get("symbol")
        if not ticker or ticker == exclude_ticker:
            continue
        company_key = _company_dedup_key(quote)
        if company_key in seen_companies:
            continue
        seen_companies.add(company_key)
        peers.append({
            "ticker": ticker,
            "market_cap": float(quote.get("marketCap", 0)),
            "country": _country_from_market(quote.get("market")),
        })
        if len(peers) == count:
            break
    return peers
```

- [ ] **Step 4: Run to verify all screen_peers tests pass**

Run: `python -m pytest tests/test_yf_client.py -v`
Expected: PASS (all tests in the file, including the 6 pre-existing `screen_peers` tests, which don't assert on the query field and so are unaffected by the rename).

- [ ] **Step 5: Commit**

```bash
git add yf_client.py tests/test_yf_client.py
git commit -m "Repurpose screen_peers to query by sector instead of industry"
```

---

### Task 3: peer_similarity.py (embedding + similarity ranking)

**Files:**
- Create: `peer_similarity.py`
- Test: `tests/test_peer_similarity.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `embed_texts(texts: list[str]) -> np.ndarray`, `rank_by_similarity(target_summary: str, candidates: list[dict], count: int) -> list[dict]` — used by `main.py`'s `run()` in Task 4. Each candidate dict is expected to have a `"summary"` key; other keys (`"ticker"`, `"market_cap"`, `"country"`) pass through unchanged.

- [ ] **Step 1: Add `sentence-transformers` to requirements.txt**

Replace the contents of `requirements.txt` with:

```
requests>=2.31
yfinance>=0.2.40
pandas>=2.0
openpyxl>=3.1
pytest>=8.0
sentence-transformers>=3.0
```

- [ ] **Step 2: Install the new dependency**

Run: `python -m pip install -r requirements.txt`
Expected: completes successfully (downloads `sentence-transformers` and `torch` — may take a few minutes and a few hundred MB depending on connection speed).

- [ ] **Step 3: Write the failing tests**

Create `tests/test_peer_similarity.py`:

```python
from unittest.mock import patch

import numpy as np

from peer_similarity import rank_by_similarity


def _candidate(ticker, summary="some business"):
    return {"ticker": ticker, "market_cap": 100.0, "country": "US", "summary": summary}


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_orders_by_descending_similarity(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],   # target
        [0.0, 1.0],   # candidate A: orthogonal, similarity 0
        [0.9, 0.1],   # candidate B: close, similarity ~0.9
        [1.0, 0.0],   # candidate C: identical, similarity 1.0
    ])
    candidates = [_candidate("A"), _candidate("B"), _candidate("C")]

    result = rank_by_similarity("target business", candidates, count=3)

    assert [c["ticker"] for c in result] == ["C", "B", "A"]


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_limits_to_count(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],
        [1.0, 0.0],
        [0.9, 0.1],
        [0.0, 1.0],
    ])
    candidates = [_candidate("A"), _candidate("B"), _candidate("C")]

    result = rank_by_similarity("target business", candidates, count=2)

    assert [c["ticker"] for c in result] == ["A", "B"]


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_excludes_candidates_with_empty_summary(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],   # target
        [1.0, 0.0],   # candidate A: has summary, kept
    ])
    candidates = [_candidate("A"), _candidate("B", summary="")]

    result = rank_by_similarity("target business", candidates, count=5)

    assert [c["ticker"] for c in result] == ["A"]
    mock_embed.assert_called_once_with(["target business", "some business"])


def test_rank_by_similarity_returns_empty_when_no_usable_candidates():
    result = rank_by_similarity("target business", [_candidate("A", summary="")], count=5)

    assert result == []
```

- [ ] **Step 4: Run to verify it fails**

Run: `python -m pytest tests/test_peer_similarity.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'peer_similarity'`.

- [ ] **Step 5: Implement**

Create `peer_similarity.py`:

```python
import numpy as np
from sentence_transformers import SentenceTransformer

_MODEL_NAME = "all-MiniLM-L6-v2"
_model = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(_MODEL_NAME)
    return _model


def embed_texts(texts: list[str]) -> np.ndarray:
    """Returns an (N, D) array of normalized embedding vectors for `texts`,
    using the local sentence-transformers model. Because the vectors are
    normalized, cosine similarity between any two rows reduces to their dot
    product.
    """
    return _get_model().encode(texts, normalize_embeddings=True)


def rank_by_similarity(target_summary: str, candidates: list[dict], count: int) -> list[dict]:
    """Ranks `candidates` (each a dict with a "summary" key) by cosine
    similarity of their "summary" text to `target_summary`, descending, and
    returns the top `count` candidate dicts unchanged (in ranked order).
    Candidates with an empty/missing summary are excluded before ranking.
    """
    usable = [c for c in candidates if c.get("summary")]
    if not usable:
        return []

    texts = [target_summary] + [c["summary"] for c in usable]
    vectors = embed_texts(texts)
    target_vector = vectors[0]
    candidate_vectors = vectors[1:]

    similarities = candidate_vectors @ target_vector
    ranked_indices = np.argsort(-similarities)
    ranked = [usable[i] for i in ranked_indices]
    return ranked[:count]
```

- [ ] **Step 6: Run to verify it passes**

Run: `python -m pytest tests/test_peer_similarity.py -v`
Expected: PASS (4 tests).

- [ ] **Step 7: Commit**

```bash
git add peer_similarity.py tests/test_peer_similarity.py requirements.txt
git commit -m "Add peer_similarity module for embedding-based peer ranking"
```

---

### Task 4: Wire sector-broadening + similarity ranking into main.py

**Files:**
- Modify: `main.py`
- Modify: `tests/test_main.py`

**Interfaces:**
- Consumes: `get_business_summary` (Task 1), `screen_peers(sector, count, exclude_ticker)` (Task 2), `rank_by_similarity(target_summary, candidates, count)` (Task 3).
- Produces: `_gather_candidate_summaries(candidates: list[dict]) -> list[dict]` (new private helper) and `BROAD_POOL_SIZE = 60` (new module constant) — no other task depends on these, this is the final integration point.

- [ ] **Step 1: Replace `main.py` with the updated content**

```python
import argparse
import sys
from datetime import date

from config import load_dart_api_key, ConfigError
from dart_client import (
    get_corp_code, fetch_account_items, extract_financials, fetch_corp_code_map, DartApiError,
)
from yf_client import (
    to_yf_ticker, get_sector_industry, get_ticker_info, get_business_summary, screen_peers,
    get_financials, YfDataError,
)
from peer_similarity import rank_by_similarity
from valuation import build_peer, value_target, Peer
from excel_export import export_to_excel

MOST_RECENT_FISCAL_YEAR = str(date.today().year - 1)
BROAD_POOL_SIZE = 60


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="동종기업 비교를 통한 기업가치 평가")
    parser.add_argument("--target", required=True, help="평가 대상 6자리 종목코드")
    parser.add_argument("--peer-count", type=int, default=15, help="동종기업 개수 (기본 15)")
    parser.add_argument("--output", default=None, help="결과 엑셀 파일 경로")
    return parser.parse_args(argv)


def is_korean_ticker(ticker: str) -> bool:
    return ticker.endswith(".KS") or ticker.endswith(".KQ")


def build_peer_from_ticker(
    ticker: str,
    country: str,
    api_key: str,
    corp_code_map: dict[str, str],
    industry: str = "",
) -> Peer:
    info = get_ticker_info(ticker)
    if is_korean_ticker(ticker):
        stock_code = ticker.split(".")[0]
        corp_code = get_corp_code(stock_code, api_key, corp_code_map)
        accounts = fetch_account_items(corp_code, api_key, MOST_RECENT_FISCAL_YEAR)
        financials = extract_financials(accounts)
    else:
        financials = get_financials(ticker)
    return build_peer(
        ticker, info["name"], country, info["currency"], info["market_cap"], financials,
        industry=industry,
    )


def _gather_candidate_summaries(candidates: list[dict]) -> list[dict]:
    """Fetches each candidate's business summary and attaches it as a
    "summary" key. Candidates with no summary available are dropped, with a
    stderr warning naming the ticker.
    """
    with_summary = []
    for candidate in candidates:
        summary = get_business_summary(candidate["ticker"])
        if not summary:
            print(
                f"경고: {candidate['ticker']} 사업설명 없음, 유사도 비교에서 제외",
                file=sys.stderr,
            )
            continue
        with_summary.append({**candidate, "summary": summary})
    return with_summary


def run(argv: list[str]) -> str:
    args = parse_args(argv)
    api_key = load_dart_api_key()
    corp_code_map = fetch_corp_code_map(api_key)

    target_ticker = to_yf_ticker(args.target)
    sector_industry = get_sector_industry(target_ticker)
    corp_code = get_corp_code(args.target, api_key, corp_code_map)
    target_accounts = fetch_account_items(corp_code, api_key, MOST_RECENT_FISCAL_YEAR)
    target_financials = extract_financials(target_accounts)
    target_info = get_ticker_info(target_ticker)
    target_peer = build_peer(
        target_ticker, target_info["name"], "kr", "KRW",
        target_info["market_cap"], target_financials,
        industry=sector_industry["industry"],
    )
    if target_peer.ebitda is None:
        raise ValueError(
            f"{args.target}: 목표기업의 EBITDA를 계산할 수 없습니다 (영업이익 데이터 없음)"
        )

    target_summary = get_business_summary(target_ticker)
    if not target_summary:
        raise ValueError(
            f"{args.target}: 목표기업의 사업설명을 가져올 수 없어 "
            "유사도 기반 동종기업 선별이 불가능합니다"
        )

    raw_candidates = screen_peers(
        sector_industry["sector"], count=BROAD_POOL_SIZE, exclude_ticker=target_ticker,
    )
    candidates_with_summary = _gather_candidate_summaries(raw_candidates)
    peer_candidates = rank_by_similarity(target_summary, candidates_with_summary, count=args.peer_count)
    if len(peer_candidates) < args.peer_count:
        print(
            f"경고: 요청한 동종기업 수({args.peer_count})보다 적은 "
            f"{len(peer_candidates)}개만 조회됨",
            file=sys.stderr,
        )
    peers = []
    for candidate in peer_candidates:
        ticker = candidate["ticker"]
        try:
            peer = build_peer_from_ticker(
                ticker, candidate["country"], api_key, corp_code_map,
                industry=sector_industry["industry"],
            )
        except (DartApiError, YfDataError, ValueError, TypeError) as exc:
            print(
                f"경고: {ticker} 동종기업 데이터 조회 실패, 건너뜀: {exc}",
                file=sys.stderr,
            )
            continue
        peers.append(peer)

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

- [ ] **Step 2: Replace `tests/test_main.py` with the updated content**

```python
from unittest.mock import patch, MagicMock

import pytest

from config import ConfigError
from dart_client import DartApiError
from yf_client import YfDataError
from valuation import Peer
from main import main, run, build_peer_from_ticker, _gather_candidate_summaries

SAMPLE_FINANCIALS = {
    "total_assets": {"current": 1000.0, "prior": 900.0},
    "total_liabilities": {"current": 400.0, "prior": 350.0},
    "cash_and_equivalents": {"current": 50.0, "prior": 40.0},
    "total_debt": {"current": 100.0, "prior": 85.0},
    "operating_income": {"current": 60.0, "prior": 55.0},
    "depreciation_amortization": {"current": 10.0, "prior": 9.0},
}

SAMPLE_TICKER_INFO = {"market_cap": 3000.0, "currency": "USD", "name": "Apple Inc."}


def _sample_peer(ticker="AAPL"):
    return Peer(
        ticker=ticker, name=ticker, country="us", currency="USD", market_cap=3000.0,
        total_debt=100.0, cash=50.0, total_assets=5000.0, total_liabilities=2000.0,
        ebitda=120.0, ev=3050.0, ev_ebitda=25.4, year_used="current",
        excluded=False, exclude_reason=None,
    )


def _passthrough_rank(target_summary, candidates, count):
    return candidates[:count]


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
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.rank_by_similarity", side_effect=_passthrough_rank)
@patch("main.get_business_summary", return_value="some business summary")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
    assert mock_corp_code.call_count == 3
    for call in mock_corp_code.call_args_list:
        assert call.args[2] == mock_map.return_value


@patch("main.export_to_excel")
@patch("main.build_peer_from_ticker")
@patch("main.screen_peers")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials")
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_raises_value_error_when_target_ebitda_unavailable(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_screen, mock_build_peer, mock_export,
):
    """Fix 4: if the target's own EBITDA can't be computed (no operating
    income line item), run() should raise a clean ValueError instead of
    letting value_target() blow up with a raw TypeError. This path exits
    before get_business_summary/screen_peers/rank_by_similarity are ever
    called, so none of those need mocking here."""
    financials_without_operating_income = dict(SAMPLE_FINANCIALS)
    financials_without_operating_income["operating_income"] = {"current": None, "prior": None}
    mock_extract.return_value = financials_without_operating_income

    with pytest.raises(ValueError, match="목표기업의 EBITDA를 계산할 수 없습니다"):
        run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_screen.assert_not_called()
    mock_export.assert_not_called()


@patch("main.export_to_excel")
@patch("main.screen_peers")
@patch("main.get_business_summary", return_value="")
@patch("main.fetch_account_items", return_value=[])
@patch("main.extract_financials", return_value=SAMPLE_FINANCIALS)
@patch("main.get_corp_code", return_value="00126380")
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_raises_value_error_when_target_business_summary_unavailable(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_export,
):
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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
@patch("main.get_sector_industry", return_value={"sector": "Technology", "industry": "Semiconductors"})
@patch("main.fetch_corp_code_map", return_value={"005930": "00126380"})
@patch("main.load_dart_api_key", return_value="dummy-key")
def test_run_calls_rank_by_similarity_with_target_summary_and_candidate_pool(
    mock_key, mock_map, mock_sector, mock_ticker_info, mock_corp_code, mock_extract,
    mock_fetch, mock_business_summary, mock_screen, mock_rank, mock_build_peer, mock_export,
):
    """Locks in the new wiring: screen_peers is called with the target's
    *sector* (not industry) and BROAD_POOL_SIZE, and rank_by_similarity
    receives the target's summary, the candidate pool augmented with a
    "summary" key, and the requested peer count."""
    mock_business_summary.side_effect = ["target summary", "candidate summary"]
    mock_screen.return_value = [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us"}]
    mock_rank.return_value = [
        {"ticker": "AAPL", "market_cap": 3000.0, "country": "us", "summary": "candidate summary"}
    ]
    mock_build_peer.return_value = _sample_peer()

    run(["--target", "005930", "--peer-count", "1", "--output", "out.xlsx"])

    mock_screen.assert_called_once_with("Technology", count=60, exclude_ticker="005930.KS")
    mock_rank.assert_called_once_with(
        "target summary",
        [{"ticker": "AAPL", "market_cap": 3000.0, "country": "us", "summary": "candidate summary"}],
        count=1,
    )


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
@patch("main.get_ticker_info", return_value={"market_cap": 500_000.0, "currency": "KRW", "name": "Samsung Electronics"})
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
```

- [ ] **Step 3: Run the full project test suite**

Run: `python -m pytest -v`
Expected: all 81 tests pass, zero failures (71 from before this plan + 2 from Task 1 + 1 from Task 2 + 4 from Task 3's new `test_peer_similarity.py` + 3 net-new tests added to `test_main.py` in this task).

- [ ] **Step 4: Commit**

```bash
git add main.py tests/test_main.py
git commit -m "Wire sector-broadened screening + similarity ranking into run()"
```
