"""불복 흐름 서식의 인쇄 문구·입력 칸과 세 도구의 결과를 함께 확인한다."""

import re
from collections import Counter
from pathlib import Path

import pytest

from korean_report_hwpx import doctypes, server
from korean_report_hwpx.format_check import _text as paragraph_text
from test_appeal_forms import build, text

FORMS = {
    "evidence_list": ("36의2", "증거목록"),
    "pre_assessment_review": ("56의3", "과세전적부심사청구서"),
    "pre_assessment_review_nts": ("56의4", "국세청용 과세전적부심사청구서"),
    "opinion_statement": ("26", "의견진술신청서"),
    "local_pre_assessment_review": ("53", "지방세 과세전적부심사청구서"),
    "local_opinion_statement": ("60", "지방세 의견진술신청서"),
}


@pytest.mark.parametrize("kind", FORMS)
def test_source_text_and_example_round_trip(tmp_path, kind):
    number, alias = FORMS[kind]
    assert doctypes.get(alias).key == kind
    rules = server.get_rules(doc_type=kind)
    source = (Path(__file__).parent / "fixtures" / "appeal" / f"{number}.txt").read_text().rstrip("\f").split("\f")
    _, blank, _, md = build(tmp_path, kind, {})
    tables = blank.findall("./{*}p/{*}run/{*}tbl")
    for page, table, expected in zip(rules["pages"], tables, source, strict=True):
        # PDF의 열별 추출 순서가 다를 수 있으므로, 한 쪽의 글자를 빠짐·중복까지 센다.
        flat = lambda s: Counter("".join(s.split()))
        runs = [r for row in page["rows"] for c in row["cells"] for l in c.get("lines", []) for r in l["runs"]]
        assert flat("".join(r.get("text", "") for r in runs)) == flat(expected)
        assert flat(text(table)) == flat(expected.replace("è", "➜"))
        assert all(r["text"] in expected for r in runs if r.get("text"))
    assert rules["source"]["form"] in md
    guide = server.get_writing_guide(alias)
    example = guide["example_" + kind]
    made, _, _, md = build(tmp_path, kind, example)
    assert made["warnings"] == server.check_structure(example, kind)["warnings"] == []
    readback = "\n".join(p["text"] for p in server.read_hwpx(made["hwpx"], limit=400)["paragraphs"])
    for value in (example["claimant"]["name"], rules["title"], rules["source"]["form"]):
        assert value in readback and value in md
    assert "필수 빈칸부터" in guide["guide"]


@pytest.mark.parametrize("role", ["처분청", "청구인"])
def test_inventory_continues_with_original_header_and_numbering(tmp_path, role):
    doc = {"case_number": "접수 예시", "submitter": role,
           "evidence": [{"name": "첫 자료", "number": f"{role} 제8호증"}, *[f"자료 {i}" for i in range(25)]]}
    _, section, _, md = build(tmp_path, "evidence_list", doc)
    first, second = section.findall("./{*}p/{*}run/{*}tbl")
    for table in (first, second):
        for literal in ("별지 제36호의2서식", "접수 예시", "명칭", "작성일", "입증취지"):
            assert literal in text(table)
    for i in range(8, 34):
        assert f"{role} 제{i}호증" in text(section) and f"{role} 제{i}호증" in md
    assert "자료 24" in text(second)


def test_inventory_mixed_numbers_preserve_automatic_sequence(tmp_path):
    doc = {"evidence": ["a", {"name": "b", "number": "청구인 제5호증"}, "c",
                        {"name": "d", "number": "갑 제1호증"}, "e"]}
    _, section, _, _ = build(tmp_path, "evidence_list", doc)
    rows = section.find(".//{*}tbl").findall("{*}tr")
    start = server.get_rules(doc_type="evidence_list")["evidence_grid"]["first_row"]
    data_rows = rows[start:start + len(doc["evidence"])]
    assert [[text(cell) for cell in row.findall("{*}tc")[:2]] for row in data_rows] == [
        ["청구인 제1호증", "a"], ["청구인 제5호증", "b"], ["청구인 제6호증", "c"],
        ["갑 제1호증", "d"], ["청구인 제7호증", "e"],
    ]


@pytest.mark.parametrize("evidence,expected", [(None, {}), (["  ", "a"], {"evidence": ["a"]})])
def test_empty_evidence_inputs_match_omission(tmp_path, evidence, expected):
    kind = "evidence_list"
    doc = {"evidence": evidence}
    assert server.check_structure(doc, kind) == server.check_structure(expected, kind)
    made, section, _, md = build(tmp_path, kind, doc)
    original, sheet, _, expected_md = build(tmp_path, kind, expected)
    assert made["structure"] == original["structure"]
    assert text(section) == text(sheet) and md == expected_md


