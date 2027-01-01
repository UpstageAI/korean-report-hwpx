"""장 제목(Ⅰ. Ⅱ. …) 모양 선택지 structure.heading_style·heading_space_before 회귀 테스트."""
import copy
import re

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import report as R
from korean_report_hwpx.doctypes import VARIANTS

R_PLAN_KEYS = sorted(VARIANTS)

DOC = {
    "title": "민원 담당자 교육 실시계획(안)", "date": "2027. 1. 1.", "dept": "○○과",
    "body": [
        {"type": "h", "text": "Ⅰ. 추진 배경"},
        {"type": "l1", "text": "회신문 1건 작성에 평균 95분이 걸림"},
        {"type": "h", "text": "Ⅱ. 추진 개요"},
        {"type": "l1", "text": "민원 담당자 60명 대상"},
    ],
}


def _render(**opts):
    doc = dict(copy.deepcopy(DOC), **opts)
    c = R.ReportComposer("").render(doc)
    return c, c.section


def _stable(sec):
    return re.sub(r'(id|instid|zOrder)="\d+"', r'\1=""', sec)


def _heading_tables(sec):
    return [t for t in re.findall(r"<hp:tbl\b.*?</hp:tbl>", sec, re.S) if "추진 배경" in t or "추진 개요" in t]


def _para_pr(header, pid):
    return re.search(r'<hh:paraPr id="%s".*?</hh:paraPr>' % pid, header, re.S).group(0)


def test_default_is_plain_and_unchanged():
    _, default = _render()
    _, plain = _render(heading_style="plain")
    assert _stable(default) == _stable(plain)
    assert not _heading_tables(default)
    assert "<hp:t>Ⅰ. 추진 배경</hp:t>" in default


def test_band_splits_number_and_title():
    c, sec = _render(heading_style="band")
    tbls = _heading_tables(sec)
    assert len(tbls) == 2
    t = tbls[0]
    assert t.count("<hp:tc") == 3 and 'colCnt="3"' in t
    cells = re.findall(r"<hp:tc\b.*?</hp:tc>", t, re.S)
    assert "<hp:t>Ⅰ</hp:t>" in cells[0] and "<hp:t>추진 배경</hp:t>" in cells[2]
    assert "Ⅰ." not in t
    # 번호 칸 글자는 흰색
    cid = re.search(r'charPrIDRef="(\d+)"><hp:t>Ⅰ</hp:t>', cells[0]).group(1)
    assert 'textColor="#FFFFFF"' in re.search(r'<hh:charPr id="%s".*?</hh:charPr>' % cid, c.header, re.S).group(0)


def test_box_keeps_full_text_in_one_cell():
    _, sec = _render(heading_style="box")
    t = _heading_tables(sec)[0]
    assert t.count("<hp:tc") == 1 and "<hp:t>Ⅰ. 추진 배경</hp:t>" in t


def test_band_without_number_falls_back_to_box():
    doc = copy.deepcopy(DOC)
    doc["body"][0]["text"] = "추진 배경"
    c = R.ReportComposer("").render(dict(doc, heading_style="band"))
    t = _heading_tables(c.section)[0]
    assert t.count("<hp:tc") == 1


@pytest.mark.parametrize("style", ["plain", "box", "band"])
def test_space_before_and_keep_with_next(style):
    c, sec = _render(heading_style=style, heading_space_before=18)
    start = sec.index("추진 배경")
    para = [m for m in re.finditer(r'<hp:p\b[^>]*paraPrIDRef="(\d+)"[^>]*>', sec[:start])]
    # 표를 품은 문단은 표 시작 바로 앞 문단, 일반 문단은 마지막 문단
    target = para[-1]
    if style != "plain":
        tbl_at = sec.rindex("<hp:tbl", 0, start)
        target = [m for m in para if m.start() < tbl_at][-1]
    pp = _para_pr(c.header, target.group(1))
    assert 'keepWithNext="1"' in pp
    assert re.search(r'<hc:prev value="1800"', pp)


def test_default_space_is_10pt():
    c, sec = _render()
    start = sec.index("Ⅰ. 추진 배경")
    pid = re.findall(r'<hp:p\b[^>]*paraPrIDRef="(\d+)"', sec[:start])[-1]
    assert re.search(r'<hc:prev value="1000"', _para_pr(c.header, pid))


