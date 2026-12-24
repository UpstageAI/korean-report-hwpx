from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine import blank, xml
from korean_report_hwpx.engine.report import ReportComposer
from korean_report_hwpx.format_check import HH, HP, OPF, check_format
from korean_report_hwpx.server import check_official_format


RESEARCH = dict(agency="화학물질안전원", doc_type="연구과제 보고서", edition="140076265")
DECISION = dict(agency="국민권익위원회", doc_type="표준 의결서", edition="11-1140100-000055-01")


def paragraph(text, pid=0, cid=0, *, controls="", page_break=0):
    run = xml.run_xml(cid, f"<hp:t>{xml.escape(text)}</hp:t>")
    return xml.para_xml(pid, controls + run, page_break)


def numbering(fmt, start=None, pos="BOTTOM_CENTER"):
    controls = f'<hp:ctrl><hp:pageNum pos="{pos}" formatType="{fmt}" sideChar=""/></hp:ctrl>'
    if start is not None:
        controls += f'<hp:ctrl><hp:newNum num="{start}" numType="PAGE"/></hp:ctrl>'
    return xml.run_xml(0, controls)


def research_report(path, *, body_line=180, intro_start=59, summary_fmt="ROMAN_SMALL",
                    intro_pos="BOTTOM_CENTER", last_controls="", table_rows=None):
    composer = ReportComposer("")
    body_size = composer.char("휴먼명조", 10.5)
    regular = composer.para_pr(line=180)
    sample = composer.para_pr(line=body_line)
    controls = blank.section_controls(blank.page_settings())
    section = blank.section_xml([
        paragraph("연구과제 보고서", controls=controls),
        paragraph("요 약 문", controls=numbering(summary_fmt, 4), page_break=1),
        paragraph("연구의 목적을 간추렸다."),
        paragraph("Ⅰ. 서 론", controls=numbering("DIGIT", intro_start, intro_pos), page_break=1),
        paragraph("두 시료를 비교했다.", regular, body_size),
        paragraph("나머지 조건은 동일하게 두었다.", sample, body_size, controls=last_controls),
        composer.table(table_rows) if table_rows else "",
        paragraph("참고문헌", page_break=1),
    ])
    blank.save(path, composer.header, section, title="연구과제 보고서")
    return path


def standard_decision(path, *, body_line=160, title_size=16, body_size=12):
    composer = ReportComposer("")
    heading = composer.char("휴먼명조", title_size, bold=True)
    body = composer.char("휴먼명조", body_size)
    section = blank.section_xml([
        paragraph("주문", controls=blank.section_controls(blank.page_settings())),
        paragraph("이 부분은 의결서 본문이다."),
        paragraph("자료 열람 관련법령", composer.para_pr(align="CENTER", line=220), heading, page_break=1),
        paragraph("〈예시 규정〉", composer.para_pr(line=160), body),
        paragraph("제1조(목적) 이 규정은 예시용이다.", composer.para_pr(line=body_line), body),
        paragraph("붙임 1. 참고 자료"),
        paragraph("여기부터는 붙임 본문이다."),
    ])
    blank.save(path, composer.header, section, title="표준 의결서")
    return path


def changed_package(path, edit):
    """Change specific XML parts while keeping the original generated package."""
    result = BytesIO()
    with ZipFile(path) as original, ZipFile(result, "w") as modified:
        parts = {name: original.read(name) for name in original.namelist()}
        edit(parts)
        for name, data in parts.items():
            modified.writestr(name, data)
    result.seek(0)
    return result


