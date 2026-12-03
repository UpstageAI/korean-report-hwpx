"""회의록 HWPX의 표와 자리표시를 본문 XML에서 확인한다."""

import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from korean_report_hwpx import server


NS = {"hp": "http://www.hancom.co.kr/hwpml/2011/paragraph"}


def _section(output):
    with ZipFile(output["hwpx"]) as archive:
        return ET.fromstring(archive.read("Contents/section0.xml"))


def _tables(section):
    tables = []
    for table in section.findall(".//hp:tbl", NS):
        rows = [
            ["".join(node.text or "" for node in cell.findall(".//hp:t", NS))
             for cell in row.findall("hp:tc", NS)]
            for row in table.findall("hp:tr", NS)
        ]
        assert int(table.attrib["rowCnt"]) == len(rows)
        tables.append(rows)
    return tables


def test_minutes_tables(tmp_path):
    guide = server.get_writing_guide("회의록")
    assert "minutes" in guide["schema"]
    structure = guide["example_minutes"]
    structure["attendees"].append({"name": "박하나", "signature": "임의 서명"})
    structure["agenda"].append({"topic": "회의실 변경", "summary": "작은 회의실을 검토함.",
                               "resolution": "보류", "remarks": "재논의"})
    output = server.build_document(json.dumps(structure), doc_type="회의록",
                                   out_path=str(tmp_path / "minutes.hwpx"), export_markdown=True)
    assert output["doc_type"] == "minutes"
    section = _section(output)
    header, decisions, signatures = _tables(section)
    assert header == [
        ["항목", "내용"], ["회의명", "정기 운영위원회"], ["일시", "2026. 12. 3. 14:00"],
        ["장소", "본관 회의실"], ["참석자", "이바다, 박하나"],
    ]
    assert decisions == [
        ["안건", "의결 결과", "비고"], ["다음 회의 일정", "원안 가결", "○○○"],
        ["회의실 변경", "보류", "재논의"],
    ]
    assert signatures == [
        ["소속", "직위", "성명", "서명"], ["운영위원회", "위원장", "이바다", ""],
        ["○○○", "○○○", "박하나", ""],
    ]
    texts = [node.text for node in section.findall(".//hp:t", NS)]
    assert texts.index("1. 다음 회의 일정") < texts.index("위원장이 1월 개최를 제안함.")
    assert texts.index("2. 회의실 변경") < texts.index("작은 회의실을 검토함.")
    assert texts.index("의결란") < texts.index("작성자  김하늘") < texts.index("참석자 서명부")
    assert "임의 서명" not in texts


def test_empty_minutes_placeholders(tmp_path):
    output = server.build_document({}, doc_type="minutes", out_path=str(tmp_path / "empty.hwpx"))
    section = _section(output)
    header, decisions, signatures = _tables(section)
    assert header[1:] == [[label, "○○○"] for label in ("회의명", "일시", "장소", "참석자")]
    assert decisions == [["안건", "의결 결과", "비고"], ["○○○", "○○○", "○○○"]]
    assert signatures == [["소속", "직위", "성명", "서명"], ["○○○", "○○○", "○○○", ""]]
    texts = [node.text for node in section.findall(".//hp:t", NS)]
    assert "○○○" in texts and "작성자  ○○○" in texts
    assert output["blanks"] == server.check_structure({}, doc_type="minutes")["blanks"]


def test_explicit_empty_minutes_lists(tmp_path):
    structure = {**server.get_writing_guide("minutes")["example_minutes"],
                 "attendees": [], "agenda": []}
    output = server.build_document(structure, doc_type="minutes",
                                   out_path=str(tmp_path / "empty-lists.hwpx"), export_markdown=True)
    checked = server.check_structure(structure, doc_type="minutes")
    assert checked["blanks"] == output["blanks"] == []
    for key in ("attendees", "agenda"):
        assert output["structure"][key] == []
    section = _section(output)
    header, decisions, signatures = _tables(section)
    assert header[-1] == ["참석자", ""]
    assert decisions == [["안건", "의결 결과", "비고"]]
    assert signatures == [["소속", "직위", "성명", "서명"]]
    assert not any("○○○" in (node.text or "") for node in section.findall(".//hp:t", NS))
    assert "○○○" not in Path(output["md"]).read_text(encoding="utf-8")
