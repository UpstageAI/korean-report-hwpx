from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document
from sample_official import SAMPLE_INTERNAL


@pytest.mark.parametrize(
    ("first_reviewer_name", "first_reviewer_cell"),
    [("", "팀장"), ("검토서명가", "팀장  검토서명가")],
    ids=["empty-reviewer", "all-signed"],
)
def test_internal_draft_closing_round_trip(tmp_path, first_reviewer_name, first_reviewer_cell):
    doc = {
        **SAMPLE_INTERNAL,
        "sender": "가상기관장",
        "approval": {
            "drafter": {"title": "주무관", "name": "기안서명"},
            "reviewers": [
                {"title": "팀장", "name": first_reviewer_name},
                {"title": "과장", "name": "검토서명나"},
            ],
            "approver": {"title": "국장", "name": "결재서명"},
        },
    }
    result = build_document(doc, doc_type="official", out_path=str(tmp_path / "기안.hwpx"))
    with ZipFile(result["hwpx"]) as package:
        section = ET.fromstring(package.read("Contents/section0.xml"))

    paragraphs = section.findall("{*}p")
    body_end = next(i for i, p in enumerate(paragraphs) if "".join(p.itertext()).endswith("끝."))
    [closing] = [table for p in paragraphs[body_end + 1:] for table in p.findall("{*}run/{*}tbl")]
    rows = closing.findall("{*}tr")
    [sender_cell] = rows[0].findall("{*}tc")
    assert "".join(sender_cell.itertext()) == doc["sender"]
    assert sender_cell.find("{*}cellAddr").attrib == {"rowAddr": "0", "colAddr": "0"}
    assert "".join(section.itertext()).count(doc["sender"]) == 1

    # 별지 제1호서식은 발신명의와 구분선 아래에 직위와 서명을 한 줄로 둔다.
    cells = rows[2].findall("{*}tc")
    assert ["".join(cell.itertext()) for cell in cells] == [
        "주무관  기안서명", first_reviewer_cell, "과장  검토서명나", "국장  결재서명",
    ]
    for column, cell in enumerate(cells):
        assert cell.find("{*}cellAddr").attrib == {"rowAddr": "2", "colAddr": str(column)}