def split_section(parts, at, *, start_page=0):
    first = ET.fromstring(parts["Contents/section0.xml"])
    controls = blank.section_controls(blank.page_settings())
    second = ET.fromstring(blank.section_xml([paragraph("", controls=controls)]))
    second.find(f"{HP}p/{HP}run/{HP}secPr/{HP}startNum").set("page", str(start_page))
    for p in list(first)[at:]:
        first.remove(p)
        second.append(p)
    second[1].set("pageBreak", "0")
    parts["Contents/section0.xml"] = ET.tostring(first)
    parts["Contents/section1.xml"] = ET.tostring(second)
    header = ET.fromstring(parts["Contents/header.xml"])
    header.set("secCnt", "2")
    parts["Contents/header.xml"] = ET.tostring(header)
    package = ET.fromstring(parts["Contents/content.hpf"])
    ET.SubElement(package.find(OPF + "manifest"), OPF + "item", {
        "id": "section1", "href": "Contents/section1.xml", "media-type": "application/xml",
    })
    ET.SubElement(package.find(OPF + "spine"), OPF + "itemref", {"idref": "section1"})
    parts["Contents/content.hpf"] = ET.tostring(package)


def results(path, profile):
    return {r["규칙"]: r for r in check_format(path, **profile)["규칙별 결과"]}


def test_unexpected_parser_error_is_preserved(tmp_path, monkeypatch):
    path = research_report(tmp_path / "research.hwpx")

    def parser_failure(data):
        raise RuntimeError("parser failure")

    monkeypatch.setattr(ET, "fromstring", parser_failure)
    with pytest.raises(RuntimeError, match="parser failure"):
        check_format(path, **RESEARCH)


@pytest.mark.parametrize("page_break", ["1", "true"])
def test_adjacent_page_break_headings_each_get_a_number(tmp_path, page_break):
    path = tmp_path / "adjacent-headings.hwpx"
    section = blank.section_xml([
        paragraph("연구과제 보고서", controls=blank.section_controls(blank.page_settings())),
        paragraph("요약문", controls=numbering("ROMAN_SMALL", 4), page_break=page_break),
        paragraph("서론", controls=numbering("DIGIT", 59), page_break=page_break),
    ])
    blank.save(path, ReportComposer("").header, section, title="연구과제 보고서")

    rows = results(path, RESEARCH)
    for rule, para, fmt, start in [
        ("요약문부터 서론 전 쪽번호", 2, "ROMAN_SMALL", 4),
        ("서론부터 끝 쪽번호", 3, "DIGIT", 59),
    ]:
        row = rows[rule]
        assert row["판정"] == "맞음"
        reading, = row["잰 값"]
        assert (reading["위치"], reading["종류"], reading["새 번호"]) == (
            f"Contents/section0.xml 문단 {para}", fmt, start,
        )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("section_hide", "page_hide", "hidden"), [
    ("0", "0", False),
    ("0", " true ", True),
    (" 1 ", "0", True),
])
def test_summary_number_controls_in_document_order(tmp_path, reverse, section_hide, page_hide, hidden):
    section_settings = blank.sec_pr(blank.page_settings()).replace(
        'hideFirstPageNum="0"', f'hideFirstPageNum="{section_hide}"',
    )
    controls = [
        '<hp:ctrl><hp:pageNum pos="TOP_CENTER" formatType="DIGIT" sideChar=""/></hp:ctrl>',
        '<hp:ctrl><hp:newNum numType="PAGE" num="59"/></hp:ctrl>',
        f'<hp:ctrl><hp:pageHiding hidePageNum="{page_hide}"/></hp:ctrl>',
        '<hp:ctrl><hp:newNum numType="PAGE" num="4"/></hp:ctrl>',
        '<hp:ctrl><hp:pageNum pos="BOTTOM_CENTER" formatType="ROMAN_SMALL" sideChar=""/></hp:ctrl>',
    ]
    if reverse:
        controls.reverse()
    section = blank.section_xml([
        paragraph("요약문", controls=xml.run_xml(0, section_settings + "".join(controls))),
        paragraph("서론", controls=numbering("DIGIT", 59), page_break=1),
    ])
    path = tmp_path / "summary-controls.hwpx"
    blank.save(path, ReportComposer("").header, section, title="연구과제 보고서")
    row = results(path, RESEARCH)["요약문부터 서론 전 쪽번호"]
    reading, = row["잰 값"]
    expected = ("DIGIT", "TOP_CENTER", 59) if reverse else ("ROMAN_SMALL", "BOTTOM_CENTER", 4)
    assert (reading["종류"], reading["배치"], reading["새 번호"]) == expected
    assert reading["번호 숨김"] is hidden
    assert row["판정"] == ("틀림" if reverse or hidden else "맞음")


