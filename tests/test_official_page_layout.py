import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document


@pytest.mark.parametrize("kind", ["official", "civil_reply"])
@pytest.mark.parametrize("ending", ["text_attachment", "table_attachment", "table_end"])
def test_official_body_boundary_and_page_number(tmp_path, kind, ending):
    text = "검토 결과를 안내합니다."
    table = {"type": "table", "rows": [["항목", "결과"], ["신청", "완료"]]}
    doc = {
        "org": "시청",
        "to": "신청인 귀하",
        "sender": "시장",
        "title": "검토 결과 안내",
        "approval": {"drafter": {"title": "주무관"}, "approver": {"title": "시장"}},
        "body": [{"type": "p", "text": text}],
    }
    if ending.startswith("table"):
        doc["body"].append(table)
    if ending.endswith("attachment"):
        doc["attachments"] = ["안내서 1부."]

    result = build_document(doc, kind, out_path=str(tmp_path / f"{kind}-{ending}.hwpx"))
    with ZipFile(result["hwpx"]) as archive:
        section = ET.fromstring(archive.read("Contents/section0.xml"))

    paragraphs = section.findall("./{*}p")
    if ending.startswith("table"):
        boundary = next(
            i for i, p in enumerate(paragraphs)
            if p.find("./{*}run/{*}tbl") is not None and "완료" in "".join(p.itertext())
        )
    else:
        boundary = next(i for i, p in enumerate(paragraphs) if text in "".join(p.itertext()))
    following = "".join(paragraphs[boundary + 1].itertext()).strip()
    if ending == "table_end":
        assert following == "끝."
    else:
        assert following.startswith("붙임")

    numbers = section.findall(".//{*}pageNum")
    assert len(numbers) == 1
    assert numbers[0] is paragraphs[0].find("./{*}run/{*}ctrl/{*}pageNum")
    assert numbers[0].attrib == {"pos": "BOTTOM_CENTER", "formatType": "DIGIT", "sideChar": "-"}
    assert paragraphs[0].find("./{*}run/{*}secPr/{*}visibility").get("hideFirstPageNum") == "0"
