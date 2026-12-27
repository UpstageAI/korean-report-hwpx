"""법제처 별지 앞·뒤의 원문, 편집 가능한 칸, MCP 도구 간 왕복을 대조한다."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx import doctypes, http_security, local_files, server


FORMS = {
    "objection": ("32", "이의신청서", "세무서장"),
    "review_request": ("29", "심사청구서", "국세청장"),
    "tax_tribunal": ("35", "조세심판청구서", "조세심판원장"),
    "local_objection": ("56", "지방세 이의신청서", "지방자치단체의 장"),
    "local_tribunal": ("59", "심판청구서", "조세심판원장"),
}


def build(tmp_path, kind, doc):
    made = server.build_document(doc, kind, out_path=str(tmp_path / f"{kind}.hwpx"), export_markdown=True)
    with ZipFile(made["hwpx"]) as archive:
        assert archive.testzip() is None
        section = ET.fromstring(archive.read("Contents/section0.xml"))
        header = ET.fromstring(archive.read("Contents/header.xml"))
    return made, section, header, Path(made["md"]).read_text("utf-8")


def text(node):
    return "".join(node.itertext())


@pytest.mark.parametrize("kind", FORMS)
@pytest.mark.parametrize("date", ["", "2026. 12. 31."])
def test_written_date_keeps_one_right_aligned_text_run(tmp_path, kind, date):
    _, section, header, _ = build(tmp_path, kind, {"date": date})
    front = section.find(".//{*}tbl")
    pattern = r"2026년 12월 31일" if date else r"년 +월 +일"
    paragraph = next(p for p in front.iterfind(".//{*}p")
                     if re.fullmatch(pattern, text(p)) and p.find(".//{*}tab") is None)
    assert re.fullmatch(pattern, paragraph.find("{*}run/{*}t").text)
    prop = header.find(f".//{{*}}paraPr[@id='{paragraph.get('paraPrIDRef')}']")
    assert prop.find("{*}align").get("horizontal") == "RIGHT"


@pytest.mark.parametrize("kind,prefix,ending", [
    ("review_request", "○ 대리인 없이", "국선대리인 선정을 신청할 수 있습니다."),
    ("objection", "○ 대리인 없이", "국선대리인 선정을 신청할 수 있습니다."),
    ("tax_tribunal", "○ 대리인 없이", "국선대리인 선정을 신청할 수 있습니다."),
    ("local_objection", "① 특별시세ㆍ광역시세", "제외한다]의 경우 시ㆍ도지사"),
])
def test_guide_reflows_each_source_paragraph(tmp_path, kind, prefix, ending):
    _, section, _, md = build(tmp_path, kind, {})
    back = section.findall("./{*}p/{*}run/{*}tbl")[1]
    paragraph = next(p for p in back.iterfind(".//{*}p") if text(p).startswith(prefix))
    assert text(paragraph).endswith(ending)
    assert paragraph.find(".//{*}lineBreak") is None
    assert text(paragraph) in md


@pytest.mark.parametrize("kind", FORMS)
def test_example_through_tools(tmp_path, kind):
    number, alias, recipient = FORMS[kind]
    assert doctypes.get(alias).key == kind
    guide = server.get_writing_guide(alias)
    assert "tax_appeal_path" in guide["guide"] and "기안문" in guide["guide"]
    schema = guide["schema"][kind]
    assert {"claimant", "authority", "disposition", "reason", "agent", "body", "evidence"} <= schema.keys()
    example = guide[f"example_{kind}"]
    original = deepcopy(example)
    checked = server.check_structure(example, alias)
    assert checked["ok"] and checked["doc_type"] == kind
    made, section, header, md = build(tmp_path, kind, example)
    assert example == original
    assert made["warnings"] == [] and made["blanks"] == checked["blanks"]
    assert made["structure"]["notice_date"] == "2026. 5. 7."
    listing = server.read_hwpx(made["hwpx"], limit=400)
    readback = "\n".join(p["text"] for p in listing["paragraphs"])
    for value in [f"제{number}호서식", "(앞쪽)", "(뒤쪽)", "접수증", recipient,
                  example["claimant"]["name"], example["reason"], example["authority"], example["disposition"]["tax"]]:
        assert value in readback and value in md
    page = section.find(".//{*}pagePr")
    assert (int(page.get("width")), int(page.get("height"))) == tuple(round(mm * 7200 / 25.4) for mm in (210, 297))
    tables = section.findall("./{*}p/{*}run/{*}tbl")
    front, back = tables[:2]
    assert "(앞쪽)" in text(front) and "(뒤쪽)" in text(back)
    assert ("접수증" in text(front)) == kind.startswith("local_")
    assert ("접수증" in text(back)) != kind.startswith("local_")
    receipt = next(c for c in front.iterfind(".//{*}tc") if text(c) == "접수번호")
    border = header.find(f".//{{*}}borderFill[@id='{receipt.get('borderFillIDRef')}']")
    assert border.find(".//{*}winBrush").get("faceColor") == ("#D6D6D6" if kind.startswith("local_") else "#B2B2B2")
    for table in [front, back]:
        # 모든 원자 칸을 한 번씩만 덮는지 확인한다. 병합·쪽 크기를 잃은 HWPX는 통과할 수 없다.
        occupancy = Counter()
        rows, cols = int(table.get("rowCnt")), int(table.get("colCnt"))
        for cell in table.findall("./{*}tr/{*}tc"):
            addr, span = cell.find("{*}cellAddr"), cell.find("{*}cellSpan")
            x, y = int(addr.get("colAddr")), int(addr.get("rowAddr"))
            dx, dy = int(span.get("colSpan")), int(span.get("rowSpan"))
            occupancy.update((r, c) for r in range(y, y + dy) for c in range(x, x + dx))
        assert occupancy == Counter((r, c) for r in range(rows) for c in range(cols))
    assert any(int(span.get("rowSpan")) > 1 for span in front.iterfind(".//{*}cellSpan"))
    assert any(int(span.get("colSpan")) > 1 for span in front.iterfind(".//{*}cellSpan"))


@pytest.mark.parametrize("kind", FORMS)
def test_every_printed_run_matches_source_and_no_text_omitted(kind):
    number = FORMS[kind][0]
    # 공개 시험에서도 원문을 대조하도록 법제처 PDF의 -layout 텍스트를 그대로 보관한다.
    original = (Path(__file__).parent / "fixtures" / "appeal" / f"{number}.txt").read_text("utf-8")
    pages = original.rstrip("\f").split("\f")
    rules = server.get_rules(doc_type=kind)
    assert rules["source"]["form"] == f"별지 제{number}호서식"
    assert rules["source"]["law"] in pages[0] and rules["source"]["revision"] in pages[0]
    assert rules["source"]["url"].startswith("https://www.law.go.kr/LSW/flDownload.do?flSeq=")
    assert len(rules["pages"]) == len(pages)
    for page, source in zip(rules["pages"], pages):
        runs = [run["text"] for row in page["rows"] for cell in row["cells"]
                for line in cell.get("lines", []) for run in line["runs"] if "text" in run]
        for literal in runs:
            assert literal in source  # 글자 사이 원문 띄어쓰기도 보존한다.
        # 서로 다른 열·세로 글자의 PDF 추출 순서는 달라질 수 있다. 빠진/중복된 글자까지 검출한다.
        assert Counter("".join("".join(runs).split())) == Counter("".join(source.split()))


@pytest.mark.parametrize("kind", FORMS)
def test_required_warnings_and_empty_slots(tmp_path, kind):
    example = server.get_writing_guide(kind)[f"example_{kind}"]
    for path, labels in (("claimant", ("성명(claimant.name)", "(claimant.address)")), ("authority", ("처분청",)),
                         ("notice_date", ("처분통지일",)), ("disposition", ("처분 내용", "처분 세액(disposition.amount)")),
                         ("reason", ("청구 이유",))):
        partial = {k: v for k, v in example.items() if k not in (path, "body")}
        warnings = server.check_structure(partial, kind)["warnings"]
        assert all(label in warning for label, warning in zip(labels, warnings, strict=True))
    made, section, _, _ = build(tmp_path, kind, {})
    assert made["structure"] == {}
    assert made["warnings"] == server.check_structure({}, kind)["warnings"]
    blanks = {item["위치"] for item in made["blanks"]}
    assert {"claimant.name", "notice_date", "authority", "reason", "date", "disposition.tax"} <= blanks
    assert "별지와 같음" not in text(section)
    assert "예시" not in text(section)
    assert "접수번호" not in blanks


@pytest.mark.parametrize("kind", FORMS)
def test_short_long_and_block_reasons(tmp_path, kind):
    short = "부과처분 취소"
    made, tree, _, md = build(tmp_path, kind, {"reason": short})
    first = tree.find(".//{*}tbl")
    assert short in text(first) and "별지와 같음" not in md
    assert len(tree.findall("./{*}p[@pageBreak='1']")) == 1
    long = "중복된 과세표준을 바로잡아 주십시오. " * 36
    for doc in ({"reason": long}, {"body": [{"type": "l1", "text": "신청 취지"}, {"type": "l2", "text": "처분 취소"},
                                           {"type": "l3", "text": "부과 내역"}, {"type": "l4", "text": "중복 반영"},
                                           {"type": "table", "rows": [["항목", "자료"], ["가", "명세서"]]},
                                           {"type": "l1", "text": "소명 내용"}], "evidence": ["부과명세서 사본"]}):
        made, tree, _, md = build(tmp_path, kind, doc)
        assert all("청구 이유" not in w for w in made["warnings"])
        assert "별지와 같음" in text(tree.find(".//{*}tbl")) and "별지와 같음" in md
        reason = server.get_rules(doc_type=kind)["reason_title"]
        assert md.index("(뒤쪽)") < md.index("## " + reason)
        attached = kind == "tax_tribunal" and "evidence" in doc
        breaks = tree.findall("./{*}p[@pageBreak='1']")
        assert len(breaks) == (3 if attached else 2)
        if attached:
            assert "별지 제36호의2서식" in text(breaks[-1].find(".//{*}tbl"))
        if "body" in doc:
            for value in ("1.", "가.", "1)", "가)", "부과명세서 사본", "증거목록" if attached else "증거 목록", "명세서", "2."):
                assert value in text(tree) and value in md
            assert "| 항목 | 자료 |" in md
        else:
            assert long.strip() in md and long.strip() in text(tree)


@pytest.mark.parametrize("kind", ["review_request", "tax_tribunal", "local_tribunal"])
def test_prior_objection_date_pair(kind):
    check = lambda **doc: server.check_structure(doc, kind)["warnings"]
    for field in ("objection_date", "decision_date"):
        assert any("함께 확인" in w for w in check(**{field: "2026-06-03"}))
    assert not any("함께 확인" in w for w in check(objection_date="2026-05-20", decision_date="2026.6.3"))


@pytest.mark.parametrize("kind, field, yes, no", [
    ("tax_tribunal", "preview", "여", "부"), ("tax_tribunal", "statement", "여", "부"),
    ("tax_tribunal", "counsel", "여", "부"), ("local_objection", "electronic", "신청", "신청하지 않음"),
])
@pytest.mark.parametrize("value", [True, False])
def test_each_check_marks_only_selected_option(tmp_path, kind, field, yes, no, value):
    made, tree, _, md = build(tmp_path, kind, {"checks": {field: value}})
    front = text(tree.find(".//{*}tbl"))
    assert front.count("[√]") == 1
    assert re.search((yes if value else no) + r"\s*\[√\]", front)
    assert "[√]" in md and "checks." + field not in {b["위치"] for b in made["blanks"]}


@pytest.mark.parametrize("recipient", ["세무서장", "지방국세청장"])
def test_recipient_and_representative(tmp_path, recipient):
    doc = {"recipient": recipient, "agent": {"name": "예시 대리인", "role": "세무사", "birth_date": "1990-01-02"}}
    made, tree, header, md = build(tmp_path, "objection", doc)
    other = "지방국세청장" if recipient == "세무서장" else "세무서장"
    assert recipient in md and other not in md
    address = next(p for p in tree.iterfind(".//{*}tc//{*}p") if text(p).endswith("귀하"))
    for run, label, height, bold in zip(address.findall("{*}run"), (recipient, "귀하"),
                                        ("1300", "1000"), (True, False), strict=True):
        assert text(run).strip() == label
        prop = header.find(f".//{{*}}charPr[@id='{run.get('charPrIDRef')}']")
        assert prop.get("height") == height and (prop.find("{*}bold") is not None) == bold
    assert "예시 대리인" in text(tree) and "1990. 1. 2." in md
    assert re.search(r"세 무 사\s*\[√\]", md)
    assert "agent.principal" in {b["위치"] for b in made["blanks"]}


@pytest.mark.parametrize("kind,bad", [
    ("objection", {"checks": {"electronic": True}}), ("local_tribunal", {"investigator": "조사기관"}),
    ("tax_tribunal", {"checks": {"preview": "아니오"}}), ("objection", {"recipient": "국세청장"}),
    ("review_request", {"agent": {"role": "관세사"}}), ("local_objection", {"agent": ["대리인"]}),
    ("tax_tribunal", {"body": [{"type": "table", "rows": [["금액"], []]}]}),
    ("objection", {"evidence": "증거서류"}), ("local_objection", {"body": [{"type": "l1", "text": ""}]}),
])
def test_invalid_fields_rejected(kind, bad):
    with pytest.raises(ValueError):
        server.check_structure(bad, kind)


def test_outside_output_root_local_and_http(tmp_path, monkeypatch):
    root = tmp_path / "허용 폴더"
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(root))
    outside = str(tmp_path / "outside.hwpx")
    with pytest.raises(ValueError) as local:
        server.build_document({}, "objection", out_path=outside)
    assert str(local_files.output_root().absolute()) in str(local.value)
    assert "KOREAN_REPORT_HWPX_OUT_DIR" in str(local.value)
    token = http_security.current_http.set(object())
    try:
        with pytest.raises(ValueError) as http:
            server.build_document({}, "objection", out_path=outside)
        assert str(http.value) == "out_path는 기본 저장 폴더의 .hwpx 파일이어야 함"
    finally:
        http_security.current_http.reset(token)
    assert not Path(outside).exists()


def test_reason_table_preserves_manuscript_blanks(tmp_path):
    rows = [["항목", "값"], ["고지 세액", "100"], ["", ""]]
    doc = {"body": [{"type": "table", "rows": rows}]}
    made, section, _, md = build(tmp_path, "review_request", doc)
    assert made["structure"]["body"] == doc["body"]
    assert "이하 빈칸" not in text(section) and "이하 빈칸" not in md
    assert "|  |  |" in md


def para_properties(header, paragraph):
    return header.find(f".//{{*}}paraPr[@id='{paragraph.get('paraPrIDRef')}']")


def margin(properties, side):
    return int(properties.find(f".//{{*}}case/.//{{*}}{side}").get("value")) / 100


def char_properties(header, run):
    return header.find(f".//{{*}}charPr[@id='{run.get('charPrIDRef')}']")


def printed_advances(header, paragraph):
    """생성된 탭 정지점·글자 크기·장평으로 각 글자의 시작과 끝(pt)을 읽는다."""
    pp = para_properties(header, paragraph)
    x = margin(pp, "left")
    tab_pr = header.find(f".//{{*}}tabPr[@id='{pp.get('tabPrIDRef')}']")
    stops = [int(t.get("pos")) / 100 for t in tab_pr.findall(".//{*}case/{*}tabItem")]
    advances = []
    for run in paragraph.findall("{*}run"):
        cp = char_properties(header, run)
        em = int(cp.get("height")) / 100
        ratio = cp.find("{*}ratio")
        for item in run.findall("{*}t"):
            if item.find("{*}tab") is not None:
                x = next(stop for stop in stops if stop > x + 0.01)
            letters = " " if item.find("{*}nbSpace") is not None else text(item)
            for ch in letters:
                lang = "latin" if ch.isascii() else "hangul" if "가" <= ch <= "힣" else "symbol"
                width = em * (0.5 if ch.isascii() else 1) * int(ratio.get(lang)) / 100
                advances.append((ch, x, x + width))
                x += width
    return advances


@pytest.mark.parametrize("kind,field,prefix,starts,width", [
    ("local_objection", "electronic", "⑤결정서", (305.8, 440.8), 24.9),
    ("tax_tribunal", "preview", "심리자료 사전열람", (187.9, 230.4), 20.0),
    ("tax_tribunal", "statement", "의견진술 신청", (138.5, 181.0), 20.0),
    ("tax_tribunal", "counsel", "국선대리인 선정 신청 여부", (182.4, 235.0), 20.0),
    ("review_request", "role", "세무사", (61.9,), 28.9),
    ("objection", "role", "세무사", (61.9,), 28.9),
    ("tax_tribunal", "role", "세무사", (61.9,), 28.9),
    ("local_objection", "role", "세무사", (54.9,), 30.4),
    ("local_tribunal", "role", "세무사", (59.6,), 30.3),
])
def test_checkbox_positions_and_text_width_are_invariant(tmp_path, kind, field, prefix, starts, width):
    # 원문 칸의 왼쪽을 기준으로 잰 [의 좌표와 ]까지의 폭. 미정·양쪽 선택을 같은 좌표로 대조한다.
    expected_extent = None
    for selected in [None, True, False]:
        doc = {"checks": {field: selected}} if field != "role" else {
            "agent": {"role": {None: None, True: "세무사", False: "변호사"}[selected]}}
        _, section, header, _ = build(tmp_path, kind, doc)
        p = next(p for p in section.find(".//{*}tbl").iterfind(".//{*}p")
                 if text(p).replace(" ", "").startswith(prefix.replace(" ", "")) and "[" in text(p))
        positions = printed_advances(header, p)
        opens = [x for ch, x, _ in positions if ch == "["]
        closes = [end for ch, _, end in positions if ch == "]"]
        assert opens == pytest.approx(starts, abs=0.12)
        assert [end - x for x, end in zip(opens, closes, strict=True)] == pytest.approx([width] * len(starts), abs=0.1)
        extent = sum(end - x for _, x, end in positions)
        if expected_extent is None:
            expected_extent = extent
        assert extent == pytest.approx(expected_extent)
        marks = [(x, end) for ch, x, end in positions if ch == "√"]
        if selected is None or (field == "role" and not selected):
            assert not marks
        else:
            (start, end), = marks
            index = 0 if selected else 1
            assert opens[index] < start < end < closes[index]
            assert end - start == pytest.approx(10)


@pytest.mark.parametrize("kind,prefix,heights,source_width", [
    ("tax_tribunal", "3. 2번 자료", [10], 357.48),
    ("local_tribunal", "⑤이의신청 결정서를", [10, 9], 245.42),
])
def test_printed_label_matches_pdf_width_inside_cell(tmp_path, kind, prefix, heights, source_width):
    _, section, header, _ = build(tmp_path, kind, {})
    cell = next(c for c in section.iterfind(".//{*}tc")
                if any(text(p).startswith(prefix) for p in c.findall("{*}subList/{*}p")))
    p = next(p for p in cell.findall("{*}subList/{*}p") if text(p).startswith(prefix))
    runs = p.findall("{*}run")
    assert [int(char_properties(header, r).get("height")) / 100 for r in runs] == heights
    assert p.find(".//{*}lineBreak") is None
    positions = printed_advances(header, p)
    start, end = positions[0][1], positions[-1][2]
    assert end - start == pytest.approx(source_width, abs=1.5)  # 장평 1% 단위의 반올림
    assert end < int(cell.find("{*}cellSz").get("width")) / 100


@pytest.mark.parametrize("kind,prefix,source_lines,last_top", [
    ("review_request", "□ 제도개요", [1, 3, 1, 4, 2, 1, 2], 336.6),
    ("objection", "□ 제도개요", [1, 3, 1, 4, 2, 1, 2], 337.4),
    ("tax_tribunal", "□ 제도개요", [1, 3, 1, 4, 2, 1, 2], 336.6),
    ("local_objection", "1. 개요", [1, 3, 1, 1, 2, 2, 1, 1, 2], 235.9),
])
def test_guide_last_line_preserves_source_bottom_space(tmp_path, kind, prefix, source_lines, last_top):
    _, section, header, _ = build(tmp_path, kind, {})
    back = section.findall("./{*}p/{*}run/{*}tbl")[1]
    cell = next(c for c in back.iterfind(".//{*}tc") if text(c).startswith(prefix))
    y = 0
    for p, count in zip(cell.findall("{*}subList/{*}p"), source_lines, strict=True):
        pp = para_properties(header, p)
        size = int(char_properties(header, p.find("{*}run")).get("height")) / 100
        pitch = size * int(pp.find(".//{*}lineSpacing").get("value")) / 100
        y += margin(pp, "prev") + pitch * count
    assert y - pitch == pytest.approx(last_top, abs=0.5)
    assert y < int(cell.find("{*}cellSz").get("height")) / 100


@pytest.mark.parametrize("kind", ["local_tribunal", "local_objection"])
def test_bounded_values_wrap_or_move_intact_to_attachment(tmp_path, kind):
    detail = "처분 내역 " * 45
    decision = "결정 내용 " * 45
    reason = "이중 과세 " * 19
    doc = {"disposition": {"text": detail.strip(), "tax": "취득세"}, "reason": reason.strip()}
    if kind == "local_tribunal":
        doc["decision"] = decision.strip()
    _, section, _, md = build(tmp_path, kind, doc)
    front = section.find(".//{*}tbl")
    for label, value in [("③통지된", detail.strip()), ("⑥이의신청에", decision.strip())]:
        if label.startswith("⑥") and "decision" not in doc:
            continue
        cell = next(c for c in front.iterfind(".//{*}tc") if text(c).startswith(label))
        assert text(cell.findall("{*}subList/{*}p")[1]) == "별지와 같음"
        assert value in text(section) and value in md and value not in text(front)
    reason_cell = next(c for c in front.iterfind(".//{*}tc") if text(c).startswith(("⑦불복", "④불복")))
    value_p = reason_cell.findall("{*}subList/{*}p")[1]
    if kind == "local_tribunal":
        assert value_p.find(".//{*}lineBreak") is not None
        assert text(value_p) == reason.strip()
    else:
        assert text(value_p) == "별지와 같음" and reason.strip() in text(section)
    assert len(section.findall("./{*}p[@pageBreak='1']")) == 2


@pytest.mark.parametrize("kind", ["local_objection", "local_tribunal"])
def test_example_values_clear_labels_and_lower_rules(tmp_path, kind):
    example = server.get_writing_guide(kind)[f"example_{kind}"]
    _, section, header, _ = build(tmp_path, kind, example)
    dates = []
    cells = section.find(".//{*}tbl").findall(".//{*}tc")
    for number in ("③④" if kind == "local_objection" else "③④⑤⑥⑦"):
        cell = next(c for c in cells if text(c).startswith(number))
        paragraphs = cell.findall("{*}subList/{*}p")
        label, value = paragraphs
        label_pp, value_pp = (para_properties(header, p) for p in paragraphs)
        size = max(int(char_properties(header, r).get("height")) / 100 for r in label.findall("{*}run"))
        label_bottom = margin(label_pp, "prev") + size
        top = label_bottom + margin(value_pp, "prev")
        value_size = int(char_properties(header, value.find("{*}run")).get("height")) / 100
        pitch = value_size * int(value_pp.find(".//{*}lineSpacing").get("value")) / 100
        assert top - label_bottom >= 1.5
        assert margin(label_pp, "left") == margin(value_pp, "left")
        assert top + pitch <= int(cell.find("{*}cellSz").get("height")) / 100 - 2
        if kind == "local_tribunal" and text(label).startswith(("④", "⑤")):
            dates.append((round(top, 2), text(value)))
    if kind == "local_tribunal":
        assert dates == [(14.9, "2026. 5. 10."), (14.9, "2026. 5. 18.")]