def test_evidence_attached_after_reason_and_reuses_standalone_table(tmp_path):
    evidence = ["거래명세서", {"name": "재고대장", "date": "2026-05-07", "author": "예시 법인", "purpose": "입고 수량 대조"}]
    header = {"date": "2026-06-01", "submitter": "처분청", "case_number": "접수 예시"}
    doc = {"body": [{"type": "l1", "text": "중복 반영분 취소"}], "evidence": evidence, "evidence_header": header}
    _, section, _, md = build(tmp_path, "tax_tribunal", doc)
    _, sheet, _, _ = build(tmp_path, "evidence_list", {**header, "evidence": evidence})
    attached = section.findall("./{*}p/{*}run/{*}tbl")[-1]
    assert text(attached) == text(sheet.find(".//{*}tbl"))
    assert md.index("중복 반영분 취소") < md.index("<td", md.index("중복 반영분 취소")) < md.rindex("입고 수량 대조")
    assert "처분청 제2호증" in text(attached)
    for kind in ("objection", "local_tribunal"):
        _, other, _, md = build(tmp_path, kind, {"evidence": evidence})
        assert "재고대장 — 입고 수량 대조" in md and "재고대장 — 입고 수량 대조" in text(other)


@pytest.mark.parametrize("raw", ["2026-13-45", "2026년 2월 30일", "어제", "20260507x", "2026. 5. 7"])
def test_invalid_date_preserved_in_check_and_build(tmp_path, raw):
    doc = {"notice_date": raw, "date": raw, "agent": {"birth_date": raw}, "decision_date": raw}
    warnings = server.check_structure(doc, "tax_tribunal")["warnings"]
    made, section, _, md = build(tmp_path, "tax_tribunal", doc)
    assert made["warnings"] == warnings and made["structure"]["notice_date"] == raw
    assert raw in text(section) and raw in md
    for key in ("notice_date", "date", "agent.birth_date", "decision_date"):
        assert any(f"({key})" in w and "실제 날짜" in w for w in warnings)


@pytest.mark.parametrize("raw", ["2024-02-29", "2024. 2. 29.", "2024년 2월 29일", "20240229"])
def test_inline_dates_are_single_runs(tmp_path, raw):
    made, section, _, md = build(tmp_path, "review_request", dict.fromkeys(("date", "notice_date", "objection_date", "decision_date"), raw))
    assert not any("실제 날짜" in w for w in made["warnings"])
    assert md.count("2024년 2월 29일") == 4
    assert len([t for t in section.iterfind(".//{*}t") if "2024년 2월 29일" in text(t)]) == 4


def test_all_declared_date_fields_report_their_paths():
    for spec in doctypes.APPEALS:
        fields = server.get_rules(doc_type=spec.key)["fields"]
        for path, field in fields.items():
            if field.get("type") == "date":
                parent, dot, name = path.partition(".")
                doc = {parent: {name: "어제"} if dot else "어제"}
                assert any(path in w and "실제 날짜" in w for w in server.check_structure(doc, spec.key)["warnings"])


@pytest.mark.parametrize("kind", [spec.key for spec in doctypes.APPEALS])
def test_required_and_optional_blanks(kind):
    result = server.check_structure({}, kind)
    slots = {b["위치"]: b["필수"] for b in result["blanks"]}
    assert slots["claimant.name"] is True and slots["claimant.business"] is False
    assert all(type(flag) is bool for flag in slots.values())


@pytest.mark.parametrize("kind", [s.key for s in doctypes.APPEALS if "reason" in s.guide.schema])
def test_petition_guide_steps_in_order(kind):
    guide = server.get_writing_guide(kind)["guide"]
    steps = [guide.index(word) for word in ("1) 세법 MCP tax_appeal_path", "2) 세법 MCP", "verify_citations",
                                             "3) reason", "실무 관행 구조", "4) 증빙", "5) check_structure", "build_document")]
    assert steps == sorted(steps)


def test_structured_reason_order_and_citation_warning(tmp_path):
    example = server.get_writing_guide("tax_tribunal")["example_tax_tribunal"]
    example["precedents"][0].pop("number")
    example["rebuttal"] = "처분청은 서로 다른 거래라고 하나 거래일이 같습니다."
    made, section, _, md = build(tmp_path, "tax_tribunal", example)
    checked = server.check_structure(example, "tax_tribunal")
    assert made["warnings"] == checked["warnings"] and "precedents[0].number" in made["warnings"][0]
    sections = ["1. 청구 취지", "2. 처분 개요", "3. 쟁점", "4. 청구 이유", "가. 관련 법령", "나. 청구인 주장",
                "다. 관련 사례", "라. 처분청 의견에 대한 반론", "5. 결론", "증거목록"]
    for result in (md, text(section)):
        flat = re.sub(r"\s", "", result).rsplit("조세심판청구이유서", 1)[1]
        positions = [flat.index(title.replace(" ", "")) for title in sections]
        assert positions == sorted(positions)


