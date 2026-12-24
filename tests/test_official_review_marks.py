"""검토 생략 사유(영 제9조①)와 다른 의견의 표시(영 제9조③④, 시행규칙 제6조③) — 시행문에는 의견 내용을 싣지 않는다."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import format_check, server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL

HEADING = "(본문내용에 대한 의견 있음)"
OPINIONS = [{"text": "실증 기간을 4주로 줄일 필요가 있음", "by": "디지털정부국 디지털정부국장 김가상"}]


def _section(tmp_path, doc, name="out.hwpx"):
    path = tmp_path / name
    official.compose("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        return z.read("Contents/section0.xml").decode("utf-8")


def _doc(**extra):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc.update(extra)
    return doc


def _lines(xml):
    return [re.sub(r"<[^>]+>", "", t) for t in re.findall(r"<hp:t>(.*?)</hp:t>", xml)]


def _strip(xml):
    return re.sub(r'<hp:tbl id="\d+"', "<hp:tbl", xml)


def test_default_output_unchanged_without_options(tmp_path):
    plain = _strip(_section(tmp_path, _doc(), "a.hwpx"))
    assert plain == _strip(_section(tmp_path, _doc(opinions=[], as_dispatch=False), "b.hwpx"))
    assert plain == _strip(_section(tmp_path, _doc(as_dispatch=True), "c.hwpx"))
    assert HEADING not in plain


def test_absent_reason_fills_reviewer_sign_slot(tmp_path):
    doc = _doc()
    doc["approval"]["reviewers"][0] = {"title": "디지털정부과장", "absent_reason": "출장"}
    lines = _lines(_section(tmp_path, doc))
    assert "디지털정부과장  출장" in lines
    assert "디지털정부과장" not in lines


def test_absent_reason_matches_name_slot_layout(tmp_path):
    """사유는 성명이 들어가는 서명 자리에 그대로 들어간다."""
    a, b = _doc(), _doc()
    a["approval"]["reviewers"][0] = {"title": "디지털정부과장", "absent_reason": "출장"}
    b["approval"]["reviewers"][0] = {"title": "디지털정부과장", "name": "출장"}
    assert _strip(_section(tmp_path, a, "a.hwpx")) == _strip(_section(tmp_path, b, "b.hwpx"))


@pytest.mark.parametrize("reviewer", [
    {"title": "과장", "absent_reason": "출장", "name": "김가상"},
    {"title": "과장", "absent_reason": "출장", "opinion": True},
    {"title": "과장", "absent_reason": 3},
    {"title": "과장", "absent_reason": "  "},
])
def test_absent_reason_rejects_contradictions(reviewer):
    doc = _doc()
    doc["approval"]["reviewers"] = [reviewer]
    with pytest.raises(ValueError, match="absent_reason"):
        server.check(doc, "official")


def test_opinions_follow_end_mark_and_precede_closing(tmp_path):
    xml = _section(tmp_path, _doc(opinions=OPINIONS))
    lines = _lines(xml)
    at = lines.index(HEADING)
    assert lines[at + 1] == "1. 실증 기간을 4주로 줄일 필요가 있음"
    assert lines[at + 2] == "2. 디지털정부국 디지털정부국장 김가상"
    end = next(i for i, line in enumerate(lines) if line.endswith("끝."))
    assert end < at < lines.index("행정안전부장관")
    assert sum(line.endswith("끝.") for line in lines) == 1


def test_each_opinion_gets_its_own_block(tmp_path):
    two = OPINIONS + [{"text": "예산 한도를 다시 검토", "by": "정보공개정책과장 이가상"}]
    lines = _lines(_section(tmp_path, _doc(opinions=two)))
    assert lines.count(HEADING) == 2
    assert "2. 정보공개정책과장 이가상" in lines


def test_dispatch_copy_omits_opinion_text(tmp_path):
    """편람: 결재권자·담당자 참고용이므로 시행문에는 그 내용을 표시하지 않는다."""
    plain = _strip(_section(tmp_path, _doc(), "a.hwpx"))
    dispatch = _strip(_section(tmp_path, _doc(opinions=OPINIONS, as_dispatch=True), "b.hwpx"))
    assert dispatch == plain


def test_coordinator_opinion_mark(tmp_path):
    doc = _doc()
    doc["approval"]["coordinators"] = [{"title": "정보공개정책과장", "opinion": True}]
    assert "협조자  정보공개정책과장(의견 있음)" in _lines(_section(tmp_path, doc))


@pytest.mark.parametrize("opinions", ["의견", [{"text": "의견"}], [{"text": "", "by": "과장"}], [{"text": "의견", "by": 3}], ["의견"]])
def test_invalid_opinions_rejected(opinions):
    with pytest.raises(ValueError, match="opinions"):
        server.check(_doc(opinions=opinions), "official")


def test_invalid_dispatch_flag_rejected():
    with pytest.raises(ValueError, match="as_dispatch"):
        server.check(_doc(as_dispatch="yes"), "official")


def test_warning_when_no_one_is_marked(tmp_path):
    doc = _doc(opinions=OPINIONS)
    for reviewer in doc["approval"]["reviewers"]:
        reviewer["opinion"] = False
    result = server.build_document(doc, "official", out_path=str(tmp_path / "a.hwpx"))
    assert any("제6조③" in w for w in result["warnings"])
    marked = server.build_document(_doc(opinions=OPINIONS), "official", out_path=str(tmp_path / "b.hwpx"))
    assert not any("제6조③" in w for w in marked["warnings"])


def test_markdown_carries_opinions_and_reason(tmp_path):
    doc = _doc(opinions=OPINIONS)
    doc["approval"]["reviewers"][0] = {"title": "디지털정부과장", "absent_reason": "출장"}
    server.build_document(doc, "official", out_path=str(tmp_path / "a.hwpx"), export_markdown=True)
    md = (tmp_path / "a.md").read_text("utf-8")
    assert HEADING in md and "1. 실증 기간을 4주로 줄일 필요가 있음" in md and "출장" in md
    server.build_document(_doc(opinions=OPINIONS, as_dispatch=True), "official", out_path=str(tmp_path / "b.hwpx"), export_markdown=True)
    assert HEADING not in (tmp_path / "b.md").read_text("utf-8")


def test_format_check_end_marker_ignores_opinion_block(tmp_path):
    """다른 의견은 끝 표시 뒤에 오므로 끝·붙임 점검 결과가 의견이 없을 때와 같다."""
    def rows(doc, name):
        path = tmp_path / name
        official.compose("", doc, str(path))
        return {r["번호"]: (r["판정"], r["잰 값"]) for r in format_check.check_format(str(path))["규칙별 결과"]}

    for extra in ({}, {"attachments": []}):
        plain, with_opinion = rows(_doc(**extra), "a.hwpx"), rows(_doc(opinions=OPINIONS, **extra), "b.hwpx")
        assert with_opinion[7] == plain[7] and with_opinion[8] == plain[8]
        assert with_opinion[8][0] != "틀림"


# ── 검토에서 나온 경계 ──

@pytest.mark.parametrize("value", [1, 0, "true"])
def test_as_dispatch_must_be_boolean(value):
    with pytest.raises(ValueError, match="as_dispatch"):
        server.check({**copy.deepcopy(SAMPLE_OFFICIAL), "as_dispatch": value}, "official")


def test_coordinator_opinion_must_be_boolean():
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["approval"]["coordinators"] = [{"title": "정보공개정책과장", "opinion": "false"}]
    with pytest.raises(ValueError, match="coordinators"):
        server.check(doc, "official")


def test_blank_name_still_shows_absent_reason():
    assert official.reviewer_sign({"title": "과장", "name": "  ", "absent_reason": "출장"}) == "출장"
    assert official.reviewer_sign({"title": "과장", "name": "김가상"}) == "김가상"
    assert official.reviewer_sign({"title": "과장"}) == ""


def test_untitled_coordinator_gets_no_opinion_mark_in_either_output(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    for reviewer in doc["approval"]["reviewers"]:
        reviewer.pop("opinion", None)
    doc["approval"]["coordinators"] = [{"title": "", "opinion": True}]
    doc["opinions"] = [{"text": "기간을 줄일 필요", "by": "디지털정부국장 김가상"}]
    result = server.build_document(doc, "official", out_path=str(tmp_path / "a.hwpx"), export_markdown=True)
    import zipfile
    xml = zipfile.ZipFile(result["hwpx"]).read("Contents/section0.xml").decode("utf-8")
    md = open(result["md"], encoding="utf-8").read()
    assert "(의견 있음)" not in xml and "(의견 있음)" not in md
    assert any("의견 있음" in w for w in result["warnings"])
