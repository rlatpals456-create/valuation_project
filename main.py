import argparse
import sys
from datetime import date

from config import load_dart_api_key, ConfigError
from dart_client import (
    get_corp_code, fetch_account_items, extract_financials, fetch_corp_code_map, DartApiError,
)
from yf_client import (
    to_yf_ticker, get_sector_industry, get_ticker_info, screen_peers,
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

    peer_candidates = screen_peers(
        sector_industry["industry"], count=args.peer_count, exclude_ticker=target_ticker,
    )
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