MISSING_GROUNDS = "근거 법령(grounds)을 입력해 주세요."
MISSING_ARGUMENTS = "청구인 주장(arguments)을 입력해 주세요."


def test_structured_reason_without_precedents_keeps_only_form_warnings(tmp_path):
    kind = "tax_tribunal"
    doc = {"reason": "취소", "grounds": [{"law": "국세기본법"}], "arguments": ["주장"]}
    made, _, _, _ = build(tmp_path, kind, doc)
    expected = server.check_structure({"reason": "취소"}, kind)["warnings"]
    assert made["warnings"] == server.check_structure(doc, kind)["warnings"] == expected
    assert not any("사례" in warning or "precedents" in warning for warning in expected)


@pytest.mark.parametrize("fields,tail,warnings", [
    ({"conclusion": "결론 원고"},
     ["3. 결론", "결론 원고"], [MISSING_GROUNDS, MISSING_ARGUMENTS]),
    ({"issues": " ", "grounds": [{"law": " "}], "arguments": ["주장 원고"], "precedents": [],
      "rebuttal": "\t", "conclusion": "결론 원고"},
     ["3. 청구 이유", "  가. 청구인 주장", "    1) 주장 원고", "4. 결론", "결론 원고"],
     [MISSING_GROUNDS]),
    ({"grounds": [{"article": "제○조"}], "arguments": [], "precedents": [{"relation": "거래일 일치"}],
      "rebuttal": "반론 원고"},
     ["3. 청구 이유", "  가. 관련 법령", "    1) 제○조", "  나. 관련 사례",
      "    1) 우리 사건과의 관계: 거래일 일치", "  다. 처분청 의견에 대한 반론", "    1) 반론 원고"],
     ["사례 번호(precedents[0].number)를 입력한 뒤 verify_citations로 인용을 확인하세요.", MISSING_ARGUMENTS]),
])
def test_partial_reason_sections_and_warnings(tmp_path, fields, tail, warnings):
    kind = "local_objection"
    doc = {**server.get_writing_guide(kind)["example_" + kind], **fields}
    made, section, _, md = build(tmp_path, kind, doc)
    assert server.check_structure(doc, kind)["warnings"] == made["warnings"] == warnings

    expected = ["1. 청구 취지", doc["reason"], "2. 처분 개요", "처분청: 예시시장",
                "처분통지를 받은 날: 2026. 5. 7.", "처분 내용: 2026. 5. 취득세 120,000원", *tail]
    title = server.get_rules(doc_type=kind)["reason_title"]
    md_lines = md.split("## " + title + "\n\n")[1].splitlines()
    assert [line for line in md_lines if line] == expected
    paragraphs = [paragraph_text(p).replace("\t", " ") for p in section.findall("{*}p")]
    assert paragraphs[paragraphs.index(title) + 1:] == [line.lstrip() for line in expected]


def test_blank_structured_fields_warn_without_creating_empty_attachment(tmp_path):
    doc = {"grounds": [], "precedents": [{"summary": " "}]}
    made, section, _, md = build(tmp_path, "objection", doc)
    warnings = server.check_structure(doc, "objection")["warnings"]
    assert made["warnings"] == warnings
    assert warnings == [
        *server.check_structure({}, "objection")["warnings"],
        "사례 번호(precedents[0].number)를 입력한 뒤 verify_citations로 인용을 확인하세요.",
        MISSING_GROUNDS, MISSING_ARGUMENTS,
    ]
    assert "별지와 같음" not in text(section) and "별지와 같음" not in md
    title = server.get_rules(doc_type="objection")["reason_title"]
    assert title not in [text(p) for p in section.findall("{*}p")] and "## " + title not in md


@pytest.mark.parametrize("kind,extra,expected", [
    ("tax_tribunal", {}, ["처분청: 예시세무서장", "처분통지를 받은 날: 2026. 5. 7.",
                         "처분 내용: 2025년도 법인세 120,000원(예시)"]),
    ("local_objection", {}, ["처분청: 예시시장", "처분통지를 받은 날: 2026. 5. 7.",
                             "처분 내용: 2026. 5. 취득세 120,000원"]),
    ("pre_assessment_review", {}, ["통지관서: 예시세무서장", "통지를 받은 날: 2026. 5. 7.",
                                   "통지 내용: 법인세", "통지세액: 120,000원", "청구세액: 60,000원"]),
    ("local_pre_assessment_review", {"notified_amount": 0},
     ["통지기관: 예시시장", "통지를 받은 날: 2026. 5. 7.", "통지 내용: 취득세 120,000원",
      "통지세액: 0원", "청구세액: 60,000원"]),
])
def test_reason_disposition_by_form(tmp_path, kind, extra, expected):
    example = server.get_writing_guide(kind)["example_" + kind]
    _, section, _, md = build(tmp_path, kind, {**example, "conclusion": example["reason"], **extra})
    next_heading = "쟁점" if "issues" in example else "결론"
    paragraphs = [paragraph_text(p) for p in section.findall("{*}p")]
    assert paragraphs[paragraphs.index("2.\t처분 개요") + 1:paragraphs.index("3.\t" + next_heading)] == expected
    facts = md.split("2. 처분 개요\n", 1)[1].split("3. " + next_heading, 1)[0]
    assert [line for line in facts.splitlines() if line] == expected


