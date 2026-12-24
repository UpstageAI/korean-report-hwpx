"""표가 중간까지만 작성된 본문 — "이하 빈칸"을 넣고 "끝"은 쓰지 않는다(시행규칙 제4조⑤2호)."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import format_check, server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL

HEAD = ["응시번호", "성명", "생년월일", "주소"]
FILLED = ["10", "김○○", "1980. 3. 8.", "○○시 ○○구 ○○로 12"]


def _doc(rows, **extra):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["attachments"] = []
    doc["body"] = [{"type": "l1", "text": "합격자를 다음과 같이 알립니다."}, {"type": "table", "rows": rows}]
    doc.update(extra)
    return doc


def _build(tmp_path, doc, civil=False):
    path = tmp_path / "out.hwpx"
    (official.compose_civil_reply if civil else official.compose)("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode("utf-8")
    return path, xml


def _body_xml(xml):
    return xml[:xml.rindex("<hp:tbl")]      # 결문 표 앞


def test_partial_table_gets_blank_below_and_no_end_mark(tmp_path):
    source = _doc([HEAD, FILLED, ["", "", "", ""], ["", "", "", ""]])
    before = copy.deepcopy(source)
    path, xml = _build(tmp_path, source)
    body = _body_xml(xml)
    assert body.count("이하 빈칸") == 1 and "끝." not in body
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?이하 빈칸.*?</hp:tc>", body, re.S).group(0)
    assert 'rowAddr="2"' in cell and 'colAddr="0"' in cell      # 마지막으로 작성된 칸의 다음 칸
    assert source == before                                      # 받은 구조는 고치지 않는다
    result = next(r for r in format_check.check_format(str(path))["규칙별 결과"] if r["번호"] == 8)
    assert result["판정"] == "맞음" and result["잰 값"] == {"다음 칸에 이하 빈칸": True}


def test_blank_cell_in_last_row_needs_explicit_request(tmp_path):
    rows = [["구분", "내용", "비고"], ["신청", "신청서 제출", ""]]
    body = _body_xml(_build(tmp_path, _doc(rows))[1])
    assert "이하 빈칸" not in body and body.count("끝.") == 1      # 비고처럼 원래 비는 칸일 수 있어 그대로 둔다
    doc = _doc(rows)
    doc["body"][-1]["blank_below"] = True
    _, xml = _build(tmp_path, doc)
    body = _body_xml(xml)
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?이하 빈칸.*?</hp:tc>", body, re.S).group(0)
    assert 'rowAddr="1"' in cell and 'colAddr="2"' in cell and "끝." not in body


def test_full_table_keeps_end_mark_under_table(tmp_path):
    _, xml = _build(tmp_path, _doc([HEAD, FILLED]))
    body = _body_xml(xml)
    assert "이하 빈칸" not in body and body.count("끝.") == 1


def test_attachments_keep_end_mark_after_attachment(tmp_path):
    _, xml = _build(tmp_path, _doc([HEAD, FILLED, ["", "", "", ""]], attachments=["명단 1부."]))
    body = _body_xml(xml)
    assert "이하 빈칸" not in body and body.count("끝.") == 1


def test_already_written_mark_is_not_doubled(tmp_path):
    _, xml = _build(tmp_path, _doc([HEAD, FILLED, ["이하 빈칸", "", "", ""]]))
    body = _body_xml(xml)
    assert body.count("이하 빈칸") == 1 and "끝." not in body


def test_opt_out_keeps_previous_output(tmp_path):
    doc = _doc([HEAD, FILLED, ["", "", "", ""]])
    doc["body"][-1]["blank_below"] = False
    _, xml = _build(tmp_path, doc)
    body = _body_xml(xml)
    assert "이하 빈칸" not in body and body.count("끝.") == 1


def test_short_rows_and_table_not_last(tmp_path):
    # 마지막으로 작성된 행의 뒤쪽 칸이 비고 그 아래 빈 행이 남은 표: 따로 지정하지 않아도 넣는다.
    doc = _doc([HEAD, FILLED, ["11", "박○○"], []])
    body = _body_xml(_build(tmp_path, doc)[1])
    assert body.count("이하 빈칸") == 1 and "끝." not in body
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?이하 빈칸.*?</hp:tc>", body, re.S).group(0)
    assert 'rowAddr="2"' in cell and 'colAddr="2"' in cell
    doc = _doc([HEAD, FILLED, ["", "", "", ""]])
    doc["body"].append({"type": "l1", "text": "기한 안에 등록하시기 바랍니다."})
    body = _body_xml(_build(tmp_path, doc)[1])
    assert "이하 빈칸" not in body and body.count("끝.") == 1


def test_civil_reply_follows_same_rule(tmp_path):
    _, xml = _build(tmp_path, _doc([HEAD, FILLED, ["", "", "", ""]]), civil=True)
    body = _body_xml(xml)
    assert body.count("이하 빈칸") == 1 and "끝." not in body


def test_markdown_matches_hwpx(tmp_path):
    doc = _doc([HEAD, FILLED, ["", "", "", ""]])
    out = server.build_document(doc, doc_type="official", out_path=str(tmp_path / "m.hwpx"), export_markdown=True)
    md = (tmp_path / "m.md").read_text(encoding="utf-8") if (tmp_path / "m.md").exists() else open(out["markdown_path"], encoding="utf-8").read()
    head = md.split("행정안전부장관")[0]
    assert head.count("이하 빈칸") == 1 and "끝." not in head
    assert "제4조⑤2호" in server.OFFICIAL_RULES


def _mark_positions(tmp_path, doc):
    body = _body_xml(_build(tmp_path, doc)[1])
    cells = re.findall(r"<hp:tc\b(?:(?!<hp:tc\b).)*?이하 빈칸.*?</hp:tc>", body, re.S)
    found = [(int(re.search(r'rowAddr="(\d+)"', c).group(1)), int(re.search(r'colAddr="(\d+)"', c).group(1))) for c in cells]
    return found, "끝." in body


@pytest.mark.parametrize("rows, expected", [
    # 비고 칸이 빈 행 아래에 통째로 빈 행: 마지막으로 작성된 칸의 다음 칸
    ([["구분", "내용", "비고"], ["신청", "신청서 제출", ""], ["", "", ""]], (1, 2)),
    # 원고에 적힌 위치가 규정 위치와 달라도 한 곳으로 정리
    ([["구분", "내용", "비고"], ["신청", "신청서 제출", ""], ["이하 빈칸", "", ""]], (1, 2)),
    ([HEAD, FILLED, ["", "", "", ""], ["이하 빈칸", "", "", ""]], (2, 0)),
    ([HEAD, FILLED, ["이하 빈칸", "", "", "이하 빈칸"]], (2, 0)),
    # None·숫자 0 칸: None은 빈 칸, 0은 작성된 칸
    ([["항목", "수량"], ["접수", 0], [None, None]], (2, 0)),
    ([["항목", "수량"], ["접수", None], [None, None]], (1, 1)),
])
def test_mark_position_edge_cases(tmp_path, rows, expected):
    found, has_end = _mark_positions(tmp_path, _doc(rows))
    assert found == [expected] and not has_end


def test_numeric_zero_in_last_cell_counts_as_written(tmp_path):
    found, has_end = _mark_positions(tmp_path, _doc([["항목", "수량"], ["접수", 0]]))
    assert found == [] and has_end


def test_table_nested_in_last_block_body(tmp_path):
    doc = _doc([HEAD, FILLED])
    doc["body"] = [{"type": "l1", "text": "합격자 명단", "body": [{"type": "table", "rows": [HEAD, FILLED, ["", "", "", ""]]}]}]
    found, has_end = _mark_positions(tmp_path, doc)
    assert found == [(2, 0)] and not has_end


def test_empty_rows_do_not_break(tmp_path):
    for rows in ([[]], [[], []], [["", ""], ["", ""]]):
        doc = _doc(rows)
        assert official.blank_below_body(doc) is None
