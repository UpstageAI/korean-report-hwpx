"""받은 서식 채우기: 채울 칸 목록, 표에 행 더하기, 못 채운 칸 알림."""
import re
from zipfile import ZipFile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import edit as E

ROSTER = {"title": "가상 교육 참석 신청", "date": "2026. 1. 5.", "dept": "가상과", "body": [
    {"type": "l1", "text": "신청 부서: ○○과"},
    {"type": "table", "rows": [["교육 이름", ""], ["희망 날짜", "    년    월    일"], ["수당", "□ 받음  □ 받지 않음"]]},
    {"type": "l1", "text": "참석자 명단은 다음과 같음"},
    {"type": "table", "rows": [["번호", "성명", "소속", "비고"], ["1", "", "", ""], ["2", "", "", ""]]},
    {"type": "l1", "text": "위와 같이 신청함"}]}


@pytest.fixture
def form(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    return server.build_document(ROSTER, "report")["hwpx"]


def _tables(path):
    """표마다 (행 수 속성, 높이, [(행, 열, 글)])."""
    with ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode()
    out = []
    for table in re.findall(r"<hp:tbl .*?</hp:tbl>", xml, re.S):
        cells = [(int(re.search(r'rowAddr="(\d+)"', c)[1]), int(re.search(r'colAddr="(\d+)"', c)[1]), "".join(re.findall(r"<hp:t>([^<]*)", c)))
                 for c in re.findall(r"<hp:tc .*?</hp:tc>", table, re.S)]
        out.append((int(re.search(r'rowCnt="(\d+)"', table)[1]), int(re.search(r'<hp:sz [^>]*height="(\d+)"', table)[1]), cells))
    return out


def test_blanks_lists_named_cells_gaps_and_roster(form):
    r = server.read_hwpx(form, blanks=True)
    named = {s.get("name"): s.get("text") for s in r["slots"]}
    assert named["교육 이름"] is None and named["희망 날짜"].split() == ["년", "월", "일"] and "□" in named["수당"]
    assert any("○○과" in (s.get("text") or "") for s in r["slots"])
    assert [(x["columns"], len(x["rows"])) for x in r["lists"]] == [(["번호", "성명", "소속", "비고"], 2)]
    ids = {p["id"]: p for p in server.read_hwpx(form, include_empty=True, limit=400)["paragraphs"]}
    assert ids[r["lists"][0]["rows"][1][1]]["where"].startswith("표 3행 2열")


def test_blank_rows_take_names_from_the_column_above(tmp_path):
    rows = [["담당 부서", "접수 날짜"], ["", ""], ["", ""], ["연락처", ""]]
    doc = {"title": "접수 내역", "body": [{"type": "table", "rows": rows}]}
    path = server.build_document(doc, "report", out_path=str(tmp_path / "blank-rows.hwpx"))["hwpx"]

    slots = server.read_hwpx(path, blanks=True)["slots"]
    assert [slot["name"] for slot in slots] == ["담당 부서", "접수 날짜", "담당 부서", "접수 날짜", "연락처"]
    fields = server.read_form(path)["fields"]
    assert [(field["name"], field["value"]) for field in fields] == [("연락처", "")]


def test_fill_all_at_once_and_report_what_is_left(form):
    r = server.read_hwpx(form, blanks=True)
    roster = r["lists"][0]["rows"]
    slot = next(s for s in r["slots"] if s.get("name") == "교육 이름")
    done = server.edit_hwpx(form, [
        {"id": slot["id"], "text": "가상 교육"}, {"id": roster[0][1], "text": "홍가상"}, {"id": roster[0][2], "text": "도로과"},
        {"id": roster[1][1], "text": "김가상"},
        {"row_after": roster[1][0], "rows": [["3", "이가상", "교통과", ""], ["4", "", "", ""]]}], list_blanks=True)
    cells = _tables(done["path"])[-1]
    assert cells[0] == 5
    assert [text for r_, c, text in cells[2] if c == 1] == ["성명", "홍가상", "김가상", "이가상", ""]
    left = done["blanks_left"]
    assert "교육 이름" not in {s.get("name") for s in left["slots"]} and "희망 날짜" in {s.get("name") for s in left["slots"]}
    assert {"비고(1 홍가상)", "소속(2 김가상)", "비고(3 이가상)"} <= {s.get("name") for s in left["slots"]}   # 번호 행은 열 머리로 부른다
    assert len(left["lists"][0]["rows"]) == 1   # 4번 행만 통째로 비어 있음
    again = {p["id"]: p["text"] for p in server.read_hwpx(done["path"], include_empty=True, limit=400)["paragraphs"]}
    assert again[left["lists"][0]["rows"][0][0]] == "4"   # ID는 새 파일 기준


def test_row_in_the_middle_shifts_rows_below(form):
    before = _tables(form)[-1]
    first = server.read_hwpx(form, blanks=True)["lists"][0]["rows"][0]
    done = server.edit_hwpx(form, [{"row_after": first[0], "rows": [["가", "나", "다", "라"]]}, {"row_after": first[1], "rows": [["마", "", "", ""]]}])
    count, height, cells = _tables(done["path"])[-1]
    assert count == before[0] + 2 and height > before[1]
    assert sorted((r, c) for r, c, _ in cells) == [(r, c) for r in range(count) for c in range(4)]
    assert [t for r, c, t in cells if c == 0] == ["번호", "1", "가", "마", "2"]
    assert [c["action"] for c in done["changes"]] == ["행 넣음"] * 2 and done["changes"][0]["after"] == "가 | 나 | 다 | 라"
    assert _tables(form)[-1] == before   # 원본 파일은 그대로


def test_new_row_keeps_cell_and_letter_shapes(form):
    first = server.read_hwpx(form, blanks=True)["lists"][0]["rows"][0]
    done = server.edit_hwpx(form, [{"row_after": first[0], "rows": [["3", "나", "", ""]]}])
    with ZipFile(done["path"]) as z:
        rows = re.findall(r"<hp:tr>.*?</hp:tr>", re.findall(r"<hp:tbl .*?</hp:tbl>", z.read("Contents/section0.xml").decode(), re.S)[-1], re.S)
    shape = lambda row: re.findall(r'(?:borderFillIDRef|paraPrIDRef|<hp:cellSz [^>]*)="?[^"]*"', row)
    assert shape(rows[1]) == shape(rows[2])


@pytest.mark.parametrize("rows, message", [([["하나"]], "칸 4개"), ([], "칸 4개"), ("글", "칸 4개"), ([["1", "2", "3", 4]], "문자열"), ([["1", "2", "3", "넷\n"]], "줄바꿈")])
def test_wrong_rows(form, rows, message):
    first = server.read_hwpx(form, blanks=True)["lists"][0]["rows"][0]
    with pytest.raises(ValueError, match=message):
        server.edit_hwpx(form, [{"row_after": first[0], "rows": rows}])


def test_row_outside_table_or_merged_is_refused(tmp_path, monkeypatch, form):
    text = next(p for p in server.read_hwpx(form)["paragraphs"] if "명단은" in p["text"])
    with pytest.raises(ValueError, match="표 안의 문단이 아니라"):
        server.edit_hwpx(form, [{"row_after": text["id"], "rows": [["가"]]}])
    with ZipFile(form) as z:
        files = {n: z.read(n) for n in z.namelist()}
    # 명단 표의 1번 행 첫 칸이 아래 행까지 내려오게 합친다
    xml = files["Contents/section0.xml"].decode()
    at = xml.rindex("<hp:tbl ")
    rows = re.findall(r"<hp:tr>.*?</hp:tr>", xml[at:], re.S)
    merged = rows[1].replace('rowSpan="1"', 'rowSpan="2"', 1)
    shorter = "<hp:tr>" + rows[2][rows[2].index("</hp:tc>") + len("</hp:tc>"):]
    files["Contents/section0.xml"] = (xml[:at] + xml[at:].replace(rows[1], merged).replace(rows[2], shorter)).encode()
    path = tmp_path / "merged.hwpx"
    with ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    cells = [p["id"] for p in server.read_hwpx(str(path), include_empty=True, limit=400)["paragraphs"] if re.match(r"표 [23]행 [23]열", p.get("where", "")) and not p["text"]][-2:]
    assert len(cells) == 2
    for key in cells:
        with pytest.raises(ValueError, match="세로로 합친 칸"):
            server.edit_hwpx(str(path), [{"row_after": key, "rows": [["가", "나", "다"]]}])


def test_too_many_rows_and_tall_table_warning(form):
    first = server.read_hwpx(form, blanks=True)["lists"][0]["rows"][0]
    with pytest.raises(ValueError, match="100개까지"):
        server.edit_hwpx(form, [{"row_after": first[0], "rows": [["1", "", "", ""]] * (E.MAX_ROWS + 1)}])
    done = server.edit_hwpx(form, [{"row_after": first[0], "rows": [["1", "", "", ""]] * E.MAX_ROWS}])
    assert done["warnings"] == [E.TALL]
    assert "warnings" not in server.edit_hwpx(form, [{"row_after": first[0], "rows": [["1", "", "", ""]]}])


def _bottom_lines(path):
    """마지막 표의 행마다 첫 칸 아래 선 (종류, 굵기)."""
    with ZipFile(path) as z:
        xml, header = z.read("Contents/section0.xml").decode(), z.read("Contents/header.xml").decode()
    fills = dict(re.findall(r'<hh:borderFill id="(\d+)"(.*?)</hh:borderFill>', header, re.S))
    assert int(re.search(r'<hh:borderFills itemCnt="(\d+)"', header)[1]) == len(re.findall("<hh:borderFill ", header))
    rows = re.findall(r"<hp:tr>.*?</hp:tr>", re.findall(r"<hp:tbl .*?</hp:tbl>", xml, re.S)[-1], re.S)
    return [re.search(r'<hh:bottomBorder type="(\w+)" width="([^"]+)"', fills[re.search(r'borderFillIDRef="(\d+)"', row)[1]]).groups() for row in rows]


def test_only_the_last_row_keeps_the_thick_closing_line(tmp_path, form):
    # 마지막 행의 아래 선만 굵은 표를 만든다
    with ZipFile(form) as z:
        files = {n: z.read(n) for n in z.namelist()}
    header, xml = files["Contents/header.xml"].decode(), files["Contents/section0.xml"].decode()
    last = re.findall(r"<hp:tr>.*?</hp:tr>", xml, re.S)[-1]
    old = re.search(r'borderFillIDRef="(\d+)"', last)[1]
    fill = re.search(rf'<hh:borderFill id="{old}".*?</hh:borderFill>', header, re.S)[0]
    fill = re.sub(r'<hh:(top|bottom)Border [^>]*>', lambda m: f'<hh:{m[1]}Border type="SOLID" width="{"0.12 mm" if m[1] == "top" else "0.5 mm"}" color="#000000"/>', fill)
    count = len(re.findall("<hh:borderFill ", header))
    header = header.replace("</hh:borderFills>", fill.replace(f'id="{old}"', 'id="900"') + "</hh:borderFills>")
    header = re.sub(r'<hh:borderFills itemCnt="\d+"', f'<hh:borderFills itemCnt="{count + 1}"', header)
    files["Contents/header.xml"] = header.encode()
    files["Contents/section0.xml"] = xml.replace(last, last.replace(f'borderFillIDRef="{old}"', 'borderFillIDRef="900"')).encode()
    path = tmp_path / "thick.hwpx"
    with ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    row = server.read_hwpx(str(path), blanks=True)["lists"][0]["rows"][-1]
    done = server.edit_hwpx(str(path), [{"row_after": row[0], "rows": [["3", "", "", ""], ["4", "", "", ""]]}, {"row_after": row[1], "rows": [["5", "", "", ""]]}])
    assert _bottom_lines(done["path"])[2:] == [("SOLID", "0.12 mm")] * 3 + [("SOLID", "0.5 mm")]


def test_long_table_is_quick_and_first_blank_row_does_not_hide_the_list(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    rows = [["번호", "성명", "비고"], ["", "가", "나"], *([str(i), "", ""] for i in range(1, 191))]
    path = server.build_document({**ROSTER, "body": [{"type": "l1", "text": "명단"}, {"type": "table", "rows": rows}]}, "report")["hwpx"]
    r = server.read_hwpx(path, blanks=True)
    assert r["lists"][0]["columns"] == ["번호", "성명", "비고"] and len(r["lists"][0]["rows"]) == 60 and r["not_shown"] == 130
    filled = server.edit_hwpx(path, [{"id": row[1], "text": "홍가상"} for row in r["lists"][0]["rows"]], list_blanks=True)["blanks_left"]
    assert "비고(60 홍가상)" in {s["name"] for s in filled["slots"]}


def test_blank_table_in_header_is_not_a_place_to_fill(tmp_path, form):
    with ZipFile(form) as z:
        files = {n: z.read(n) for n in z.namelist()}
    xml = files["Contents/section0.xml"].decode()
    table = re.findall(r"<hp:tbl .*?</hp:tbl>", xml, re.S)[-1]
    header = f'<hp:ctrl><hp:header id="9" applyPageType="BOTH"><hp:subList><hp:p paraPrIDRef="0"><hp:run charPrIDRef="0">{table}<hp:t/></hp:run></hp:p></hp:subList></hp:header></hp:ctrl>'
    # 칸에 문단이 하나도 없는 이상한 표도 오류 없이 지나간다
    odd = re.sub(r"<hp:p .*?</hp:p>", "", table, flags=re.S)
    at = xml.rindex("</hp:run>")
    files["Contents/section0.xml"] = (xml[:at] + header + odd + xml[at:]).encode()
    path = tmp_path / "header.hwpx"
    with ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    assert len(server.read_hwpx(str(path), blanks=True)["lists"]) == 1