@pytest.mark.parametrize("kind,doc,expected", [
    ("review_request", {"disposition": {"year": "2025년도", "period": "1", "text": "통지서 기재 내용"}},
     ["처분 내용: 2025년도 1기분 — 통지서 기재 내용"]),
    ("pre_assessment_review_nts", {"disposition": {"period": "상반기"}, "claim_amount": "검토 중"},
     ["과세기간: 상반기", "청구세액: 검토 중"]),
    ("local_pre_assessment_review", {}, []),
])
def test_reason_prints_only_supplied_facts(tmp_path, kind, doc, expected):
    _, section, _, _ = build(tmp_path, kind, {**doc, "issues": "쟁점 원고"})
    paragraphs = [text(p) for p in section.findall("{*}p")]
    start = paragraphs.index(server.get_rules(doc_type=kind)["reason_title"]) + 1
    headings_and_facts = ["1.처분 개요", *expected, "2.쟁점"] if expected else ["쟁점"]
    assert paragraphs[start:] == [*headings_and_facts, "쟁점 원고"]


def test_reason_item_order_and_indents(tmp_path):
    doc = {
        "grounds": [{"law": "예시 법률", "article": "제○조"}, {"law": "예시 시행령"}],
        "arguments": ["1.5%를 적용했습니다.", "거래일이 같습니다."],
        "precedents": [
            {"type": "심판례", "number": "예시 번호", "date": "2026-01-07", "summary": "첫 요지", "relation": "거래일 일치"},
            {"type": "판례", "number": "예시 사건", "date": "20260210", "summary": "둘째 요지"},
        ],
        "rebuttal": "거래명세서로 확인했습니다.",
    }
    _, section, header, md = build(tmp_path, "tax_tribunal", doc)
    expected = [
        "  가. 관련 법령", "    1) 예시 법률 제○조", "    2) 예시 시행령",
        "  나. 청구인 주장", "    1) 1.5%를 적용했습니다.", "    2) 거래일이 같습니다.",
        "  다. 관련 사례", "    1) 심판례 예시 번호(2026. 1. 7.) — 첫 요지",
        "      가) 우리 사건과의 관계: 거래일 일치", "    2) 판례 예시 사건(2026. 2. 10.) — 둘째 요지",
        "  라. 처분청 의견에 대한 반론", "    1) 거래명세서로 확인했습니다.",
    ]
    title = server.get_rules(doc_type="tax_tribunal")["reason_title"]
    assert md.split("## " + title + "\n\n")[1].splitlines() == ["청구 이유", *expected]
    paragraphs = section.findall("{*}p")
    start = next(i for i, p in enumerate(paragraphs) if text(p) == "청구 이유") + 1
    margins = {}
    for line, paragraph in zip(expected, paragraphs[start:start + len(expected)], strict=True):
        label, content = line.lstrip().split(" ", 1)
        assert paragraph_text(paragraph) == label + "\t" + content
        assert paragraph.find(".//{*}tab") is not None
        prop = header.find(f".//{{*}}paraPr[@id='{paragraph.get('paraPrIDRef')}']")
        left = int(prop.find(".//{*}margin/{*}left").get("value"))
        indent = len(line) - len(line.lstrip())
        assert margins.setdefault(indent, left) == left
    assert margins[2] < margins[4] < margins[6]


@pytest.mark.parametrize("raw,display,valid", [
    ("2026년 1월 7일", "2026. 1. 7.", True), ("2026-02-30", "2026-02-30", False),
])
def test_reason_dates_and_warnings(tmp_path, raw, display, valid):
    doc = {"notice_date": raw, "precedents": [{"number": "예시 사건", "date": raw}],
           "evidence": [{"name": "증빙", "date": raw, "purpose": "거래일 확인"}]}
    made, section, _, md = build(tmp_path, "objection", doc)
    assert made["warnings"] == server.check_structure(doc, "objection")["warnings"]
    for key in ("notice_date", "precedents[0].date", "evidence[0].date"):
        warned = any(f"({key})" in w and "실제 날짜" in w for w in made["warnings"])
        assert warned == (not valid)
    reason = md.split("## " + server.get_rules(doc_type="objection")["reason_title"])[1]
    reason_text = "\n".join(paragraph_text(p) for p in section.findall("{*}p"))
    for line in (f"처분통지를 받은 날: {display}", f"예시 사건({display})", f"증빙({display}) — 거래일 확인"):
        assert line in reason and line in reason_text


