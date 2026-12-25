"""만든 문서를 화면으로 보고 찾은 문제의 회귀 시험."""
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import compose as C

OFFICIAL = {
    "org": "가상시", "to": "수신자 참조", "sender": "가상시장", "recipients": ["도로과장", "교통과장"],
    "title": "2027년 상반기 민원 담당 공무원 인공지능 활용 교육 실시와 참석자 명단 제출 알림",
    "body": [{"type": "l1", "text": "참석자 명단을 2027. 1. 13.(수)까지 60 명 이내로 제출하여 주시기 바랍니다."}],
    "approval": {"drafter": {"title": "주무관"}, "reviewers": [], "approver": {"title": "과장"}},
}
PRESS = {"release": "2026. 12. 28.(월) 12:00", "title": "가상 제목", "subtitles": [], "body": [{"type": "p", "text": "가상 본문이다."}]}


def _parts(path):
    with zipfile.ZipFile(path) as z:
        return z.read("Contents/section0.xml").decode(), z.read("Contents/header.xml").decode()


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    return tmp_path


def _para(section, header, text):
    """text로 시작하는 문단의 문단 모양."""
    pid = re.search(r'<hp:p [^>]*paraPrIDRef="(\d+)"[^>]*><hp:run [^>]*><hp:t>' + re.escape(text), section)[1]
    return re.search(rf'<hh:paraPr id="{pid}".*?</hh:paraPr>', header, re.S)[0]


def test_head_lines_hang_under_content(out):
    section, header = _parts(server.build_document(OFFICIAL, "official")["hwpx"])
    # 15pt 세 글자(이름표 2자 + 빈칸 2타)
    for label in ("수신  ", "제목  "):
        assert re.search(r'<hc:intent value="-4500"', _para(section, header, label))


def test_dates_do_not_split_in_official_body_and_title(out):
    doc = {**OFFICIAL, "title": "2027. 1. 13. 교육 알림"}
    section, _ = _parts(server.build_document(doc, "official")["hwpx"])
    assert "2027.<hp:nbSpace/>1.<hp:nbSpace/>13.(수)까지 60<hp:nbSpace/>명" in section
    assert "제목  2027.<hp:nbSpace/>1.<hp:nbSpace/>13. 교육 알림" in section


def test_sender_keeps_distance_from_the_line_below(out):
    section, header = _parts(server.build_document(OFFICIAL, "official")["hwpx"])
    shape = _para(section, header, "가상시장")
    assert re.search(r'<hc:next value="1000"', shape)


@pytest.mark.parametrize("value, date", [
    ("2026. 10. 7.", True), ("2026. 10. 1.~11. 30.", True), ("2026. 10. ~ 2027. 3.", True), ("2026.10.1.~2026.11.30.", True),
    ("2026. 12. 3. 14:00", True), ("2026. 12. 3.(목) 14:00~17:00", True), ("12. 3.(목) 14:00", True), ("70:30", False), ("30:70~50:50", False), ("2026. 12. 3. 70:30", False),
    ("2026. 12. 3.(목) 09:00 ~ 12. 4.(금) 18:00", True),
    ("1,234,567,890,123", False), ("1,234.", False), ("12,345,678.90", False), ("2026. 10. 1. 개최", False), ("12.5~13.5", False),
])
def test_date_cells(value, date):
    assert bool(C.DATE_CELL.fullmatch(value)) is date


def test_period_cell_is_centered(out):
    doc = {"title": "가상 보고", "body": [{"type": "caption", "text": "개요"},
           {"type": "table", "rows": [["구분", "내용"], ["기간", "2026. 10. 1.~11. 30."]]}]}
    section, header = _parts(server.build_document(doc, "report")["hwpx"])
    assert 'horizontal="CENTER"' in _para(section, header, "2026. 10. 1.~11. 30.")


def test_press_warns_about_dropped_contact_and_distribute(out):
    r = server.build_document({**PRESS, "distribute": "2026. 12. 28.(월) 08:30", "contact": {"담당부서": "가상과"}}, "press_release", "행정안전부")
    joined = "\n".join(r["warnings"])
    assert "담당부서" in joined and "담당 표에 들어가지 않음" in joined
    assert "배포 일시 칸이 없어" in joined
    good = {"dept": "가상과", "people": [["담당자", "사무관", "김가상", "044-000-0000"]]}
    r = server.build_document({**PRESS, "distribute": "2026. 12. 28.(월) 08:30", "contact": good}, "press_release", "과학기술정보통신부")
    assert not any("담당 표" in x or "배포 일시" in x for x in r["warnings"])


