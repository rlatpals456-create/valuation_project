from openpyxl import load_workbook

from valuation import Peer, TargetValuation
from excel_export import export_to_excel


def _sample_peer():
    return Peer(
        ticker="AAPL", name="Apple", country="us", currency="USD",
        market_cap=3000.0, total_debt=100.0, cash=50.0, total_assets=5000.0,
        total_liabilities=2000.0, ebitda=120.0, ev=3050.0, ev_ebitda=25.4,
        year_used="current", excluded=False, exclude_reason=None,
        industry="Consumer Electronics",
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
    assert rows[1][10] == 25.4  # EV/EBITDA column (shifted right by the new 업종 column)


def test_export_to_excel_detail_sheet_includes_industry_column(tmp_path):
    output_path = tmp_path / "result.xlsx"
    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    workbook = load_workbook(output_path)
    detail = workbook["동종기업 상세"]
    rows = list(detail.iter_rows(values_only=True))
    assert rows[0][4] == "업종"
    assert rows[0][3] == "통화"
    assert rows[1][4] == "Consumer Electronics"