@pytest.mark.parametrize(("intro_break", "verdict"), [("0", "맞음"), ("1", "틀림"), (" true ", "틀림")])
def test_control_before_intro_belongs_to_its_own_page(tmp_path, intro_break, verdict):
    path = tmp_path / "numbering-before-heading.hwpx"
    section = blank.section_xml([
        paragraph("요약문", controls=blank.section_controls(blank.page_settings()) + numbering("ROMAN_SMALL", 4)),
        paragraph("", controls=numbering("DIGIT", 59), page_break=1),
        paragraph("서론", page_break=intro_break),
    ])
    blank.save(path, ReportComposer("").header, section, title="연구과제 보고서")

    rows = results(path, RESEARCH)
    assert rows["요약문부터 서론 전 쪽번호"]["판정"] == verdict
    intro = rows["서론부터 끝 쪽번호"]
    assert intro["판정"] == verdict
    reading, = intro["잰 값"]
    assert reading["시작값 설정 위치"] == ("Contents/section0.xml 문단 2" if intro_break == "0" else None)


def test_only_an_exact_selection_adds_rules(tmp_path):
    path = research_report(tmp_path / "research.hwpx")
    common = check_format(path)
    for selection in ({"agency": RESEARCH["agency"]}, dict(RESEARCH, agency="다른 기관"),
                      dict(RESEARCH, doc_type="일반 보고서"), dict(RESEARCH, edition="다른 판본"),
                      dict(DECISION, edition=RESEARCH["edition"])):
        assert check_format(path, **selection) == common
    checked = check_format(path, **RESEARCH)
    assert checked["규칙별 결과"][:len(common["규칙별 결과"])] == common["규칙별 결과"]
    assert checked["틀린 규칙 수"] == 0
    rows = results(path, RESEARCH)
    assert rows["요약문부터 서론 전 쪽번호"]["잰 값"] == [
        {"위치": "Contents/section0.xml 문단 2", "종류": "ROMAN_SMALL", "배치": "BOTTOM_CENTER",
         "번호 설정 위치": "Contents/section0.xml 문단 2", "시작값 설정 위치": "Contents/section0.xml 문단 2",
         "새 번호": 4, "번호 숨김": False, "판정": "맞음"}
    ]
    assert rows["서론부터 끝 쪽번호"]["잰 값"][0]["새 번호"] == 59
    assert rows["서론부터 끝 쪽번호"]["판정"] == "맞음"
    assert rows["연구과제 본문 글자 크기"]["판정"] == rows["연구과제 본문 행간"]["판정"] == "맞음"
    assert rows["연구과제 본문 행간"]["위치"] == ["Contents/section0.xml 문단 5", "Contents/section0.xml 문단 6"]
    assert "렌더" in rows["서론부터 끝 쪽번호"]["비고"]


def test_public_tool_checks_research_body_with_merged_table(tmp_path):
    # A heading repeated inside a merged cell must not create a second section boundary.
    path = research_report(tmp_path / "research-merged.hwpx", body_line=160, table_rows=[
        [{"text": "서론", "merge": {"col": 2}}, ""],
        ["항목", "측정값"],
    ])
    checked = check_official_format(str(path), **RESEARCH)
    rows = {row["규칙"]: row for row in checked["규칙별 결과"]}
    assert rows["연구과제 본문 행간"]["판정"] == "틀림"
    assert rows["연구과제 본문 행간"]["위치"] == ["Contents/section0.xml 문단 6"]
    assert rows["요약문부터 서론 전 쪽번호"]["판정"] == rows["서론부터 끝 쪽번호"]["판정"] == "맞음"
    assert checked["틀린 규칙 수"] == 1