@pytest.mark.parametrize("doc,lines", [
    ({"reason": "취지 원고"}, []),
    ({"body": [{"type": "l1", "text": "대조 결과"}]}, ["대조 결과"]),
    ({"reason": "취지 원고", "body": [{"type": "l1", "text": "대조 결과"}]}, ["취지 원고", "대조 결과"]),
])
def test_freeform_reason_and_body_keep_output_and_warnings(tmp_path, doc, lines):
    made, section, _, md = build(tmp_path, "objection", doc)
    assert made["warnings"] == server.check_structure(doc, "objection")["warnings"] == [
        "청구인 성명(claimant.name) 칸을 채워 주세요.", "주소(거소) 또는 사업장 소재지(claimant.address) 칸을 채워 주세요.",
        "처분청(authority) 칸을 채워 주세요.",
        "처분통지일(notice_date) 칸을 채워 주세요.", "처분 내용(disposition) 칸을 채워 주세요.",
        "처분 세액(disposition.amount) 칸을 채워 주세요.",
    ]
    title = server.get_rules(doc_type="objection")["reason_title"]
    paragraphs = [text(p) for p in section.findall("{*}p")]
    if lines:
        assert paragraphs[paragraphs.index(title) + 1:] == lines
        assert md.split("## " + title + "\n\n")[1].splitlines() == lines
    else:
        assert title not in paragraphs and "## " + title not in md
        assert doc["reason"] in text(section.find(".//{*}tbl")) and doc["reason"] in md


def test_freeform_reason_keeps_original_body_and_evidence(tmp_path):
    doc = {"reason": "취지 원고", "body": [{"type": "l1", "text": "대조 결과"}],
           "evidence": [{"name": "증빙", "date": "2026-01-07", "purpose": "거래일 확인"}]}
    _, section, _, md = build(tmp_path, "objection", doc)
    title = server.get_rules(doc_type="objection")["reason_title"]
    paragraphs = [text(p) for p in section.findall("{*}p")]
    assert paragraphs[paragraphs.index(title) + 1:] == ["취지 원고", "대조 결과", "증거 목록", "1. 증빙 — 거래일 확인"]
    assert md.split("## " + title)[1] == "\n\n취지 원고\n대조 결과\n## 증거 목록\n\n1. 증빙 — 거래일 확인\n"


def test_new_form_choices_and_statement_recipient(tmp_path):
    guide = server.get_writing_guide("pre_assessment_review_nts")
    example = guide["example_pre_assessment_review_nts"]
    _, section, _, md = build(tmp_path, "pre_assessment_review_nts", example)
    assert text(section).count("☑") == 1 and md.count("☑") == 1
    _, section, _, md = build(tmp_path, "opinion_statement", {"recipient": "예시 심사기관"})
    assert re.search(r"예시 심사기관\s*귀하", text(section)) and "예시 심사기관" in md


@pytest.mark.parametrize("kind,role,prefix,expected", [
    ("pre_assessment_review", "세무사", "세무사", 28.9),
    ("pre_assessment_review_nts", "세무사", "세무사", 28.9),
    ("local_pre_assessment_review", "변호사", "변호사", 30.4),
])
def test_brackets_keep_source_width_with_and_without_mark(tmp_path, kind, role, prefix, expected):
    from test_appeal_forms import printed_advances
    positions = []
    for agent in ({}, {"role": role}):
        _, section, header, _ = build(tmp_path, kind, {"agent": agent})
        p = next(p for p in section.iterfind(".//{*}p")
                 if text(p).replace(" ", "").startswith(prefix + "["))
        advances = printed_advances(header, p)
        left = next(a for c, a, b in advances if c == "[")
        right = next(b for c, a, b in advances if c == "]")
        assert ("√" in text(p)) == bool(agent)
        assert right - left == pytest.approx(expected, abs=.1)
        positions.append((left, right))
    assert positions[0] == pytest.approx(positions[1])


def test_long_evidence_continues_mid_item_and_preserves_manuscript(tmp_path):
    purpose = " ".join(f"자료{n:03d}" for n in range(150))
    doc = {"evidence": [{"name": "긴 증거", "purpose": purpose}, "다음 증거"]}
    made, section, _, md = build(tmp_path, "evidence_list", doc)
    tables = section.findall("./{*}p/{*}run/{*}tbl")
    assert len(tables) > 1
    assert server.check_structure(doc, "evidence_list")["분량"] == made["분량"]
    assert made["분량"]["전체_쪽수"] == len(tables)
    for page in tables:
        assert "별지 제36호의2서식" in text(page)
    for token in purpose.split():
        assert token in text(section) and token in md
    assert "청구인 제2호증" in text(tables[-1])


def test_fixed_statement_cell_moves_long_manuscript_to_attachment(tmp_path):
    value = "거래 단가를 대조한 결과입니다. " * 120
    _, section, _, md = build(tmp_path, "opinion_statement", {"statement": value})
    front = section.find(".//{*}tbl")
    assert "별지와 같음" in text(front) and value.strip() not in text(front)
    assert value.strip() in text(section) and value.strip() in md


