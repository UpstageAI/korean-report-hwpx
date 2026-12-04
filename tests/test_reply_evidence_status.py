import json
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest

from korean_report_hwpx import letter_forms
from korean_report_hwpx.server import build_document, get_writing_guide


def manuscript():
    return {
        "title": "접수 자료 안내",
        "to": "신청인 귀하",
        "sender": "예시기관장",
        "approval": {"drafter": {"name": "가람"}},
        "body": [
            {"type": "l1", "role": "conclusion", "text": "문의하신 접수 자료를 안내합니다."},
            {"type": "l1", "role": "basis", "text": "접수 기준은 예시 규정 제2항에 있습니다.",
             "evidence": {"source": "합성 원문 <가> 제2항", "as_of": "2025-09-03",
                          "status": "기준일 본문 확인", "reviewer": "원문 대조 담당",
                          "question": "신청일과 대조일이 일치합니까?"}},
            {"type": "l1", "role": "basis", "text": "접수 순서는 예시 편람에 실려 있습니다.",
             "evidence": {"source": "합성 편람 A&B 8쪽", "as_of": "2025-09-01",
                          "status": "편람 인용 확인", "reviewer": "접수 담당",
                          "question": "이번 신청에도 같은 접수 순서가 적용됩니까?"}},
        ],
        "end_mark": "끝.",
    }


def paragraphs(path):
    with ZipFile(path) as archive:
        section = ET.fromstring(archive.read("Contents/section0.xml"))
    return [(p, "".join(p.itertext())) for p in section.findall("{*}p")]


def review_pages(path):
    lines = paragraphs(path)
    start = next(i for i, (_, text) in enumerate(lines) if text == "근거 확인란 (내부 검토용)")
    assert lines[start][0].get("pageBreak") == "1"
    return [text for _, text in lines[:start]], [text for _, text in lines[start + 1:]]


def test_mixed_evidence_survives_hwpx_and_saved_manuscript(tmp_path):
    doc = manuscript()
    result = build_document(doc, "민원회신문", out_path=str(tmp_path / "혼합 기안.hwpx"))
    assert result["warnings"] == []
    public, review = review_pages(result["hwpx"])
    first, second = doc["body"][1:]
    assert any(first["text"] in line for line in public)
    assert any(second["text"] in line and line.endswith("끝.") for line in public)
    assert "예시기관장" in public[-1]
    assert "기안자  가람" in public[-1] and "결재권자  ○○○" in public[-1]
    assert "전화번호 ○○○" in public[-1]
    for block in (first, second):
        for value in block["evidence"].values():
            assert value not in "\n".join(public)
    assert review == [
        "근거 1  " + first["text"], "출처  합성 원문 <가> 제2항", "기준일  2025-09-03",
        "전달된 확인 범위  기준일 본문 확인", "확인 담당자  원문 대조 담당",
        "담당자 확인 질문  신청일과 대조일이 일치합니까?",
        "근거 2  " + second["text"], "출처  합성 편람 A&B 8쪽", "기준일  2025-09-01",
        "전달된 확인 범위  편람 인용 확인", "확인 담당자  접수 담당",
        "담당자 확인 질문  이번 신청에도 같은 접수 순서가 적용됩니까?",
    ]
    saved = Path(result["hwpx"]).with_suffix(".json").read_text(encoding="utf-8")
    assert json.loads(saved)["body"] == doc["body"]
    rebuilt = build_document(saved, "civil_reply", out_path=str(tmp_path / "재생성.hwpx"))
    assert review_pages(rebuilt["hwpx"]) == (public, review)


def test_missing_source_only_flags_its_citation(tmp_path):
    doc = manuscript()
    complete = build_document(doc, "civil_reply", out_path=str(tmp_path / "대조.hwpx"))
    _, before = review_pages(complete["hwpx"])
    del doc["body"][-1]["evidence"]["source"]
    result = build_document(doc, "civil_reply", out_path=str(tmp_path / "출처 누락 기안.hwpx"))
    _, after = review_pages(result["hwpx"])
    assert after == [
        "출처  ○○○" if line == "출처  합성 편람 A&B 8쪽" else line for line in before
    ] + ["출처 미입력 · 재확인 필요"]