def test_public_tool_selects_decision_by_edition(tmp_path):
    path = standard_decision(tmp_path / "decision.hwpx")
    assert check_official_format(str(path), **DECISION) == check_format(path, **DECISION)
    assert check_official_format(str(path), **dict(DECISION, edition="")) == check_format(path)


@pytest.mark.parametrize(("change", "rule", "para"), [
    ({"body_line": 160}, "연구과제 본문 행간", 6),
    ({"summary_fmt": "DIGIT"}, "요약문부터 서론 전 쪽번호", 2),
    ({"intro_start": None}, "서론부터 끝 쪽번호", 4),
    ({"intro_pos": "TOP_CENTER"}, "서론부터 끝 쪽번호", 4),
    ({"last_controls": numbering("ROMAN_CAPITAL")}, "서론부터 끝 쪽번호", 6),
    ({"last_controls": numbering("DIGIT", 1)}, "서론부터 끝 쪽번호", 6),
])
def test_one_research_difference(tmp_path, change, rule, para):
    path = research_report(tmp_path / "different.hwpx", **change)
    checked = check_format(path, **RESEARCH)
    assert checked["틀린 규칙 수"] == 1
    wrong, = [r for r in checked["규칙별 결과"] if r["판정"] == "틀림"]
    assert (wrong["규칙"], wrong["위치"]) == (rule, [f"Contents/section0.xml 문단 {para}"])


def test_decision_scope(tmp_path):
    path = standard_decision(tmp_path / "decision.hwpx")
    rows = results(path, DECISION)
    assert rows["관련법령 제목 글자 크기"]["위치"] == ["Contents/section0.xml 문단 3"]
    for name in ("관련법령 본문 글자 크기", "관련법령 본문 행간"):
        assert rows[name]["판정"] == "맞음"
        assert rows[name]["위치"] == ["Contents/section0.xml 문단 4", "Contents/section0.xml 문단 5"]
    assert rows["관련법령 제목 글자 크기"]["판정"] == "맞음"
    assert set(rows) - set(results(path, {})) == {"관련법령 제목 글자 크기", "관련법령 본문 글자 크기", "관련법령 본문 행간"}


@pytest.mark.parametrize(("change", "rule", "paras"), [
    ({"body_line": 180}, "관련법령 본문 행간", [5]),
    ({"title_size": 12}, "관련법령 제목 글자 크기", [3]),
    ({"body_size": 10.5}, "관련법령 본문 글자 크기", [4, 5]),
])
def test_one_decision_difference(tmp_path, change, rule, paras):
    path = standard_decision(tmp_path / "different.hwpx", **change)
    checked = check_format(path, **DECISION)
    assert checked["틀린 규칙 수"] == 1
    wrong, = [r for r in checked["규칙별 결과"] if r["판정"] == "틀림"]
    assert (wrong["규칙"], wrong["위치"]) == (rule, [f"Contents/section0.xml 문단 {i}" for i in paras])


def test_unresolved_style_and_missing_boundary(tmp_path):
    path = research_report(tmp_path / "research.hwpx")

    def remove_evidence(parts):
        del parts["Contents/header.xml"]
        section = parts["Contents/section0.xml"].decode().replace("요 약 문", "앞부분")
        parts["Contents/section0.xml"] = section.encode()

    rows = results(changed_package(path, remove_evidence), RESEARCH)
    assert rows["요약문부터 서론 전 쪽번호"]["판정"] == "잴 수 없음"
    assert rows["연구과제 본문 글자 크기"]["판정"] == rows["연구과제 본문 행간"]["판정"] == "잴 수 없음"
    assert rows["서론부터 끝 쪽번호"]["판정"] == "맞음"


