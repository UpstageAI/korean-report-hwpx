from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document, check_structure, get_writing_guide


NS = {"p": "http://www.hancom.co.kr/hwpml/2011/paragraph",
      "h": "http://www.hancom.co.kr/hwpml/2011/head"}


def _xml(path):
    with ZipFile(path) as archive:
        return tuple(ET.fromstring(archive.read(f"Contents/{name}.xml"))
                     for name in ("header", "section0"))


def _style(header, run):
    cid = run.get("charPrIDRef")
    char = header.find(f'.//h:charPr[@id="{cid}"]', NS)
    font_id = char.find("h:fontRef", NS).get("hangul")
    font = header.find(f'.//h:fontface[@lang="HANGUL"]/h:font[@id="{font_id}"]', NS)
    return char, font.get("face")


def _run(section, text):
    return next(run for run in section.findall(".//p:run", NS)
                if run.findtext("p:t", namespaces=NS) == text)


def test_annex4_form_xml(tmp_path):
    table = {"type": "table", "head": True, "rows": [["성명", "신청일"], ["", ""]]}
    doc = {"title": "신청서", "pages": [
        {"body": [{"type": "p", "text": "신청 내용(선택)"}, table, table]},
        {"body": [{"type": "p", "text": "작성 방법"}]},
    ]}
    assert get_writing_guide("annex4")["example_annex4"]["pages"]
    assert check_structure(doc, "annex4")["ok"]
    result = build_document(doc, "법정 서식(별표 4)", out_path=str(tmp_path / "form.hwpx"))
    assert result["doc_type"] == "annex4"
    assert result["structure"] == doc
    header, section = _xml(result["hwpx"])
    page = section.find(".//p:pagePr", NS)
    assert (page.get("width"), page.get("height")) == ("59528", "84189")
    margins = page.find("p:margin", NS)
    assert [margins.get(side) for side in ("top", "left", "right", "bottom")] == [
        "5669", "5669", "5669", "2835",
    ]
    for text, name, pt, bold in [
        ("신청서", "견고딕", 1600, True), ("신청 내용", "돋움", 1000, False),
        ("(선택)", "돋움", 900, False), ("성명", "돋움", 1000, False),
    ]:
        char, face = _style(header, _run(section, text))
        assert (face, int(char.get("height")), char.find("h:bold", NS) is not None) == (name, pt, bold)
        assert set(char.find("h:ratio", NS).attrib.values()) == {"97"}
        assert set(char.find("h:spacing", NS).attrib.values()) == {"-7"}
    for number in (1, 2):
        para = next(p for p in section.findall("p:p", NS)
                    if p.findtext("p:run/p:t", namespaces=NS) == f"(2쪽 중 {number}쪽)")
        assert para.get("pageBreak") == str(number - 1)
        pid = para.get("paraPrIDRef")
        align = header.find(f'.//h:paraPr[@id="{pid}"]/h:align', NS)
        assert align.get("horizontal") == "RIGHT"
    assert section.find(".//p:tbl/p:outMargin", NS).get("bottom") == "283"
    for cell in section.findall(".//p:tc", NS):
        assert cell.find("p:cellSz", NS).get("height") == "2409"
        addr = cell.find("p:cellAddr", NS)
        bf = cell.get("borderFillIDRef")
        rules = header.find(f'.//h:borderFill[@id="{bf}"]', NS)
        left = addr.get("colAddr") == "0"
        top = addr.get("rowAddr") == "0"
        assert rules.find("h:leftBorder" if left else "h:rightBorder", NS).get("type") == "NONE"
        for side, color in [("right" if left else "left", "#808080"),
                            ("top" if top else "bottom", "#000000"),
                            ("bottom" if top else "top", "#808080")]:
            border = rules.find(f"h:{side}Border", NS)
            assert (border.get("type"), border.get("width"), border.get("color")) == (
                "SOLID", "0.12 mm", color,
            )


def test_annex4_single_page_and_invalid_rows(tmp_path):
    doc = get_writing_guide("annex4")["example_annex4"]
    result = build_document(doc, "annex4", out_path=str(tmp_path / "single.hwpx"))
    _, section = _xml(result["hwpx"])
    assert not result["warnings"]
    assert [p.get("pageBreak") for p in section.findall("p:p", NS)] == ["0", "0"]
    assert not any("쪽 중" in text for text in section.itertext())
    doc["pages"][0]["body"][0]["rows"].append(["열 부족"])
    with pytest.raises(ValueError, match="열 수"):
        check_structure(doc, "annex4")


def test_standard_report_styles_are_preserved(tmp_path):
    doc = {"title": "기준 보고서", "body": [{"type": "p", "text": "본문 확인"}]}
    result = build_document(doc, "report", out_path=str(tmp_path / "report.hwpx"))
    header, section = _xml(result["hwpx"])
    margins = section.find(".//p:pagePr/p:margin", NS)
    assert [margins.get(side) for side in ("top", "left", "right", "bottom")] == [
        "4252", "5669", "5669", "4252",
    ]
    char, face = _style(header, _run(section, "본문 확인"))
    assert (face, char.get("height")) == ("휴먼명조", "1500")
    assert char.find("h:ratio", NS).get("hangul") == "100"
    assert char.find("h:spacing", NS).get("hangul") == "0"