def test_missing_evidence_block_and_blank_draft(tmp_path):
    doc = manuscript()
    doc["body"][1]["evidence"] = {}
    doc["body"][2]["evidence"] = {"question": "  ", "source": None}
    doc["body"].append({"type": "p", "role": "basis", "text": "추가 확인할 근거입니다."})
    result = build_document(doc, "civil_reply", out_path=str(tmp_path))
    _, review = review_pages(result["hwpx"])
    expected = []
    for index, block in enumerate(doc["body"][1:], 1):
        expected.extend([f"근거 {index}  {block['text']}", "출처  ○○○", "기준일  ○○○",
                         "전달된 확인 범위  ○○○", "확인 담당자  ○○○", "담당자 확인 질문  ○○○",
                         "출처 미입력 · 재확인 필요"])
    assert review == expected


def test_nested_table_uses_supplied_citation(tmp_path):
    doc = manuscript()
    doc["body"][1]["body"] = [{
        "type": "table", "role": "basis", "rows": [["자료명", "접수 목록"]],
        "evidence": {"citation": "별표 <나>", "source": "합성 편람 9쪽", "status": "편람 인용 확인"},
    }]
    result = build_document(doc, "civil_reply", out_path=str(tmp_path))
    public, review = review_pages(result["hwpx"])
    assert any("접수 목록" in line for line in public)
    table = review.index("근거 2  별표 <나>")
    assert review[table + 1:table + 4] == ["출처  합성 편람 9쪽", "기준일  ○○○", "전달된 확인 범위  편람 인용 확인"]
    assert review.index("근거 3  " + doc["body"][2]["text"]) > table


def test_dispatch_copy_and_other_form_keep_their_own_body(tmp_path):
    doc = manuscript()
    for block in doc["body"][1:]:
        block.pop("evidence")
    doc["body"][0]["evidence"] = {"question": "결론에 붙은 내부 메모"}
    result = build_document(doc, "civil_reply", out_path=str(tmp_path))
    text = "\n".join(line for _, line in paragraphs(result["hwpx"]))
    assert "접수 순서는 예시 편람에 실려 있습니다." in text
    assert "근거 확인란" not in text and "내부 메모" not in text and "○○○" not in text

    other = build_document(manuscript(), "prior_notice", out_path=str(tmp_path))
    text = "\n".join(line for _, line in paragraphs(other["hwpx"]))
    assert "근거 확인란" not in text and "합성 편람 A&B 8쪽" not in text


def test_external_form_labels_do_not_disclose_internal_questions(tmp_path, monkeypatch):
    form_dir = tmp_path / "서식"
    form_dir.mkdir()
    monkeypatch.setenv(letter_forms.LETTERS_DIR_ENV, str(form_dir))
    form = {**letter_forms.current()["civil_reply"], "label": "기관 회신문"}
    (form_dir / "회신.json").write_text(json.dumps(form), encoding="utf-8")
    result = build_document(manuscript(), "civil_reply", out_path=str(tmp_path))
    _, review = review_pages(result["hwpx"])
    assert "전달된 확인 범위  편람 인용 확인" in review

    form["doc_type"] = "custom_notice"
    (form_dir / "별지.json").write_text(json.dumps(form), encoding="utf-8")
    with pytest.raises(ValueError, match="서식의 이름이 같아"):
        build_document(manuscript(), "custom_notice", out_path=str(tmp_path / "기관 통지.hwpx"))
    assert not (tmp_path / "기관 통지.hwpx").exists()


def test_guide_example_generates_review_page(tmp_path):
    guide = get_writing_guide("civil_reply")
    result = build_document(guide["example_civil_reply"], "civil_reply", out_path=str(tmp_path))
    _, review = review_pages(result["hwpx"])
    assert "전달된 확인 범위  미확인" in review and "출처  ○○○" in review


@pytest.mark.parametrize("evidence", ["기준일 본문 확인", {"status": ["확인"]}])
def test_invalid_evidence_is_reported(tmp_path, evidence):
    doc = manuscript()
    doc["body"][1]["evidence"] = evidence
    with pytest.raises(ValueError, match=r"근거 1의 evidence"):
        build_document(doc, "civil_reply", out_path=str(tmp_path))