def test_missing_references_do_not_match_header_properties_without_ids(tmp_path):
    path = research_report(tmp_path / "research.hwpx")

    def remove_ids(parts):
        header = ET.fromstring(parts["Contents/header.xml"])
        for tag in ("charPr", "paraPr"):
            default = header.find(f".//{HH}{tag}[@id='0']")
            del default.attrib["id"]
        parts["Contents/header.xml"] = ET.tostring(header)

        section = ET.fromstring(parts["Contents/section0.xml"])
        last_body = section[5]
        del last_body.attrib["paraPrIDRef"]
        del last_body.find(HP + "run").attrib["charPrIDRef"]
        parts["Contents/section0.xml"] = ET.tostring(section)

    rows = results(changed_package(path, remove_ids), RESEARCH)
    for rule in ("연구과제 본문 글자 크기", "연구과제 본문 행간"):
        assert [r["판정"] for r in rows[rule]["잰 값"]] == ["맞음", "잴 수 없음"]
        assert rows[rule]["위치"] == ["Contents/section0.xml 문단 6"]


@pytest.mark.parametrize(("start", "expected"), [(59, "맞음"), (0, "틀림")])
def test_section_start_precedes_intro_heading(tmp_path, start, expected):
    path = research_report(tmp_path / "research.hwpx", intro_start=None)

    def split_before_intro(parts):
        split_section(parts, 3, start_page=start)

    rows = results(changed_package(path, split_before_intro), RESEARCH)
    assert rows["연구과제 본문 행간"]["판정"] == rows["요약문부터 서론 전 쪽번호"]["판정"] == "맞음"
    intro = rows["서론부터 끝 쪽번호"]
    assert intro["잰 값"][0]["시작값 설정 위치"] == "Contents/section1.xml 문단 1"
    assert (intro["판정"], intro["위치"], intro["잰 값"][0]["새 번호"]) == (
        expected, ["Contents/section1.xml 문단 2"], start,
    )


def test_character_size_checks_all_text_runs(tmp_path):
    path = research_report(tmp_path / "mixed-sizes.hwpx")

    def append_small_run(parts):
        section = ET.fromstring(parts["Contents/section0.xml"])
        run = ET.SubElement(section[4], HP + "run", {"charPrIDRef": "0"})
        ET.SubElement(run, HP + "t").text = "추가 문장."
        parts["Contents/section0.xml"] = ET.tostring(section)

    rows = results(changed_package(path, append_small_run), RESEARCH)
    size = rows["연구과제 본문 글자 크기"]
    assert size["판정"] == "틀림"
    assert size["위치"] == ["Contents/section0.xml 문단 5"]
    assert size["잰 값"][0]["글자 크기(pt)"] == [10.5, 10]
    assert rows["연구과제 본문 행간"]["판정"] == "맞음"


def test_spacing_requires_a_percentage(tmp_path):
    path = standard_decision(tmp_path / "decision.hwpx")

    def fixed_spacing(parts):
        key = "Contents/header.xml"
        header = ET.fromstring(parts[key])
        for spacing in header.iter(HH + "lineSpacing"):
            if spacing.get("type") == "PERCENT" and spacing.get("value") == "160":
                spacing.set("type", "FIXED")
        parts[key] = ET.tostring(header)

    spacing = results(changed_package(path, fixed_spacing), DECISION)["관련법령 본문 행간"]
    assert spacing["판정"] == "틀림"
    assert spacing["잰 값"][0]["행간 종류"] == "FIXED"


def test_law_paragraphs_cross_section_until_next_decision_heading(tmp_path):
    path = standard_decision(tmp_path / "decision.hwpx", body_line=180)

    def continue_in_new_section(parts):
        key = "Contents/section0.xml"
        parts[key] = parts[key].replace("붙임 1. 참고 자료".encode(), "5. 결 론".encode())
        split_section(parts, 4)

    rows = results(changed_package(path, continue_in_new_section), DECISION)
    assert rows["관련법령 본문 행간"]["위치"] == ["Contents/section1.xml 문단 2"]
    assert rows["관련법령 본문 행간"]["판정"] == "틀림"
    assert rows["관련법령 본문 글자 크기"]["판정"] == "맞음"
