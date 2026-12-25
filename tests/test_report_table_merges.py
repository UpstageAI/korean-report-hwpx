from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document, check_structure


def report_with_table(rows):
    return {"title": "사업 추진 현황", "date": "2026. 12. 3.", "dept": "사업지원과",
            "body": [{"type": "caption", "text": "사업별 추진 현황"}, {"type": "table", "rows": rows}]}


def read_tables(path):
    with ZipFile(path) as hwpx:
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
        header = ET.fromstring(hwpx.read("Contents/header.xml"))
    tables = [table for table in section.findall(".//{*}tbl") if table.get("colCnt") == "3" and int(table.get("rowCnt")) > 1]
    return tables, header


def cells_by_address(table):
    cells = {}
    for cell in table.findall("{*}tr/{*}tc"):
        address = cell.find("{*}cellAddr")
        key = int(address.get("rowAddr")), int(address.get("colAddr"))
        assert key not in cells
        cells[key] = cell
    return cells


def cell_text(cell):
    return "\n".join(node.text or "" for node in cell.findall(".//{*}t"))


def cell_span(cell):
    span = cell.find("{*}cellSpan")
    return int(span.get("colSpan")), int(span.get("rowSpan"))


def cell_size(cell, key):
    return int(cell.find("{*}cellSz").get(key))


@pytest.mark.parametrize("report_kind", ["standard", "internal"])
def test_report_table_preserves_horizontal_and_vertical_merges(tmp_path, report_kind):
    rows = [
        [{"text": "사업", "merge": {"row": 2}}, {"text": "일정", "merge": {"col": 2}}, ""],
        ["", "착수", "완료"],
        ["점검", "12월", "1월"],
    ]
    result = build_document(report_with_table(rows), report_kind=report_kind, export_markdown=True,
                            out_path=str(tmp_path / "report.hwpx"))
    [table], _ = read_tables(result["hwpx"])
    cells = cells_by_address(table)
    assert set(cells) == {(0, 0), (0, 1), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)}
    assert cell_span(cells[0, 0]) == (1, 2)
    assert cell_span(cells[0, 1]) == (2, 1)
    assert cell_text(cells[0, 0]) == "사업"
    assert cell_text(cells[0, 1]) == "일정"
    assert all("merge" not in cell_text(cell) for cell in cells.values())
    assert cell_size(cells[0, 1], "width") == sum(cell_size(cells[1, c], "width") for c in (1, 2))
    assert cell_size(cells[0, 0], "height") == sum(cell_size(cells[r, 1], "height") for r in (0, 1))
    assert table.get("repeatHeader") == "0"
    assert "| 사업 | 일정 | 일정 |" in Path(result["md"]).read_text("utf-8")


def test_report_table_rectangular_merge_keeps_outer_borders(tmp_path):
    text = "\n".join(["사업 진행 상황"] * 6)
    rows = [["구분", {"text": text, "merge": {"row": 2, "col": 2}}, ""], ["상세", "", ""]]
    result = build_document(report_with_table(rows), out_path=str(tmp_path / "report.hwpx"))
    [table], header = read_tables(result["hwpx"])
    cells = cells_by_address(table)
    assert set(cells) == {(0, 0), (0, 1), (1, 0)}
    merged = cells[0, 1]
    assert cell_span(merged) == (2, 2)
    assert cell_text(merged) == text
    assert cell_size(merged, "height") == sum(cell_size(cells[r, 0], "height") for r in (0, 1))
    assert cell_size(merged, "height") > 2 * 2000
    assert cell_size(merged, "width") + cell_size(cells[0, 0], "width") == int(table.find("{*}sz").get("width"))
    border_id = merged.get("borderFillIDRef")
    border = header.find(f".//{{*}}borderFill[@id='{border_id}']")
    assert border.find("{*}topBorder").get("width") == "0.5 mm"
    assert border.find("{*}bottomBorder").get("width") == "0.5 mm"
    assert border.find("{*}leftBorder").get("type") == "SOLID"
    assert border.find("{*}rightBorder").get("type") == "NONE"


