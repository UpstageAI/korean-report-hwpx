from xml.etree import ElementTree as ET

import pytest

from korean_report_hwpx.engine import blank, pages, report


PAGE = 'width="52000" height="18000"'
MARGIN = 'header="400" footer="600" left="1200" right="1800" top="2000" bottom="3000"'
DOC = {"title": "기관 서식", "date": "2026. 12. 4.", "body": [{"type": "p", "text": "본문"}]}
ZERO = {"본문_쪽수": 0, "마지막쪽_채움": 0.0, "본문_줄수": 0, "전체_쪽수": 0}


def section_xml(page=PAGE, margin=MARGIN):
    controls = f'<hp:secPr><hp:pagePr {page}><hp:margin {margin}/></hp:pagePr></hp:secPr>'
    paragraph = '<hp:p><hp:run><hp:t>기관 서식 본문</hp:t></hp:run></hp:p>'
    return blank.section_xml([paragraph.replace("<hp:run>", "<hp:run>" + controls, 1)] + [paragraph] * 7)


@pytest.mark.parametrize(("page", "margin"), [
    ('height="18000" width="52000"', MARGIN),
    (PAGE, 'bottom="3000" left="1200" header="400" right="1800" top="2000" footer="600"'),
    ('height="18000" landscape="WIDELY" width="52000"',
     'bottom="3000" left="1200" gutter="0" header="400" right="1800" top="2000" footer="600"'),
])
def test_attribute_order_keeps_body_area_and_estimate(page, margin):
    original = section_xml()
    reordered = section_xml(page, margin)
    expected = pages.estimate(DOC, xml=("", original))
    assert expected["본문_쪽수"] == expected["전체_쪽수"] == 2
    assert pages.estimate(DOC, xml=("", reordered)) == expected
    for section in (original, reordered):
        assert pages._page_body_metrics(pages._parse_page_pr(ET.fromstring(section))) == (12000, 49000)


@pytest.mark.parametrize(("page", "margin"), [
    ('width="52000"', MARGIN),
    (PAGE, MARGIN.replace('footer="600"', '')),
    (PAGE, MARGIN.replace('top="2000"', 'top=""')),
    (PAGE, MARGIN.replace('left="1200"', 'left="-1"')),
    (PAGE, MARGIN.replace('top="2000"', 'top="20000"')),
])
def test_unusable_metrics_keep_zero_estimate(page, margin):
    assert pages.estimate(DOC, xml=("", section_xml(page, margin))) == ZERO


def test_malformed_section_keeps_error_contract():
    assert pages.estimate(DOC, xml=("", "")) == ZERO
    with pytest.raises(ET.ParseError):
        pages.estimate(DOC, xml=("", section_xml() + "<"))


def test_generated_report_matches_default_estimate():
    generated = report.ReportComposer("").render(DOC)
    expected = pages.estimate(DOC)
    assert expected["본문_쪽수"] == expected["전체_쪽수"] == 1
    assert pages.estimate(DOC, xml=(generated.header, generated.section)) == expected