def test_partial_disposition_satisfies_one_required_group():
    empty = server.check_structure({}, "objection")["blanks"]
    assert {"위치": "disposition", "필수": True, "자리표시": ""} in empty
    partial = server.check_structure({"disposition": {"tax": "법인세"}}, "objection")["blanks"]
    assert [b["위치"] for b in partial if b["필수"] and b["위치"].startswith("disposition")] == ["disposition.amount"]


def test_dates_in_evidence_and_submission_header_are_checked(tmp_path):
    doc = {"evidence_header": {"date": "어제"}, "evidence": [{"name": "거래명세서", "date": "2026-02-30"}]}
    made, section, _, md = build(tmp_path, "tax_tribunal", doc)
    assert made["warnings"] == server.check_structure(doc, "tax_tribunal")["warnings"]
    for key in ("evidence_header.date", "evidence[0].date"):
        assert any(key in w and "실제 날짜" in w for w in made["warnings"])
    for raw in ("어제", "2026-02-30"):
        assert raw in text(section) and raw in md


def test_nts_review_type_preserves_individual_choices(tmp_path):
    form = server.get_rules(doc_type="pre_assessment_review_nts")
    choices = form["fields"]["review_type"]["choices"]
    selection = [choices[0], choices[-1]]
    made, section, _, md = build(tmp_path, "pre_assessment_review_nts", {"review_type": selection})
    assert made["structure"]["review_type"] == selection
    assert text(section).count("☑") == md.count("☑") == len(selection)
    with pytest.raises(ValueError, match="review_type"):
        server.check_structure({"review_type": ["임의 유형"]}, "pre_assessment_review_nts")


@pytest.mark.parametrize("kind,doc", [
    ("evidence_list", {"date": "2026-12-31", "evidence": [{"name": "명세서", "date": "20261231"}]}),
    ("pre_assessment_review", {"notice_date": "2026-12-31", "agent": {"birth_date": "2026. 12. 31."}}),
    ("local_pre_assessment_review", {"notice_date": "2026-12-31", "date": "20261231"}),
])
def test_new_form_dates_include_units_in_one_text_run(tmp_path, kind, doc):
    _, section, _, md = build(tmp_path, kind, doc)
    assert sum("2026년 12월 31일" in text(t) for t in section.iterfind(".//{*}t")) == 2
    assert md.count("2026년 12월 31일") == 2


def test_review_precedents_in_reason_guide_and_schema(tmp_path):
    kind = "review_request"
    guide = server.get_writing_guide(kind)
    choices = ["판례", "예규", "심판례", "심사례"]
    assert guide["schema"][kind]["precedents"][0]["type"].split(" | ") == choices
    assert "·".join(choices) in guide["guide"]
    numbers = ["심사-법인-2016-0035", "감심-1996-0017"]
    doc = {"precedents": [{"type": "심사례", "number": n} for n in numbers]}
    _, section, _, md = build(tmp_path, kind, doc)
    for n in numbers:
        assert f"심사례 {n}" in text(section) and f"심사례 {n}" in md
    for invalid in ("결정례", 123):
        doc["precedents"][1]["type"] = invalid
        with pytest.raises(ValueError) as error:
            server.check_structure(doc, kind)
        assert "precedents[1].type" in str(error.value)
        assert all(choice in str(error.value) for choice in choices)


@pytest.mark.parametrize("kind,amount_path", [
    ("objection", "disposition.amount"), ("review_request", "disposition.amount"),
    ("tax_tribunal", "disposition.amount"), ("local_objection", "disposition.amount"),
    ("local_tribunal", "disposition.amount"), ("pre_assessment_review", "disposition.amount"),
    ("pre_assessment_review_nts", "disposition.amount"), ("local_pre_assessment_review", "notified_amount"),
])
def test_petitions_require_address_and_amount_before_signing(kind, amount_path):
    doc = server.get_writing_guide(kind)["example_" + kind]
    doc["claimant"].pop("address")
    doc["authority"] = "○○ 기관"
    doc.pop("date")
    amount_owner = doc if amount_path == "notified_amount" else doc["disposition"]
    amount_key = amount_path.split(".")[-1]
    amount_owner.pop(amount_key)
    checked = server.check_structure(doc, kind)
    slots = {b["위치"]: b["필수"] for b in checked["blanks"]}
    assert not checked["ok"] and slots["date"] is False
    assert {path for path, required in slots.items() if required} == {"claimant.address", "authority", amount_path}
    assert all(any(f"({path})" in w for w in checked["warnings"]) for path in ("claimant.address", amount_path))
    amount_owner[amount_key] = 0
    doc["claimant"]["address"] = "예시 주소"
    if amount_path == "notified_amount":
        doc["disposition"].pop("amount")
    assert server.check_structure(doc, kind)["ok"]


