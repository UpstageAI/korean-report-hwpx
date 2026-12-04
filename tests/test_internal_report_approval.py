from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document, check_structure


REPORT = {
    "title": "기록물 이관 계획",
    "date": "2026. 12. 4.",
    "dept": "기록관리팀",
    "body": [{"type": "l1", "text": "이관 대상 확정"}],
}
APPROVAL = {
    "drafter": {"title": "주무관", "name": "김기안"},
    "reviewers": [{"title": "팀장"}],
    "approver": {"title": "과장", "name": "박결재"},
}


def build_xml(tmp_path, doc, **options):
    result = build_document(doc, out_path=str(tmp_path / "document.hwpx"), **options)
    with ZipFile(result["hwpx"]) as hwpx:
        return (ET.fromstring(hwpx.read("Contents/section0.xml")),
                ET.fromstring(hwpx.read("Contents/header.xml")))


def table_text(table):
    return [["".join(cell.itertext()) for cell in row.findall("{*}tc")] for row in table.findall("{*}tr")]


@pytest.mark.parametrize("style", ["standard", "simplified"])
def test_internal_report_renders_three_approval_positions(tmp_path, style):
    section, header = build_xml(tmp_path, {**REPORT, "approval": APPROVAL}, style=style, report_kind="internal")
    paragraphs = section.findall("{*}p")
    byline = next(i for i, p in enumerate(paragraphs) if REPORT["dept"] in "".join(p.itertext()))
    assert REPORT["title"] in "".join(paragraphs[0].itertext())
    assert "'26. 12. 4.(금)" in "".join(paragraphs[byline].itertext())
    anchor = paragraphs[byline + 1]
    table = anchor.find("{*}run/{*}tbl")
    assert table is not None
    assert table_text(table) == [["주무관", "팀장", "과장"], ["김기안", "", "박결재"]]
    assert any(REPORT["body"][0]["text"] in "".join(p.itertext()) for p in paragraphs[byline + 2:])
    assert table.find("{*}pos").get("horzAlign") == "RIGHT"
    para_id = anchor.get("paraPrIDRef")
    assert header.find(f".//{{*}}paraPr[@id='{para_id}']/{{*}}align").get("horizontal") == "RIGHT"
    for tag, path in (("secPr", "{*}run/{*}secPr"), ("pageNum", "{*}run/{*}ctrl/{*}pageNum")):
        control = paragraphs[0].find(path)
        assert control is not None and section.findall(f".//{{*}}{tag}") == [control]


@pytest.mark.parametrize("reviewers", [[], [{"title": "팀장"}, {"title": "국장", "name": "이검토"}]])
def test_internal_report_sizes_columns_for_each_role(tmp_path, reviewers):
    approval = {"drafter": APPROVAL["drafter"], "approver": APPROVAL["approver"]}
    if reviewers:
        approval["reviewers"] = reviewers
    section, _ = build_xml(tmp_path, {**REPORT, "approval": approval}, report_kind="internal")
    title, table = section.findall(".//{*}tbl")
    roles = [approval["drafter"], *reviewers, approval["approver"]]
    assert table_text(table) == [[role.get(field, "") for role in roles] for field in ("title", "name")]
    assert int(table.get("colCnt")) == len(roles)
    width = int(table.find("{*}sz").get("width"))
    assert 0 < width < int(title.find("{*}sz").get("width"))
    for row in table.findall("{*}tr"):
        assert sum(int(cell.get("width")) for cell in row.findall("{*}tc/{*}cellSz")) == width


@pytest.mark.parametrize(("kind", "report_kind"), [
    ("report", "internal"), ("report", "standard"), ("press_release", "internal"),
])
def test_internal_report_approval_is_optional_and_scoped(tmp_path, kind, report_kind):
    doc = dict(REPORT)
    if kind == "press_release":
        doc["release"] = REPORT["date"]
    if (kind, report_kind) != ("report", "internal"):
        doc["approval"] = APPROVAL
    section, _ = build_xml(tmp_path, doc, doc_type=kind, ministry="행정안전부", report_kind=report_kind)
    assert "김기안" not in "".join(section.itertext())
    if kind == "report":
        [title] = section.findall(".//{*}tbl")
        assert table_text(title) == [[REPORT["title"]]]


@pytest.mark.parametrize("kind", ["official", "civil_reply"])
def test_official_and_civil_reply_approval_layout_unchanged(tmp_path, kind):
    doc = {**REPORT, "org": "시청", "to": "신청인 귀하", "sender": "시장", "approval": APPROVAL}
    section, _ = build_xml(tmp_path, doc, doc_type=kind, report_kind="internal")
    [footer] = [tbl for tbl in section.findall(".//{*}tbl") if "김기안" in "".join(tbl.itertext())]
    rows = table_text(footer)
    assert rows[0] == [doc["sender"]]
    assert rows[2] == ["주무관  김기안", "팀장", "과장  박결재"]
    assert rows[3] == ["협조자"]


@pytest.mark.parametrize("reviewers", [{}, ["팀장"]])
def test_internal_report_rejects_invalid_reviewers(tmp_path, reviewers):
    doc = {**REPORT, "approval": {**APPROVAL, "reviewers": reviewers}}
    with pytest.raises(ValueError, match=r"approval\.reviewers.*객체의 목록"):
        check_structure(doc, report_kind="internal")
    with pytest.raises(ValueError, match=r"approval\.reviewers.*객체의 목록"):
        build_document(doc, report_kind="internal", out_path=str(tmp_path / "invalid.hwpx"))
    assert not list(tmp_path.iterdir())
