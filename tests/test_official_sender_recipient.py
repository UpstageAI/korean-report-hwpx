"""결문 발신 명의와 수신자란의 높이를 생성된 HWPX에서 검증한다."""
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine.official import OfficialComposer

SENDER = "가상시장"
RECIPIENTS = ["가상교육지원청장", "가상도서관장"]
MANY = [f"가상시 제{i} 공공시설관리사업소장" for i in range(1, 13)]
BODY = [{"type": "l1", "text": "시설 점검 계획을 안내합니다."}]
BASE = {"org": "가상시", "sender": SENDER, "to": "수신자 참조", "title": "시설 점검 안내",
        "body": BODY, "recipients": RECIPIENTS}
DOCUMENTS = {
    "붙임": dict(BASE, attachments=["시설 점검 계획 1부."]),
    "표끝": dict(BASE, body=BODY + [{"type": "table", "rows": [["구분", "일정"], ["점검", "12월"]]}]),
    "복수수신": dict(BASE, recipients=MANY),
    "수신자없음": dict(BASE, to="내부결재", recipients=[]),
}
NS = dict(p="http://www.hancom.co.kr/hwpml/2011/paragraph",
          h="http://www.hancom.co.kr/hwpml/2011/head",
          c="http://www.hancom.co.kr/hwpml/2011/core")


@pytest.fixture
def build(tmp_path):
    def generate(name):
        doc = DOCUMENTS[name]
        path = tmp_path / f"{name}.hwpx"
        OfficialComposer(doc["org"], doc).build(path)
        with ZipFile(path) as z:
            return {n: z.read(n) for n in ("Contents/section0.xml", "Contents/header.xml")}
    return generate


def closing(package):
    section = ET.fromstring(package["Contents/section0.xml"])
    header = ET.fromstring(package["Contents/header.xml"])
    for table in section.findall(".//p:tbl", NS):
        cell = table.find("p:tr/p:tc", NS)
        if cell is not None and cell.findtext("p:subList/p:p/p:run/p:t", namespaces=NS) == SENDER:
            return table, cell, header
    raise AssertionError("발신명의 셀이 없습니다")



def _paragraph_heights(cell, head, line_counts):
    paragraphs = cell.findall("p:subList/p:p", NS)
    assert len(paragraphs) == len(line_counts)
    for paragraph, lines in zip(paragraphs, line_counts):
        run = paragraph.find("p:run", NS)
        char_id = run.get("charPrIDRef")
        para_id = paragraph.get("paraPrIDRef")
        char = head.find(f".//h:charPr[@id='{char_id}']", NS)
        props = head.find(f".//h:paraPr[@id='{para_id}']", NS)
        heights = []
        for branch in ("case", "default"):
            style = props.find(f"p:switch/p:{branch}", NS)
            spacing = int(style.find("h:lineSpacing", NS).get("value"))
            margins = sum(int(style.find(f"h:margin/c:{tag}", NS).get("value"))
                          for tag in ("prev", "next"))
            heights.append(lines * int(char.get("height")) * spacing // 100 + margins)
        yield tuple(heights)


def _cell_height(cell):
    return int(cell.find("p:cellSz", NS).get("height"))


@pytest.mark.parametrize(("name", "lines"), [("붙임", 1), ("표끝", 1), ("복수수신", 8)])
def test_sender_cell_fits_both_paragraphs(build, name, lines):
    table, cell, head = closing(build(name))
    texts = [p.findtext("p:run/p:t", namespaces=NS) for p in cell.findall("p:subList/p:p", NS)]
    assert texts == [SENDER, f"수신자  {', '.join(DOCUMENTS[name]['recipients'])}"]
    totals = [sum(branch) for branch in zip(*_paragraph_heights(cell, head, (1, lines)))]
    assert _cell_height(cell) >= max(totals)
    row_heights = [max(map(_cell_height, row.findall("p:tc", NS))) for row in table.findall("p:tr", NS)]
    assert int(table.find("p:sz", NS).get("height")) == sum(row_heights)


def test_sender_only_cell_leaves_space_below_the_name(build):
    _, cell, head = closing(build("수신자없음"))
    assert _cell_height(cell) == 4800
    assert cell.find("p:cellMargin", NS).attrib == dict(left="0", right="0", top="0", bottom="0")
    assert list(_paragraph_heights(cell, head, (1,))) == [(4800, 7800)]
    paragraph = cell.find("p:subList/p:p", NS)
    para_id = paragraph.get("paraPrIDRef")
    assert head.find(f".//h:paraPr[@id='{para_id}']/h:align", NS).get("horizontal") == "CENTER"


def test_sender_cell_grows_by_each_additional_recipient_line(build):
    _, short, _ = closing(build("붙임"))
    _, long, head = closing(build("복수수신"))
    _, recipient_line = _paragraph_heights(long, head, (1, 1))
    assert _cell_height(long) - _cell_height(short) == 7 * recipient_line[0]
