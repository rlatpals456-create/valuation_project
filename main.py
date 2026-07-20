import argparse
import sys
from datetime import date

from config import load_dart_api_key, ConfigError
from dart_client import (
    get_corp_code, fetch_account_items, extract_financials, fetch_corp_code_map, DartApiError,
)
from yf_client import (
    to_yf_ticker, get_sector_industry, get_ticker_info, get_business_summary, screen_peers,
    get_financials, get_depreciation_amortization, YfDataError,
)
from peer_similarity import rank_by_similarity
from peer_profile import rank_by_financial_similarity
from parallel import map_concurrently
from valuation import build_peer, value_target, Peer
from excel_export import export_to_excel

MOST_RECENT_FISCAL_YEAR = str(date.today().year - 1)
BROAD_POOL_SIZE = 60
# Text similarity shortlists this many times the requested peer count, and the
# financial profile picks the final set out of it. Wide enough that the second
# stage has a real choice, narrow enough that we only pull statements for a
# few more companies than we end up using.
SHORTLIST_MULTIPLE = 3


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="동종기업 비교를 통한 기업가치 평가")
    parser.add_argument("--target", required=True, help="평가 대상 6자리 종목코드")
    parser.add_argument("--peer-count", type=int, default=15, help="동종기업 개수 (기본 15)")
    parser.add_argument("--output", default=None, help="결과 엑셀 파일 경로")
    parser.add_argument(
        "--profile",
        default=None,
        help=(
            "동종기업을 찾을 때 사업설명 대신 사용할 문장 "
            '(예: "semiconductor memory: DRAM, NAND, HBM"). '
            "복합기업은 공시된 사업설명이 주력 사업을 대표하지 못해 엉뚱한 "
            "동종기업이 잡히므로, 어느 사업 기준으로 비교할지 직접 지정한다."
        ),
    )
    return parser.parse_args(argv)


def is_korean_ticker(ticker: str) -> bool:
    return ticker.endswith(".KS") or ticker.endswith(".KQ")


def fetch_korean_financials(
    ticker: str, api_key: str, corp_code_map: dict[str, str]
) -> dict:
    """Fetches a Korean company's financials from DART, backfilling D&A from
    yfinance when DART's filing doesn't break it out."""
    stock_code = ticker.split(".")[0]
    corp_code = get_corp_code(stock_code, api_key, corp_code_map)
    accounts = fetch_account_items(corp_code, api_key, MOST_RECENT_FISCAL_YEAR)
    financials = extract_financials(accounts)
    _backfill_depreciation_amortization(financials, ticker)
    return financials


def _backfill_depreciation_amortization(financials: dict, ticker: str) -> None:
    """Fills in missing D&A from yfinance's cash flow statement, in place.

    Filers such as Samsung Electronics report D&A only inside the footnotes,
    aggregating it into a single 조정 line in the statements DART serves. Left
    unfilled, EBITDA silently degrades to operating income alone, which for a
    capital-intensive manufacturer understates it roughly twofold.
    """
    da = financials["depreciation_amortization"]
    if da["current"] is not None:
        return
    try:
        fallback = get_depreciation_amortization(ticker, MOST_RECENT_FISCAL_YEAR)
    except Exception as exc:  # optional enrichment: never fail the run over it
        print(f"경고: {ticker} yfinance 감가상각비 조회 실패: {exc}", file=sys.stderr)
        return
    filled = [year for year in ("current", "prior", "prior2")
              if da[year] is None and fallback[year] is not None]
    for year in filled:
        da[year] = fallback[year]
    if filled:
        print(
            f"참고: {ticker} {'/'.join(filled)}년도 감가상각비를 DART 대신 "
            "yfinance 현금흐름표에서 보완",
            file=sys.stderr,
        )


def _gather_candidate_summaries(candidates: list[dict]) -> list[dict]:
    """Fetches each candidate's business summary and attaches it as a
    "summary" key. Candidates with no summary available are dropped, with a
    stderr warning naming the ticker — one undescribed candidate must never
    sink the whole run.
    """
    def fetch(candidate: dict) -> dict | None:
        summary = get_business_summary(candidate["ticker"])
        if not summary:
            print(
                f"경고: {candidate['ticker']} 사업설명 없음, 유사도 비교에서 제외",
                file=sys.stderr,
            )
            return None
        return {**candidate, "summary": summary}

    return [c for c in map_concurrently(fetch, candidates) if c is not None]


