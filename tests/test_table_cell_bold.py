"""표 칸의 굵게 표시(**글**)가 별표째 찍히던 회귀 테스트.

본문 항목은 굵게 표시를 처리하지만 보도자료·보고서·회의록이 쓰는 공통 table()은 칸 글을 그대로 내보냈다."""
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine import report as R
from korean_report_hwpx.server import build_document

BASE = {"title": "마을 축제 운영 계획(안)", "date": "2027. 1. 4.", "dept": "○○과"}


def _build(tmp_path, name, rows, doc_type, **options):
    doc = {**BASE, "body": [{"type": "h", "text": "Ⅰ. 소요 예산"}, {"type": "l1", "text": "총 5,000,000원"},
                            {"type": "table", "rows": rows}]}
    if doc_type == "press":
        options["ministry"] = "행정안전부"
    result = build_document(doc, doc_type, out_path=str(tmp_path / f"{name}.hwpx"), **options)
    with ZipFile(result["hwpx"]) as hwpx:
        header, section = (ET.fromstring(hwpx.read(f"Contents/{part}.xml")) for part in ("header", "section0"))
    bold = {c.get("id") for c in header.findall(".//{*}charPr") if c.find("{*}bold") is not None}
    table = next(t for t in section.findall(".//{*}tbl") if "".join(t.find(".//{*}tc").itertext()) == "구분")
    return result, header, bold, table


def _runs(table, bold):
    """칸마다 [(글, 굵은가), …]"""
    return [[("".join(r.itertext()), r.get("charPrIDRef") in bold) for r in cell.findall(".//{*}run")]
            for cell in table.findall(".//{*}tc")]


def _layout(header, table):
    """칸 크기와 문단 정렬"""
    align = {p.get("id"): p.find("{*}align").get("horizontal") for p in header.findall(".//{*}paraPr")}
    return [(cell.find("{*}cellSz").attrib, [align[p.get("paraPrIDRef")] for p in cell.findall(".//{*}p")])
            for cell in table.findall(".//{*}tc")]


@pytest.mark.parametrize("doc_type", ["plan", "report", "press"])
def test_cell_bold_marks_become_bold_runs(tmp_path, doc_type):
    rows = [["구분", "내용"], ["총액", "**5,000,000원**"], ["비고", "앞 **강조** 뒤\n다음 줄"]]
    _, _, bold, table = _build(tmp_path, "bold", rows, doc_type)
    cells = _runs(table, bold)
    assert cells[3] == [("5,000,000원", True)]
    assert cells[5] == [("앞 ", False), ("강조", True), (" 뒤", False), ("다음 줄", False)]


@pytest.mark.parametrize("doc_type", ["plan", "report", "press"])
def test_bold_marks_do_not_change_layout(tmp_path, doc_type):
    """별표는 칸 폭·높이·정렬(금액 열 포함)을 정할 때 세지 않는다."""
    marked = [["구분", "**금액**", "내용"], ["부스", "**1,200,000원**", "체험 부스 **20개** 운영과 안내 인력 배치, 안전 점검과 정리까지 포함"],
              ["공연", "300,000원", "주민 공연"]]
    plain = [[cell.replace("**", "") for cell in row] for row in marked]
    _, h1, _, t1 = _build(tmp_path, "marked", marked, doc_type)
    _, h2, _, t2 = _build(tmp_path, "plain", plain, doc_type)
    assert _layout(h1, t1) == _layout(h2, t2)


def test_merged_cell_bold(tmp_path):
    rows = [["구분", "내용", "금액"], [{"text": "**합계**", "merge": {"col": 2}}, None, "**500원**"]]
    _, _, bold, table = _build(tmp_path, "merged", rows, "report")
    assert _runs(table, bold)[3:] == [[("합계", True)], [("500원", True)]]


@pytest.mark.parametrize("text", ["* 짝 없는 별표", "**열린 표시", "2 ** 3 ** 4", "****", "***"])
def test_other_asterisks_stay(tmp_path, text):
    _, _, bold, table = _build(tmp_path, "asterisk", [["구분", "내용"], ["비고", text]], "report")
    assert _runs(table, bold)[3] == [(text, False)]


def test_markdown_keeps_bold_marks(tmp_path):
    result, *_ = _build(tmp_path, "md", [["구분", "내용"], ["총액", "**500원**"]], "report", export_markdown=True)
    assert "**500원**" in Path(result["md"]).read_text(encoding="utf-8")


def test_segments_without_marks_are_untouched():
    composer = R.ReportComposer("")
    normal = composer.char("맑은 고딕", 11.0, -2)
    assert composer._cell_segments("", normal, "맑은 고딕", 11.0, -2) == [(normal, "")]
    assert composer._cell_segments("가 나", normal, "맑은 고딕", 11.0, -2) == [(normal, "가 나")]
