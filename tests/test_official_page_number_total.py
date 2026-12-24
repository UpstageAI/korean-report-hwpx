"""중요 문서 쪽번호 '전체 쪽수-일련번호' — 영 제19조, 시행규칙 제18조제1호."""
import copy
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL


def _section(tmp_path, civil=False, **extra):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc.update(extra)
    path = tmp_path / "out.hwpx"
    (official.compose_civil_reply if civil else official.compose)("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode("utf-8")
    ET.fromstring(xml)      # 올바른 XML
    return xml


@pytest.mark.parametrize("extra", [{}, {"page_number_format": "serial"}, {"page_number_format": ""}])
def test_default_is_serial_number_at_bottom_center(tmp_path, extra):
    xml = _section(tmp_path, **extra)
    assert xml.count('<hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT"') == 1
    assert "<hp:footer" not in xml and "TOTAL_PAGE" not in xml


@pytest.mark.parametrize("civil", [False, True])
def test_total_format_writes_total_dash_serial(tmp_path, civil):
    xml = _section(tmp_path, civil=civil, page_number_format="total")
    assert "<hp:pageNum" not in xml                         # 번호가 두 번 찍히지 않게
    footer = re.search(r"<hp:footer\b.*?</hp:footer>", xml, re.S).group(0)
    assert xml.count("<hp:footer") == 1 and 'applyPageType="BOTH"' in footer
    order = re.findall(r'numType="(\w+)"|<hp:t>([^<]*)</hp:t>', footer)
    assert [a or b for a, b in order] == ["TOTAL_PAGE", "-", "PAGE"]      # 전체 쪽수-일련번호
    # 쪽 아래 가운데
    para = re.search(r'paraPrIDRef="(\d+)"', footer).group(1)
    with zipfile.ZipFile(tmp_path / "out.hwpx") as z:
        header = z.read("Contents/header.xml").decode("utf-8")
    para_pr = re.search(rf'<hh:paraPr id="{para}".*?</hh:paraPr>', header, re.S).group(0)
    assert 'horizontal="CENTER"' in para_pr
    # 꼬리말은 구역 정의 바로 뒤, 첫 문단 안에 있다.
    assert xml.index("</hp:secPr>") < xml.index("<hp:footer") < xml.index("</hp:p>")


def test_validation_and_guide():
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["page_number_format"] = "4-1"
    with pytest.raises(ValueError, match="제18조"):
        server._validate_official(doc)
    doc["page_number_format"] = "total"
    server._validate_official(doc)
    assert "page_number_format" in server.OFFICIAL_RULES and "제18조제1호" in server.OFFICIAL_RULES
