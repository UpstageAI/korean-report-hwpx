import json
from pathlib import Path

import pytest

from korean_report_hwpx.server import build_document
from test_reply_evidence_status import manuscript, paragraphs, review_pages


def build_saved(doc, path, doc_type="civil_reply"):
    original = json.dumps(doc, ensure_ascii=False)
    result = build_document(original, doc_type, out_path=str(path))
    hwpx = Path(result["hwpx"])
    saved = json.loads(hwpx.with_suffix(".json").read_text(encoding="utf-8"))
    assert saved["body"] == doc["body"]
    return hwpx


@pytest.mark.parametrize("status", ["기준일 본문 확인", "담당 부서 전달 · 기준일 본문 확인(원문 미첨부)"])
def test_incomplete_body_and_manual_checks_are_separate(tmp_path, status):
    doc = manuscript()
    law, manual = doc["body"][1:]
    law["evidence"] = {"status": status}
    del manual["evidence"]["question"]
    path = build_saved(doc, tmp_path / "근거별 확인.hwpx")
    public, review = review_pages(path)
    second = review.index("근거 2  " + manual["text"])
    law_review, manual_review = review[:second], review[second:]
    assert "전달된 확인 범위  " + status in law_review
    assert "출처  ○○○" in law_review and "기준일  ○○○" in law_review
    assert "담당자 확인 질문  ○○○" in law_review
    law_action, = [line for line in law_review if line.startswith("확인할 일  ")]
    assert all(word in law_action for word in ("적용 기준일", "시행", "법령 원문", "조·항"))

    assert "출처  " + manual["evidence"]["source"] in manual_review
    assert "기준일  " + manual["evidence"]["as_of"] in manual_review
    assert "전달된 확인 범위  편람 인용 확인" in manual_review
    manual_action, = [line for line in manual_review if line.startswith("확인할 일  ")]
    assert all(word in manual_action for word in ("기준일", "편람", "쪽·행"))
    assert "법령도 인용했다면" in manual_action
    assert law_action not in manual_review and manual_action not in law_review
    assert all("확인할 일" not in line for line in public)
    assert any(law["text"] in line for line in public)
    assert any(manual["text"] in line for line in public)

    saved = path.with_suffix(".json").read_text(encoding="utf-8")
    rebuilt = build_document(saved, "civil_reply", out_path=str(tmp_path / "다시 생성.hwpx"))
    assert review_pages(rebuilt["hwpx"]) == (public, review)


@pytest.mark.parametrize("blank", [None, " \t ", "○○○"])
def test_blank_fields_and_existing_question(tmp_path, blank):
    doc = manuscript()
    pending, asked = doc["body"][1:]
    pending["evidence"] = {"status": "미확인", "source": blank, "as_of": blank, "question": blank}
    question = "신청일에 적용되는 편람은 어느 판입니까?"
    asked["evidence"] = {"status": "편람 인용 확인", "question": question}
    path = build_saved(doc, tmp_path / "빈칸과 담당자 질문.hwpx")
    public, review = review_pages(path)
    second = review.index("근거 2  " + asked["text"])
    assert "전달된 확인 범위  미확인" in review[:second]
    assert "담당자 확인 질문  ○○○" in review[:second]
    action, = [line for line in review[:second] if line.startswith("확인할 일  ")]
    assert "기준일" in action and "원문" in action
    assert all("확인할 일" not in line for line in review[second:])
    assert "\n".join(review).count(question) == 1
    assert question not in "\n".join(public)


def test_free_text_status_and_empty_draft(tmp_path):
    doc = manuscript()
    form, empty = doc["body"][1:]
    form["evidence"] = {"source": "예시 신청서 2쪽", "status": "신청서 본문 확인"}
    empty["evidence"] = {}
    path = build_saved(doc, tmp_path / "자료 확인.hwpx")
    _, review = review_pages(path)
    second = review.index("근거 2  " + empty["text"])
    assert "전달된 확인 범위  신청서 본문 확인" in review[:second]
    action, = [line for line in review[:second] if line.startswith("확인할 일  ")]
    assert "자료 원문" in action and "법령" not in action
    assert "출처 미입력 · 재확인 필요" in review[second:]
    assert all("확인할 일" not in line for line in review[second:])


@pytest.mark.parametrize("doc_type", ["civil_reply", "official"])
def test_dispatch_and_official_have_no_review_actions(tmp_path, doc_type):
    doc = manuscript()
    doc["org"] = "예시기관"
    if doc_type == "civil_reply":
        for block in doc["body"][1:]:
            del block["evidence"]
    else:
        doc["approval"]["approver"] = {"name": "나래"}
        doc["body"][1]["evidence"] = {"status": "기준일 본문 확인"}
    path = build_saved(doc, tmp_path / "발송 문서.hwpx", doc_type)
    text = "\n".join(line for _, line in paragraphs(path))
    assert doc["body"][1]["text"] in text
    assert all(word not in text for word in ("근거 확인란", "확인할 일", "기준일 본문 확인", "편람 인용 확인"))