@pytest.mark.parametrize("bad", [{"heading_style": "띠"}, {"heading_space_before": 99},
                                 {"heading_space_before": True}, {"heading_space_before": "16"}])
def test_bad_values_rejected(bad):
    with pytest.raises(ValueError):
        R.heading_options(bad)
    with pytest.raises(ValueError, match="heading_"):   # 점검 단계에서 한국어 오류로 막힘(파일을 만들기 전)
        server.check_structure(dict(copy.deepcopy(DOC), **bad), doc_type="report")


def test_press_release_warns_ignored():
    r = server.check_structure(dict(copy.deepcopy(DOC), heading_style="band"), doc_type="press_release", ministry="행정안전부")
    assert any("heading_style" in w and "무시" in w for w in r["warnings"])


@pytest.mark.parametrize("text,label,title", [
    ("X. 향후 계획", "X", "향후 계획"), ("IX. 행정 사항", "IX", "행정 사항"), ("XI. 붙임", "XI", "붙임"),
    ("XIV. 기타", "XIV", "기타"), ("Ⅻ. 결론", "Ⅻ", "결론"), ("ⅩⅣ. 기타", "ⅩⅣ", "기타"), ("ⅩⅩ. 맺음", "ⅩⅩ", "맺음"), ("3. 추진 일정", "3", "추진 일정")])
def test_band_number_forms(text, label, title):
    m = R._HEADING_NUMBER.match(text)
    assert m and (m.group(1), m.group(2)) == (label, title)


@pytest.mark.parametrize("text", ["IT. 기반 구축", "추진 배경", "Ⅰ추진 배경"])
def test_band_number_not_misread(text):
    assert R._HEADING_NUMBER.match(text) is None


def _bf(header, bf):
    return re.search(r'<hh:borderFill id="%s".*?</hh:borderFill>' % bf, header, re.S).group(0)


def _sides(block):
    return dict((k, (t, w)) for k, t, w in re.findall(r'<hh:(left|right|top|bottom)Border type="(\w+)" width="([\d.]+ mm)"', block))


def test_band_fill_and_borders():
    c, sec = _render(heading_style="band")
    cells = re.findall(r"<hp:tc\b.*?</hp:tc>", _heading_tables(sec)[0], re.S)
    ids = [re.search(r'borderFillIDRef="(\d+)"', x).group(1) for x in cells]
    label, title = _bf(c.header, ids[0]), _bf(c.header, ids[2])
    fill = c.R["title_box"].get("fill") or "#000080"
    assert re.search(r'faceColor="%s"' % fill, label, re.I)
    assert all(v == ("SOLID", "0.12 mm") for v in _sides(title).values()) and len(_sides(title)) == 4
    face = re.search(r'faceColor="([^"]*)"', title)
    assert face is None or face.group(1).lower() == "none"   # 제목 칸은 채움 없음


def test_box_four_thin_sides():
    c, sec = _render(heading_style="box")
    cell = re.findall(r"<hp:tc\b.*?</hp:tc>", _heading_tables(sec)[0], re.S)[0]
    sides = _sides(_bf(c.header, re.search(r'borderFillIDRef="(\d+)"', cell).group(1)))
    assert sides == {s: ("SOLID", "0.12 mm") for s in ("left", "right", "top", "bottom")}


@pytest.mark.parametrize("style", ["standard", "simplified"])
@pytest.mark.parametrize("kind", ["standard", "internal"])
def test_default_space_10pt_everywhere(style, kind):
    """옵션을 생략하면 서식·위치(첫 제목, □ 다음, 표 다음, 붙임 안)에 관계없이 장 제목 위 10pt."""
    doc = copy.deepcopy(DOC)
    doc["body"][2:2] = [{"type": "caption", "text": "현황"}, {"type": "table", "rows": [["구분", "내용"], ["대상", "60명"]]}]
    doc["appendix"] = [{"title": "붙임 1", "heading": "세부", "body": [{"type": "h", "text": "Ⅲ. 세부 내용"}, {"type": "l1", "text": "세부"}]}]
    c = R.ReportComposer("", style=style, report_kind=kind).render(doc)
    sec = c.section
    for name in ("추진 배경", "추진 개요", "세부 내용"):
        start = sec.index(name)
        pid = re.findall(r'<hp:p\b[^>]*paraPrIDRef="(\d+)"', sec[:start])[-1]
        assert re.search(r'<hc:prev value="1000"', _para_pr(c.header, pid)), (style, kind, name)