@pytest.mark.parametrize("kind", ["objection", "review_request", "tax_tribunal"])
@pytest.mark.parametrize("tax", ["부가가치세 외 2건", "법인세(예시)", "기타 세목"])
def test_tax_name_free_text_not_suffixed_in_reason(tmp_path, kind, tax):
    """한글 세목 이름만 '세'를 보충한다. 설명이 섞인 값은 이유서에 그대로 쓴다."""
    _, _, _, md = build(tmp_path, kind, {"disposition": {"tax": tax}, "issues": "쟁점 원고"})
    reason = md.split("## " + server.get_rules(doc_type=kind)["reason_title"])[1]
    assert tax in reason and tax + "세" not in reason


@pytest.mark.parametrize("kind", ["objection", "review_request", "tax_tribunal", "pre_assessment_review"])
@pytest.mark.parametrize("tax", ["법인", "법인세"])
def test_tax_name_in_form_and_reason(tmp_path, kind, tax):
    doc = {"disposition": {"tax": tax}, "issues": "쟁점 원고"}
    _, section, _, md = build(tmp_path, kind, doc)
    md_front, md_reason = md.split("## " + server.get_rules(doc_type=kind)["reason_title"])
    body = "\n".join(text(p) for p in section.findall("{*}p") if p.find(".//{*}tbl") is None)
    for part in (text(section.find(".//{*}tbl")), body, md_front, md_reason):
        assert "법인세" in part and "법인세세" not in part


@pytest.mark.parametrize("kind", ["local_objection", "local_tribunal"])
@pytest.mark.parametrize("details,expected", [
    ({"month": "2026. 10.", "tax": "취득세", "amount": "120,000,000"},
     "추징(부과연월: 2026. 10., 세목: 취득세, 세액: 120,000,000원)"),
    ({"amount": "5,000원"}, "추징(세액: 5,000원)"),
    ({"amount": 0}, "추징(세액: 0원)"),
    ({}, "추징"),
    ({"tax": "취득세"}, "추징(세목: 취득세)"),
])
def test_local_disposition_labels_only_supplied_values(tmp_path, kind, details, expected):
    _, section, _, md = build(tmp_path, kind, {"disposition": {"text": "추징", **details}})
    cell = next(c for c in section.find(".//{*}tbl").iterfind(".//{*}tc") if text(c).startswith("③"))
    assert text(cell.findall("{*}subList/{*}p")[1]) == expected
    assert expected in md


def test_grounds_separate_only_supplied_summary(tmp_path):
    doc = {"grounds": [{"law": "법인세법", "article": "제52조제1항", "summary": "부당행위계산 부인"},
                      {"article": "제2조", "summary": " "}, {"summary": "요지만 기재"}]}
    _, section, _, md = build(tmp_path, "review_request", doc)
    entries = ["법인세법 제52조제1항 — 부당행위계산 부인", "제2조", "요지만 기재"]
    paragraphs = [paragraph_text(p) for p in section.findall("{*}p")]
    for i, entry in enumerate(entries, 1):
        assert f"{i})\t{entry}" in paragraphs and f"    {i}) {entry}" in md.splitlines()


@pytest.mark.parametrize("kind", ["local_objection", "local_tribunal", "local_pre_assessment_review",
                                  "local_opinion_statement", "objection", "review_request", "tax_tribunal"])
def test_first_guide_step_names_applicable_appeal_law(kind):
    guide = server.get_writing_guide(kind)["guide"]
    first = next(line for line in guide.splitlines() if line.startswith("1)"))
    if kind.startswith("local_"):
        assert "지방세기본법 제90조(이의신청)·제91조(심판청구)" in first and "국세기본법 제62조" not in guide
    else:
        assert "국세기본법 제62조·제69조 원문" in first


@pytest.mark.parametrize("kind", ["evidence_list", "tax_tribunal", "review_request", "objection",
                                  "local_objection", "local_tribunal", "local_pre_assessment_review"])
def test_inventory_guide_explains_when_it_is_required(kind):
    guide = server.get_writing_guide(kind)["guide"]
    for literal in ("국세기본법 시행규칙 제27조의2", "조세심판", "심판청구서·답변서·항변서",
                    "별지 제36호의2서식", "함께 냅니다", "심사청구·이의신청·지방세", "참고용"):
        assert literal in guide


