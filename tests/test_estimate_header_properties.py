import pytest

from korean_report_hwpx.engine import blank, pages


DOC = {"body": [{"type": "p", "text": "본문"}] * 4}
ORDERED = 'id="7" height="2400" textColor="#000000"'
REORDERED = 'height="2400" textColor="#000000" id="7"'


def header_xml(attrs):
    return (f'<hh:head xmlns:hh="{pages.NS["hh"]}">'
            f'<hh:charPr {attrs}><hh:bold/></hh:charPr></hh:head>')


def section_xml():
    page = ('<hp:secPr><hp:pagePr width="52000" height="18000">'
            '<hp:margin header="400" footer="600" left="1200" right="1800" '
            'top="2000" bottom="3000"/></hp:pagePr></hp:secPr>')
    paragraphs = []
    for index, item in enumerate(DOC["body"]):
        controls = page if index == 0 else ""
        paragraphs.append(f'<hp:p><hp:run charPrIDRef="7">{controls}'
                          f'<hp:t>{item["text"]}</hp:t></hp:run></hp:p>')
    return blank.section_xml(paragraphs)


def test_char_properties_keep_nondefault_height_after_reordering():
    expected = {7: {"height": 2400, "font_face": "바탕", "spacing": 0, "ratio": 100, "bold": True}}
    assert pages._parse_charPr(header_xml(ORDERED)) == expected
    assert pages._parse_charPr(header_xml(REORDERED)) == expected


def test_estimate_keeps_pagination_after_reordering():
    section = section_xml()
    original = pages.estimate(DOC, xml=(header_xml(ORDERED), section))
    assert original == {"본문_쪽수": 2, "마지막쪽_채움": 0.32, "본문_줄수": 4, "전체_쪽수": 2}
    assert pages.estimate(DOC, xml=(header_xml(REORDERED), section)) == original


@pytest.mark.parametrize("attrs", ['id="7"', 'height="2400"', 'id="7" height="invalid"'])
def test_unusable_char_properties_keep_default_estimate(attrs):
    header = header_xml(attrs)
    assert pages._parse_charPr(header) == {}
    assert pages.estimate(DOC, xml=(header, section_xml())) == {
        "본문_쪽수": 1, "마지막쪽_채움": 0.8, "본문_줄수": 4, "전체_쪽수": 1,
    }
