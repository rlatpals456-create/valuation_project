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


def _sample_valuation(**overrides):
    fields = dict(
        corp_name="Test Corp", ticker="005930", industry="Semiconductors",
        peer_count_used=1, average_ev_ebitda=25.4, median_ev_ebitda=25.4,
        q1_ev_ebitda=20.0, q3_ev_ebitda=30.0, dispersion=0.394,
        dispersion_is_high=False, target_ebitda=1000.0,
        implied_ev=25400.0, target_net_debt=300.0, implied_equity_value=25100.0,
        implied_equity_value_low=19700.0, implied_equity_value_high=29700.0,
    )
    fields.update(overrides)
    return TargetValuation(**fields)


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


def test_summary_sheet_reports_the_median_and_the_quartile_band(tmp_path):
    """A point estimate alone hides how far the peers disagree, which is the
    whole question when multiples span an order of magnitude."""
    output_path = tmp_path / "result.xlsx"
    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    rows = dict(
        r[:2] for r in load_workbook(output_path)["요약"].iter_rows(values_only=True)
    )
    assert rows["중앙값 EV/EBITDA"] == 25.4
    assert rows["평균 EV/EBITDA (참고)"] == 25.4
    assert rows["EV/EBITDA 사분위 범위 (Q1~Q3)"] == "20.00 ~ 30.00"
    assert rows["추정 지분(자본)가치 범위"] == "19,700 ~ 29,700"


def test_summary_sheet_warns_when_the_peer_multiples_are_too_dispersed(tmp_path):
    output_path = tmp_path / "result.xlsx"
    export_to_excel(
        _sample_valuation(dispersion=1.69, dispersion_is_high=True),
        [_sample_peer()], str(output_path),
    )

    rows = dict(
        r[:2] for r in load_workbook(output_path)["요약"].iter_rows(values_only=True)
    )
    assert "동종기업 배수 분산이 커" in rows["경고"]


def test_summary_sheet_has_no_warning_row_for_a_tight_peer_set(tmp_path):
    output_path = tmp_path / "result.xlsx"
    export_to_excel(_sample_valuation(), [_sample_peer()], str(output_path))

    rows = dict(
        r[:2] for r in load_workbook(output_path)["요약"].iter_rows(values_only=True)
    )
    assert "경고" not in rows