def test_inventory_header_blanks_use_the_standalone_labels(tmp_path):
    standalone = server.get_writing_guide("evidence_list")["example_evidence_list"]
    standalone.pop("case_number")
    assert server.check_structure(standalone, "evidence_list")["ok"]
    standalone.pop("date")
    slots = {b["위치"]: b for b in server.check_structure(standalone, "evidence_list")["blanks"]}
    assert slots["case_number"]["필수"] is False and slots["date"]["필수"] is True
    labels = {"case_number": "청구번호 또는 접수번호", "date": "제출일"}
    for path, label in labels.items():
        assert slots[path]["이름표"] == label
    for header in ({}, {"date": "2026-12-27"}, {"case_number": "접수 예시"}, {"case_number": "접수 예시", "date": "2026-12-27"}):
        doc = {"evidence": ["거래명세서"], "evidence_header": header}
        checked = server.check_structure(doc, "tax_tribunal")
        made, _, _, _ = build(tmp_path, "tax_tribunal", doc)
        assert checked["blanks"] == made["blanks"]
        assert not any("evidence_header" in w for w in checked["warnings"])
        attached = [b for b in checked["blanks"] if b["위치"].startswith("evidence_header.")]
        assert attached == [{"위치": f"evidence_header.{p}", "자리표시": "", "필수": False, "이름표": label}
                            for p, label in labels.items() if p not in header]
    no_evidence = server.check_structure({"evidence": []}, "tax_tribunal")
    assert not any(b["위치"].startswith("evidence_header.") for b in no_evidence["blanks"])
    for kind, doc, path in [("evidence_list", {"case_number": "접수 ○○"}, "case_number"),
                            ("tax_tribunal", {"evidence": ["명세서"], "evidence_header": {"case_number": "접수 ○○"}},
                             "evidence_header.case_number")]:
        blanks = server.check_structure(doc, kind)["blanks"]
        assert {"위치": path, "자리표시": "○○", "필수": False, "이름표": labels["case_number"]} in blanks


def test_review_evidence_heading_stays_with_first_item(tmp_path):
    _, section, header, _ = build(tmp_path, "review_request", {"evidence": ["거래명세서"]})
    paragraphs = section.findall("{*}p")
    i = next(i for i, p in enumerate(paragraphs) if text(p) == "증거 목록")
    prop = header.find(f".//{{*}}paraPr[@id='{paragraphs[i].get('paraPrIDRef')}']")
    assert prop.find(".//{*}breakSetting").get("keepWithNext") == "1"
    assert text(paragraphs[i + 1]) == "1. 거래명세서"


@pytest.mark.parametrize("kind", ["evidence_list", "tax_tribunal", "review_request"])
def test_evidence_row_blanks_follow_printed_columns(tmp_path, kind):
    doc = {"evidence": ["거래명세서", {"name": "원장", "date": "2026-05-06", "author": "  "},
                        {"name": "확인서", "date": "", "author": "거래처"},
                        {"name": "내역서", "date": "2026-06-01", "author": "거래처"}]}
    checked = server.check_structure(doc, kind)
    made, _, _, _ = build(tmp_path, kind, doc)
    assert checked["blanks"] == made["blanks"]
    rows = [b for b in checked["blanks"] if b["위치"].startswith("evidence[")]
    expected = [] if kind == "review_request" else [
        ("evidence[0].date", "작성일"), ("evidence[0].author", "작성자"),
        ("evidence[1].author", "작성자"), ("evidence[2].date", "작성일"),
    ]
    assert rows == [{"위치": path, "이름표": label, "자리표시": "", "필수": False} for path, label in expected]


@pytest.mark.parametrize("kind", [spec.key for spec in doctypes.APPEALS])
def test_form_only_page_count(tmp_path, kind):
    made, _, _, _ = build(tmp_path, kind, {})
    checked = server.check_structure({}, kind)
    assert checked["분량"] == made["분량"]
    assert made["분량"]["전체_쪽수"] == len(server.get_rules(doc_type=kind)["pages"])


@pytest.mark.parametrize("repeats,reason_pages", [(1, 1), (100, 2)])
def test_numbered_reason_page_count_without_writing(tmp_path, monkeypatch, repeats, reason_pages):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    doc = {"body": [{"type": "l1", "text": "청구 이유", "body": [
        {"type": "l2", "text": "거래 내역을 대조했습니다. " * repeats},
    ]}]}
    checked = server.check_structure(doc, "review_request", target_pages=1)
    assert list(tmp_path.iterdir()) == []
    made, _, _, _ = build(tmp_path, "review_request", doc)
    assert checked["분량"] == made["분량"]
    assert made["분량"]["전체_쪽수"] == len(server.get_rules(doc_type="review_request")["pages"]) + reason_pages


@pytest.mark.parametrize("extra_row", [False, True])
def test_attached_inventory_page_boundary(tmp_path, extra_row):
    grid = server.get_rules(doc_type="evidence_list")["evidence_grid"]
    rows = grid["end_row"] - grid["first_row"]
    doc = {"reason": "취소를 구합니다.", "evidence": ["원장"] * (rows + int(extra_row))}
    checked = server.check_structure(doc, "tax_tribunal")
    made, _, _, _ = build(tmp_path, "tax_tribunal", doc)
    assert checked["분량"] == made["분량"]
    form_pages = len(server.get_rules(doc_type="tax_tribunal")["pages"])
    inventory_pages = 2 if extra_row else 1
    assert made["분량"]["전체_쪽수"] == form_pages + 1 + inventory_pages
