import json
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document, check_structure, get_writing_guide


def _draft():
    draft = json.loads((Path(__file__).parent / "fixtures" / "civil_reply.json").read_text(encoding="utf-8"))
    draft["approval"] = {"drafter": {"title": "주무관"}, "approver": {"title": "과장"}}
    return draft


def _xml(result):
    with ZipFile(result["hwpx"]) as hwpx:
        return tuple(ET.fromstring(hwpx.read(f"Contents/{name}.xml")) for name in ("header", "section0"))


@pytest.mark.parametrize("doc_type", ["civil_reply", "official"])
def test_letter_bold_runs_and_markdown(tmp_path, doc_type):
    draft = _draft()
    draft["body"] = [
        {"type": "l1", "text": "본문 **강조**"},
        {"type": "l4", "text": "**하위 강조**"},
        {"type": "lines", "lines": ["**줄 강조**", "* 짝 없는 별표와 **열린 표시"]},
        {"type": "table", "rows": [["구분", "설명"], ["결과", "**표 강조**\n다음 줄"]]},
    ]
    result = build_document(draft, doc_type, out_path=str(tmp_path / "bold.hwpx"), export_markdown=True)
    header, section = _xml(result)
    bold_ids = {c.get("id") for c in header.findall(".//{*}charPr") if c.find("{*}bold") is not None}
    runs = [(r.get("charPrIDRef"), "".join(r.itertext())) for r in section.findall(".//{*}run")]
    md = Path(result["md"]).read_text(encoding="utf-8")
    for phrase in ("강조", "하위 강조", "줄 강조", "표 강조"):
        assert any(cid in bold_ids and text == phrase for cid, text in runs)
        assert f"**{phrase}**" in md
    assert [text for _, text in runs if "**" in text] == ["* 짝 없는 별표와 **열린 표시"]

    draft["body"][-1]["rows"][1][1] = "표 강조\n다음 줄"
    _, plain_section = _xml(build_document(draft, doc_type, out_path=str(tmp_path / "plain.hwpx")))
    assert [e.attrib for e in section.findall(".//{*}cellSz")] == [
        e.attrib for e in plain_section.findall(".//{*}cellSz")
    ]


@pytest.mark.parametrize("doc_type", ["civil_reply", "official"])
def test_letter_markdown_warnings(tmp_path, doc_type):
    draft = _draft()
    draft["body"] = [
        {"type": "l1", "text": "# 제목"},
        {"type": "lines", "lines": ["- 목록"]},
        {"type": "table", "rows": [["[링크](https://example.com)", "**굵게**"]]},
    ]
    checked = check_structure(draft, doc_type)["warnings"]
    built = build_document(draft, doc_type, out_path=str(tmp_path / "warnings.hwpx"))["warnings"]
    traces = [w for w in checked if "마크다운" in w]
    assert traces == [w for w in built if "마크다운" in w]
    assert len(traces) == 3
    for warning, expected in zip(traces, ("body[0].text", "body[1].lines[0]", "body[2].rows[0][0]")):
        assert warning.startswith(expected)
    assert "핵심 문구는 **굵게** 가능(한 문단 1~2곳)" in get_writing_guide("civil_reply")["guide"]