def test_report_simplified_expands_merges_in_body_and_appendix(tmp_path):
    rows = [["구분", "계획", "상태"],
            [{"text": "공통 업무", "merge": {"row": 2, "col": 2}}, "", "착수"], ["", "", "완료"]]
    doc = report_with_table(rows)
    doc["appendix"] = [{"title": "붙임 1", "heading": "세부 자료", "body": deepcopy(doc["body"])}]
    original = deepcopy(doc)
    result = build_document(doc, style="simplified", export_markdown=True, out_path=str(tmp_path / "report.hwpx"))
    tables, _ = read_tables(result["hwpx"])
    assert len(tables) == 2
    for table in tables:
        cells = cells_by_address(table)
        assert len(cells) == 9
        assert all(cell_span(cell) == (1, 1) for cell in cells.values())
        assert {(r, c) for (r, c), cell in cells.items() if cell_text(cell) == "공통 업무"} == {
            (1, 0), (1, 1), (2, 0), (2, 1)
        }
        assert all("merge" not in cell_text(cell) for cell in cells.values())
    markdown = Path(result["md"]).read_text("utf-8")
    assert markdown.count("| 공통 업무 | 공통 업무 | 착수 |") == 2
    assert markdown.count("| 공통 업무 | 공통 업무 | 완료 |") == 2
    assert sum("표 셀 병합 사용" in warning for warning in result["warnings"]) == 2   # 표마다 한 번
    assert doc == original


@pytest.mark.parametrize(("rows", "coordinate", "reason"), [
    ([[{"merge": {"col": 2}}, {"merge": {"row": 2}}], ["", ""]], (0, 1), "겹침"),
    ([["", {"merge": {"row": 2}}], [{"merge": {"col": 2}}, ""]], (1, 0), "겹침"),
    ([[{"merge": {"col": 3}}, ""], ["", ""]], (0, 0), "벗어남"),
    ([[{"merge": {"row": 3}}, ""], ["", ""]], (0, 0), "벗어남"),
    ([[{"merge": {"row": 0}}, ""]], (0, 0), "정수"),
    ([[{"merge": {"col": -1}}, ""]], (0, 0), "정수"),
    ([[{"merge": {"col": 1.5}}, ""]], (0, 0), "정수"),
    ([[{"merge": {"col": True}}, ""]], (0, 0), "정수"),
    ([[{"merge": {"col": 2}}, {"text": "덮인 값"}]], (0, 1), "값이 있음"),
    ([[{"merge": {"row": 2}}, ""], [0, ""]], (1, 0), "값이 있음"),
])
def test_report_rejects_invalid_merge_coordinates(rows, coordinate, reason):
    doc = report_with_table(rows)
    ri, ci = coordinate
    with pytest.raises(ValueError, match=rf"body\[1\]\.rows\[{ri}\]\[{ci}\].*{reason}"):
        check_structure(doc)
    doc["appendix"] = [{"title": "붙임 1", "heading": "세부 자료", "body": doc["body"]}]
    doc["body"] = [{"type": "l1", "text": "붙임에 세부 사항 제시"}]
    with pytest.raises(ValueError, match=rf"appendix\[0\]\.body\[1\]\.rows\[{ri}\]\[{ci}\].*{reason}"):
        check_structure(doc, style="simplified")


def test_report_page_estimate_counts_fully_covered_rows():
    plain = report_with_table([["자료", ""], ["", ""]])
    merged = report_with_table([[{"text": "자료", "merge": {"row": 2, "col": 2}}, ""], ["", ""]])
    plain_size = check_structure(plain)["분량"]
    merged_size = check_structure(merged)["분량"]
    assert merged_size["본문_줄수"] == plain_size["본문_줄수"]
    assert merged_size["마지막쪽_채움"] == plain_size["마지막쪽_채움"]
