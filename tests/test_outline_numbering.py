"""본문 개요 번호는 HWPX 문단 모양과 구역 번호 정의를 함께 사용한다."""
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine.report import _simplify_numbers
from korean_report_hwpx.server import build_document
from sample_official import SAMPLE_OFFICIAL

NS = {
    "hh": "http://www.hancom.co.kr/hwpml/2011/head",
    "hp": "http://www.hancom.co.kr/hwpml/2011/paragraph",
}


@pytest.mark.parametrize("doc_type,outline,expected", [
    ("official", False, ["사업 추진 안내", "가. 세부 일정"]),
    ("official", True, ["사업 추진 안내", "가. 세부 일정"]),
    ("report", False, ["사업 추진 안내", "세부 일정"]),
    ("report", True, ["1. 사업 추진 안내", "가. 세부 일정"]),
])
def test_markdown_single_top_numbering(tmp_path, doc_type, outline, expected):
    doc = {
        **(SAMPLE_OFFICIAL if doc_type == "official" else {"date": "2026. 12. 3."}),
        "title": "상위 항목 번호 확인",
        "outline_numbering": outline,
        "body": [{"type": "l1", "text": "사업 추진 안내"}, {"type": "l2", "text": "세부 일정"}],
    }
    result = build_document(doc, doc_type=doc_type, export_markdown=True, out_path=str(tmp_path))
    lines = Path(result["md"]).read_text("utf-8").splitlines()
    assert [line.strip() for line in lines if line.endswith(("사업 추진 안내", "세부 일정"))] == expected


@pytest.mark.parametrize("doc_type,style", [("report", "simplified"), ("report", "standard"), ("official", "standard")])
def test_body_outline_follows_paragraph_edits(tmp_path, doc_type, style):
    def outline_of(items):
        doc = {
            **(SAMPLE_OFFICIAL if doc_type == "official" else {"date": "2026. 12. 3."}),
            "title": "개요 번호 확인",
            "outline_numbering": True,
            "body": [{"type": f"l{level}", "text": name} for level, name in items],
        }
        result = build_document(doc, doc_type=doc_type, style=style, out_path=str(tmp_path / doc_type))
        with ZipFile(result["hwpx"]) as archive:
            section = ET.fromstring(archive.read("Contents/section0.xml"))
            header = ET.fromstring(archive.read("Contents/header.xml"))
        section_id = section.find(".//hp:secPr", NS).get("outlineShapeIDRef")
        properties = {pr.get("id"): pr.find("hh:heading", NS)
                      for pr in header.findall(".//hh:paraPr", NS)}
        names = {name for _, name in items}
        paragraphs = []
        for paragraph in section.findall("hp:p", NS):
            value = "".join(t for node in paragraph.findall("hp:run/hp:t", NS) for t in node.itertext())
            name = next((name for name in names if value.endswith(name)), None)
            if name:
                heading = properties[paragraph.get("paraPrIDRef")]
                paragraphs.append((value, heading.get("type"), int(heading.get("level"))))
        assert paragraphs == [(name, "OUTLINE", level - 1) for level, name in items]

        numbering = header.find(f".//hh:numbering[@id='{section_id}']", NS)
        assert numbering is not None
        heads = {int(head.get("level")): head for head in numbering.findall("hh:paraHead", NS)}
        assert [(heads[i].get("numFormat"), heads[i].text) for i in range(1, 7)] == [
            ("DIGIT", "^1."), ("HANGUL_SYLLABLE", "^2."),
            ("DIGIT", "^3)"), ("HANGUL_SYLLABLE", "^4)"),
            ("DIGIT", "(^5)"), ("HANGUL_SYLLABLE", "(^6)"),
        ]
        # XML의 수준, 시작값 및 번호 서식으로 항목 순번을 계산한다.
        initial = [int(heads[i].get("start")) - 1 for i in range(1, len(heads) + 1)]
        counters = initial.copy()
        labels = []
        for _, _, level in paragraphs:
            counters[level] += 1
            counters[level + 1:] = initial[level + 1:]
            head = heads[level + 1]
            number = counters[level]
            token = "가나다"[number - 1] if head.get("numFormat") == "HANGUL_SYLLABLE" else str(number)
            labels.append(head.text.replace(f"^{level + 1}", token))
        return labels

    items = [
        (1, "첫 항목"), (2, "하위 항목"), (3, "세부 내용"),
        (4, "실행 방법"), (5, "세부 절차"), (6, "확인 사항"), (1, "마지막 항목"),
    ]
    assert outline_of(items) == ["1.", "가.", "1)", "가)", "(1)", "(가)", "2."]
    inserted = [(2, "추가 내용")]
    assert outline_of(items[:2] + inserted + items[2:]) == ["1.", "가.", "나.", "1)", "가)", "(1)", "(가)", "2."]
    assert outline_of(items[:2] + inserted + [(1, "추가 상위 항목"), items[-1]]) == [
        "1.", "가.", "나.", "2.", "3.",
    ]
    assert outline_of(items[:2] + [items[-1]]) == ["1.", "가.", "2."]
    assert outline_of(items[:2] + [(2, "세부 내용"), items[-1]]) == ["1.", "가.", "나.", "2."]


@pytest.mark.parametrize("style", ["simplified", "standard"])
def test_report_appendix_outline(tmp_path, style):
    items = ["붙임 항목", "세부 일정", "세부 내용", "실행 방법", "세부 절차", "확인 사항"]
    appendix_body = [{"type": f"l{level}", "text": text} for level, text in enumerate(items, 1)]
    doc = {
        "title": "부록 개요 번호 확인",
        "outline_numbering": True,
        "body": [{"type": "l1", "text": "본문 항목"}],
        "appendix": [{"title": "붙임 1", "heading": "추가 자료", "body": appendix_body}],
    }
    if style == "simplified":
        assert _simplify_numbers(doc, outline=True)["appendix"][0]["body"] == appendix_body
    result = build_document(doc, style=style, export_markdown=True, out_path=str(tmp_path))
    assert not any("알 수 없는 type" in warning for warning in result.get("warnings", []))
    with ZipFile(result["hwpx"]) as archive:
        section = ET.fromstring(archive.read("Contents/section0.xml"))
        header = ET.fromstring(archive.read("Contents/header.xml"))
    headings = {p.get("id"): p.find("hh:heading", NS) for p in header.findall(".//hh:paraPr", NS)}
    actual = []
    for paragraph in section.findall("hp:p", NS):
        heading = headings[paragraph.get("paraPrIDRef")]
        if heading is not None and heading.get("type") == "OUTLINE":
            value = "".join(t for node in paragraph.findall("hp:run/hp:t", NS) for t in node.itertext())
            actual.append((value, int(heading.get("level"))))
    assert actual == [("본문 항목", 0)] + list(zip(items, range(6)))

    markdown = Path(result["md"]).read_text("utf-8")
    for prefix, item in zip(["2.", "가.", "1)", "가)", "(1)", "(가)"], items):
        assert f"{prefix} {item}" in markdown
