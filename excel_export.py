from openpyxl import Workbook

from valuation import Peer, TargetValuation

SUMMARY_HEADERS = ["항목", "값"]
DETAIL_HEADERS = [
    "기업명", "티커", "국가", "통화", "업종", "시가총액", "총차입금", "현금성자산",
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
        ("중앙값 EV/EBITDA", valuation.median_ev_ebitda),
        ("평균 EV/EBITDA (참고)", valuation.average_ev_ebitda),
        (
            "EV/EBITDA 사분위 범위 (Q1~Q3)",
            f"{valuation.q1_ev_ebitda:.2f} ~ {valuation.q3_ev_ebitda:.2f}",
        ),
        ("목표기업 EBITDA", valuation.target_ebitda),
        ("추정 EV", valuation.implied_ev),
        ("목표기업 순차입금", valuation.target_net_debt),
        ("추정 지분(자본)가치", valuation.implied_equity_value),
        (
            "추정 지분(자본)가치 범위",
            f"{valuation.implied_equity_value_low:,.0f} ~ "
            f"{valuation.implied_equity_value_high:,.0f}",
        ),
    ]
    if valuation.dispersion_is_high:
        rows.append((
            "경고",
            f"동종기업 배수 분산이 커 단일 배수로 가치를 특정하기 어렵습니다 "
            f"(사분위 범위 / 중앙값 = {valuation.dispersion:.2f}). "
            "위 추정치보다 가치 범위를 근거로 판단하십시오.",
        ))
    for row in rows:
        sheet.append(row)


def _write_detail_sheet(sheet, peers: list[Peer]) -> None:
    sheet.append(DETAIL_HEADERS)
    for peer in peers:
        sheet.append([
            peer.name, peer.ticker, peer.country, peer.currency, peer.industry,
            peer.market_cap, peer.total_debt, peer.cash, peer.ev, peer.ebitda,
            peer.ev_ebitda, peer.year_used, peer.total_assets,
            peer.total_liabilities, peer.excluded, peer.exclude_reason,
        ])