def test_first_appendix_table_uses_appendix_heading_as_title():
    table = {"type": "table", "rows": [["구분", "내용"], ["가", "나"]]}
    doc = {"title": "가상 보고", "body": [{"type": "l1", "text": "가상 내용임"}],
           "appendix": [{"title": "붙임 1", "heading": "세부 내용", "body": [table, {"type": "l1", "text": "가상 설명임"}, table]}]}
    w = [x for x in server.check_structure(doc, "report")["warnings"] if "caption" in x]
    assert w == ["appendix[0].body[2]: 표 앞에 caption(표 제목)이 없음 — 표 제목 블록을 앞에 넣을 것"]


WIDE = [["연번", "사업명", "담당 부서", "사업 기간", "총사업비(백만원)", "국비", "도비", "시비", "추진 상황과 앞으로 할 일"],
        ["1", "중앙동 주차타워 건립", "도시재생과", "2025. 3.~2027. 12.", "12,345", "6,172", "1,851", "4,322", "실시설계 완료, 2027. 2. 착공 예정"]]


def _widths(section):
    return [int(w) for w in re.findall(r'<hp:cellSz width="(\d+)"', section[section.index("사업 현황"):])[:9]]


def test_many_columns_give_long_text_the_widest_cell(out):
    doc = {"title": "가상 보고", "body": [{"type": "caption", "text": "사업 현황"}, {"type": "table", "rows": WIDE}]}
    section, header = _parts(server.build_document(doc, "report")["hwpx"])
    widths = _widths(section)
    assert max(widths) == widths[8] and widths[0] == min(widths) and widths[8] > 1.5 * widths[5]
    assert 'horizontal="CENTER"' in _para(section, header, "추진 상황과 앞으로 할 일")   # 12자를 넘는 머리 이름도 머리 행


def test_value_rows_are_not_taken_as_a_header(out):
    rows = [["가상시", "12,345", "열두 자를 넘는 설명이 들어 있는 칸"], ["나상시", "6,172", "설명"]]
    doc = {"title": "가상 보고", "body": [{"type": "caption", "text": "값만 있는 표"}, {"type": "table", "rows": rows}]}

    def bold(text):
        section, header = _parts(server.build_document(doc, "report")["hwpx"])
        cid = re.search(r'<hp:run charPrIDRef="(\d+)"[^>]*><hp:t>' + re.escape(text), section)[1]
        return "<hh:bold" in re.search(rf'<hh:charPr id="{cid}".*?</hh:charPr>', header, re.S)[0]

    assert not bold("열두 자를 넘는 설명이")
    doc["body"][1]["rows"] = WIDE
    assert bold("추진 상황과 앞으로")


@pytest.mark.parametrize("ministry, align, numbered", [("행정안전부", "RIGHT", True), ("국민권익위원회", "CENTER", False), ("기상청", "RIGHT", False)])
def test_press_release_time_table_position_and_page_number(out, ministry, align, numbered):
    section, header = _parts(server.build_document(PRESS, "press_release", ministry)["hwpx"])
    table = section.rindex("<hp:tbl ", 0, section.index("보도시점"))
    pid = re.search(r'paraPrIDRef="(\d+)"', section[section.rindex("<hp:p ", 0, table):table])[1]
    assert f'horizontal="{align}"' in re.search(rf'<hh:paraPr id="{pid}".*?</hh:paraPr>', header, re.S)[0]
    assert ("<hp:pageNum " in section) is numbered


def test_plan_has_page_number_unless_turned_off(out):
    doc = {"title": "가상 계획(안)", "body": [{"type": "l1", "text": "가상 내용임"}]}
    assert "<hp:pageNum " in _parts(server.build_document(doc, "plan")["hwpx"])[0]
    assert "<hp:pageNum " not in _parts(server.build_document({**doc, "page_number": False}, "plan")["hwpx"])[0]
    assert "<hp:pageNum " not in _parts(server.build_document(doc, "report")["hwpx"])[0]
