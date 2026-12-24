"""전결·대결 표시와 서명 날짜 — 시행규칙 제7조①~④."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL


def _doc(approver=None, **approval):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["approval"]["approver"].update(approver or {})
    doc["approval"].update(approval)
    return doc


def _closing_cells(tmp_path, doc, name="out.hwpx", civil=False):
    path = tmp_path / name
    (official.compose_civil_reply if civil else official.compose)("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode("utf-8")
    table = xml[xml.rindex("<hp:tbl"):]
    cells = []
    for cell in re.findall(r"<hp:tc\b.*?</hp:tc>", table, re.S):
        row = int(re.search(r'rowAddr="(\d+)"', cell).group(1))
        cells.append((row, [re.sub(r"<[^>]+>", "", p) for p in re.findall(r"<hp:p\b.*?</hp:p>", cell, re.S)]))
    return xml, cells


def _approval_row(cells):
    row = next(r for r, lines in cells if any("주무관" in line for line in lines))
    return [lines for r, lines in cells if r == row]


def test_default_closing_unchanged(tmp_path):
    xml, cells = _closing_cells(tmp_path, _doc())
    assert "전결" not in xml and "대결" not in xml
    assert all(len(lines) == 1 for lines in _approval_row(cells))


def test_jeongyeol_mark_and_date_above_signature(tmp_path):
    _, cells = _closing_cells(tmp_path, _doc({"title": "디지털정부국장", "name": "김○○", "decision": "전결", "date": "2026-10-14"}))
    row = _approval_row(cells)
    assert row[-1] == ["전결  2026. 10. 14.", "디지털정부국장  김○○"]
    # 다른 서명란은 위 줄을 비워 직위·서명이 같은 줄에 놓인다.
    assert all(lines[0] == "" and len(lines) == 2 for lines in row[:-1])


def test_date_only_for_ordinary_approval(tmp_path):
    _, cells = _closing_cells(tmp_path, _doc({"date": "2026.10.14"}))
    assert _approval_row(cells)[-1][0] == "2026. 10. 14."


def test_daegyeol_of_delegated_matter(tmp_path):
    doc = _doc({"title": "디지털정부과장", "name": "박○○", "decision": "대결", "date": "2026. 10. 14."},
               absent_approver={"title": "디지털정부국장"})
    _, cells = _closing_cells(tmp_path, doc)
    row = _approval_row(cells)
    assert row[-2] == ["전결", "디지털정부국장"]
    assert row[-1] == ["대결  2026. 10. 14.", "디지털정부과장  박○○"]
    widths_ok = len(row) == 1 + len(doc["approval"]["reviewers"]) + 2
    assert widths_ok


def test_civil_reply_supports_decision(tmp_path):
    _, cells = _closing_cells(tmp_path, _doc({"title": "민원과장", "decision": "전결", "date": "2026-10-14"}), civil=True)
    assert _approval_row(cells)[-1][0] == "전결  2026. 10. 14."


def test_closing_table_grid_is_consistent(tmp_path):
    xml, _ = _closing_cells(tmp_path, _doc({"decision": "대결"}, absent_approver={"title": "국장"}))
    table = xml[xml.rindex("<hp:tbl"):]
    cols = int(re.search(r'colCnt="(\d+)"', table).group(1))
    total = int(re.search(r'<hp:sz width="(\d+)"', table).group(1))
    for tr in re.findall(r"<hp:tr>.*?</hp:tr>", table, re.S):
        spans = [int(v) for v in re.findall(r'colSpan="(\d+)"', tr)]
        widths = [int(v) for v in re.findall(r'<hp:cellSz width="(\d+)"', tr)]
        assert sum(spans) == cols and sum(widths) == total


@pytest.mark.parametrize("approver, extra, message", [
    ({"decision": "후결"}, {}, "제7조"),
    ({"date": 20261014}, {}, "서명 날짜"),
    ({"decision": "전결"}, {"absent_approver": {"title": "국장"}}, "대결"),
    ({"decision": "대결"}, {"absent_approver": {"title": " "}}, "전결권자"),
    ({"decision": "대결"}, {"absent_approver": "국장"}, "전결권자"),
])
def test_validation(approver, extra, message):
    with pytest.raises(ValueError, match=message):
        server._validate_official(_doc(approver, **extra))


def test_valid_inputs_pass_and_dates_normalized():
    doc = _doc({"decision": "대결", "date": "2026-10-14"}, absent_approver={"title": "국장"})
    server._validate_official(doc)
    assert server._normalize_official_dates(doc)["approval"]["approver"]["date"] == "2026. 10. 14."
    assert "제7조" in server.OFFICIAL_RULES and "absent_approver" in server.OFFICIAL_RULES


def test_internal_report_approval_not_affected():
    server._validate_approval({"drafter": {"title": "주무관"}, "approver": {"title": "국장", "decision": "아무값"}},
                              required=True, internal_report=True)


def test_crowded_row_narrows_glyphs_instead_of_wrapping(tmp_path):
    doc = _doc({"title": "디지털정부과장", "name": "박○○", "decision": "대결", "date": "2026. 10. 14."},
               absent_approver={"title": "디지털정부국장"})
    doc["approval"]["reviewers"].append({"title": "디지털정부혁신실장", "name": "이○○"})
    xml, cells = _closing_cells(tmp_path, doc)
    with zipfile.ZipFile(tmp_path / "out.hwpx") as z:
        header = z.read("Contents/header.xml").decode("utf-8")
    table = xml[xml.rindex("<hp:tbl"):]
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?주무관.*?</hp:tc>", table, re.S).group(0)
    char = re.findall(r'charPrIDRef="(\d+)"', cell)[-1]
    ratio = int(re.search(rf'<hh:charPr id="{char}".*?<hh:ratio hangul="(\d+)"', header, re.S).group(1))
    assert 70 <= ratio < 100
    # 협조자 줄은 그대로 100%
    coord = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?협조자.*?</hp:tc>", table, re.S).group(0)
    char = re.findall(r'charPrIDRef="(\d+)"', coord)[-1]
    assert int(re.search(rf'<hh:charPr id="{char}".*?<hh:ratio hangul="(\d+)"', header, re.S).group(1)) == 100


def _markdown(tmp_path, doc, doc_type="official"):
    out = server.build_document(doc, doc_type=doc_type, out_path=str(tmp_path / "m.hwpx"), export_markdown=True)
    with open(out["md"], encoding="utf-8") as f:
        return f.read().splitlines()


def test_markdown_shows_decision_marks(tmp_path):
    doc = _doc({"title": "디지털정부과장", "name": "박○○", "decision": "대결", "date": "2026-10-14"},
               absent_approver={"title": "디지털정부국장"})
    lines = _markdown(tmp_path, doc)
    row = next(line for line in lines if "주무관" in line)
    assert row.endswith("디지털정부국장[전결]  디지털정부과장[대결  2026. 10. 14.]")
    assert any(line.endswith("박○○") for line in lines)


def test_markdown_unchanged_without_decision(tmp_path):
    lines = _markdown(tmp_path, _doc())
    row = next(line for line in lines if "주무관" in line)
    assert row.endswith("차관") and "[" not in row