def build_peer_from_ticker(
    ticker: str,
    country: str,
    api_key: str,
    corp_code_map: dict[str, str],
    industry: str = "",
) -> Peer:
    info = get_ticker_info(ticker)
    if is_korean_ticker(ticker):
        financials = fetch_korean_financials(ticker, api_key, corp_code_map)
        financial_currency = "KRW"  # DART reports in KRW by construction
    else:
        financials = get_financials(ticker)
        financial_currency = info["financial_currency"]
    return build_peer(
        ticker, info["name"], country, info["currency"], info["market_cap"], financials,
        industry=industry, financial_currency=financial_currency,
    )


def run(argv: list[str]) -> str:
    args = parse_args(argv)
    api_key = load_dart_api_key()
    corp_code_map = fetch_corp_code_map(api_key)

    target_ticker = to_yf_ticker(args.target)
    sector_industry = get_sector_industry(target_ticker)
    target_financials = fetch_korean_financials(target_ticker, api_key, corp_code_map)
    target_info = get_ticker_info(target_ticker)
    target_peer = build_peer(
        target_ticker, target_info["name"], "kr", "KRW",
        target_info["market_cap"], target_financials,
        industry=sector_industry["industry"], financial_currency="KRW",
    )
    if target_peer.ebitda is None:
        raise ValueError(
            f"{args.target}: 목표기업의 EBITDA를 계산할 수 없습니다 (영업이익 데이터 없음)"
        )

    if args.profile:
        target_summary = args.profile
        print(
            f"참고: 지정한 사업 프로파일로 동종기업을 선별합니다 "
            f"(재무 프로파일 재정렬은 건너뜁니다). 평가에는 여전히 전사 "
            f"EBITDA를 사용하므로, 다른 사업부문도 선별된 동종기업의 "
            f"배수로 평가됩니다",
            file=sys.stderr,
        )
    else:
        target_summary = get_business_summary(target_ticker)
        if not target_summary:
            raise ValueError(
                f"{args.target}: 목표기업의 사업설명을 가져올 수 없어 "
                "유사도 기반 동종기업 선별이 불가능합니다 "
                "(--profile 로 비교 기준을 직접 지정할 수 있습니다)"
            )

    raw_candidates = screen_peers(
        sector_industry["sector"], count=BROAD_POOL_SIZE, exclude_ticker=target_ticker,
        exclude_company=target_info["name"],
    )
    candidates_with_summary = _gather_candidate_summaries(raw_candidates)
    shortlist = rank_by_similarity(
        target_summary, candidates_with_summary,
        count=args.peer_count * SHORTLIST_MULTIPLE,
    )
    peer_candidates = shortlist
    if len(peer_candidates) < args.peer_count:
        print(
            f"경고: 요청한 동종기업 수({args.peer_count})보다 적은 "
            f"{len(peer_candidates)}개만 조회됨",
            file=sys.stderr,
        )
    def build(candidate: dict) -> Peer | None:
        ticker = candidate["ticker"]
        try:
            return build_peer_from_ticker(
                ticker, candidate["country"], api_key, corp_code_map,
                industry=sector_industry["industry"],
            )
        except (DartApiError, YfDataError, ValueError, TypeError) as exc:
            print(
                f"경고: {ticker} 동종기업 데이터 조회 실패, 건너뜀: {exc}",
                file=sys.stderr,
            )
            return None

    peers = [p for p in map_concurrently(build, peer_candidates) if p is not None]

    if args.profile:
        # The financial rerank assumes the target's own figures describe the
        # business being valued, which is exactly what a profile denies. Left
        # on, Samsung's blended conglomerate financials rank Sony and Hon Hai
        # above the memory makers the profile was supplied to reach.
        peers = peers[:args.peer_count]
    else:
        peers = rank_by_financial_similarity(target_peer, peers, count=args.peer_count)

    valuation = value_target(
        corp_name=args.target,
        ticker=args.target,
        industry=sector_industry["industry"],
        peers=peers,
        target_ebitda=target_peer.ebitda,
        target_total_debt=target_financials["total_debt"]["current"] or 0.0,
        target_cash=target_financials["cash_and_equivalents"]["current"] or 0.0,
    )
    if valuation.dispersion_warning:
        print(f"경고: {valuation.dispersion_warning}", file=sys.stderr)
    if valuation.peer_count_used < 2:
        print(
            f"경고: 유효한 동종기업이 {valuation.peer_count_used}개뿐이라 "
            "중앙값 배수의 신뢰도가 낮을 수 있음",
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