@pytest.mark.parametrize("style", ["box", "band"])
def test_gap_after_heading_table_keeps_with_next(style):
    """표로 그린 장 제목 바로 뒤 4pt 빈 문단이 있고, 그 문단도 다음 문단과 같은 쪽."""
    c, sec = _render(heading_style=style)
    end = sec.index("</hp:tbl>", sec.index("추진 배경")) + len("</hp:tbl>")
    after = sec[end:sec.index("회신문 1건")]
    gap = re.search(r'<hp:p\b[^>]*paraPrIDRef="(\d+)"[^>]*>.*?</hp:p>', after[after.index("<hp:p"):], re.S)
    assert gap and "<hp:t>" not in gap.group(0).replace("<hp:t></hp:t>", "")
    pp = _para_pr(c.header, gap.group(1))
    assert 'keepWithNext="1"' in pp
    cid = re.search(r'charPrIDRef="(\d+)"', gap.group(0)).group(1)
    assert 'height="400"' in re.search(r'<hh:charPr id="%s".*?</hh:charPr>' % cid, c.header, re.S).group(0)


@pytest.mark.parametrize("style,value", [("standard", "0"), ("simplified", "1000")])
def test_heading_direct_call_keeps_old_default(style, value):
    """본문 조립 밖에서 prev 없이 부르면 옛 기본값(표준 0pt·간소화 10pt) 그대로."""
    c = R.ReportComposer("", style=style)
    c.heading_style, c.heading_space_before = "plain", None
    para = c.heading("Ⅰ. 추진 배경")
    pid = re.search(r'paraPrIDRef="(\d+)"', para).group(1)
    assert re.search(r'<hc:prev value="%s"' % value, _para_pr(c.header, pid))


@pytest.mark.parametrize("doc_type", ["report", *R_PLAN_KEYS])
@pytest.mark.parametrize("style", ["plain", "box", "band"])
def test_report_family_accepts_without_ignore_warning(doc_type, style):
    """보고서와 그 갈래(계획서·결과보고 등)는 선택지를 받고 '무시됨' 경고를 내지 않는다."""
    doc = dict(copy.deepcopy(DOC), heading_style=style, heading_space_before=16)
    r = server.check_structure(doc, doc_type=doc_type)
    assert not any("무시" in w for w in r["warnings"]), (doc_type, r["warnings"])


def test_band_multiline_title_stays_in_title_cell():
    m = R._HEADING_NUMBER.match("Ⅰ. 추진 배경\n및 경과")
    assert m and m.group(1) == "Ⅰ" and m.group(2) == "추진 배경\n및 경과"
    doc = copy.deepcopy(DOC)
    doc["body"][0]["text"] = "Ⅰ. 추진 배경\n및 경과"
    t = _heading_tables(R.ReportComposer("").render(dict(doc, heading_style="band")).section)[0]
    cells = re.findall(r"<hp:tc\b.*?</hp:tc>", t, re.S)
    assert len(cells) == 3 and "Ⅰ" in cells[0] and "및 경과" in cells[2] and "Ⅰ" not in cells[2]


@pytest.mark.parametrize("bad", [{"heading_style": "띠"}, {"heading_space_before": 99}])
def test_press_release_bad_value_is_ignored_not_error(bad):
    """보도자료는 이 값을 읽지 않으므로 잘못된 값이어도 막지 않고 '무시됨'만 알린다."""
    r = server.check_structure(dict(copy.deepcopy(DOC), **bad), doc_type="press_release", ministry="행정안전부")
    assert any("무시" in w for w in r["warnings"])


@pytest.mark.parametrize("text", ["XIV. 기타", "ⅩⅣ. 기타"])
def test_band_fourteen_both_notations(text):
    doc = copy.deepcopy(DOC)
    doc["body"][0]["text"] = text
    t = [x for x in re.findall(r"<hp:tbl\b.*?</hp:tbl>", R.ReportComposer("").render(dict(doc, heading_style="band")).section, re.S) if "기타" in x][0]
    assert t.count("<hp:tc") == 3 and "<hp:t>기타</hp:t>" in t
