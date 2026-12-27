"""마크다운 내보내기의 기사체 문단(p)과 간소화 모드 표 병합 알림."""
from pathlib import Path

from korean_report_hwpx import doctypes
from korean_report_hwpx.markdown_lines import block_lines
from korean_report_hwpx.server import build_document, check_structure


def _press(body):
    return {"title": "시험 제도 시행", "org": "법무부", "release": "즉시 보도", "date": "2026. 12. 25.", "dept": "대변인실",
            "contact": {"dept": "기획과", "head": "과장 홍길동", "phone": "02-000-0000"}, "body": body}


def test_press_paragraph_text_is_exported(tmp_path):
    body = [{"type": "p", "text": "법무부는 12월 25일 시험 제도를 시행한다고 밝혔다."},
            {"type": "l2", "text": "세부 내용은 다음과 같다."},
            {"type": "p", "text": "  이번 제도는 내년 1월부터 적용된다. "}]
    result = build_document(_press(body), doc_type="press_release", ministry="법무부",
                            export_markdown=True, out_path=str(tmp_path / "press.hwpx"))
    lines = Path(result["md"]).read_text("utf-8").splitlines()
    first = lines.index("법무부는 12월 25일 시험 제도를 시행한다고 밝혔다.")
    assert lines[first - 1] == ""
    assert lines[first + 1:] == ["  세부 내용은 다음과 같다.", "", "이번 제도는 내년 1월부터 적용된다."]


def test_minutes_paragraph_text_is_exported():
    assert block_lines([{"type": "h", "text": "안건 1"}, {"type": "p", "text": "요약 문단입니다."}], doctypes.get("minutes")) == [
        "## 안건 1", "", "요약 문단입니다."]


def test_letter_and_plain_paragraphs_keep_their_text_as_is():
    assert block_lines([{"type": "p", "text": " 본문 "}], doctypes.get("official")) == [" 본문 "]
    assert block_lines([{"type": "l2", "text": "가"}, {"type": "plain", "text": " 그대로 "}], doctypes.get("report")) == ["  가", "   그대로 "]


def test_simplified_merge_notice_once_per_table():
    merged = [["가", "나", "다"],
              [{"text": "값", "merge": {"row": 2, "col": 1}}, {"text": "x", "merge": {"row": 1, "col": 2}}],
              ["", "2", "3"]]
    doc = {"title": "간소화 시험", "date": "2026. 12. 25.", "dept": "기획과", "body": [
        {"type": "h", "text": "개요"}, {"type": "l1", "text": "항목임"},
        {"type": "caption", "text": "표 하나"}, {"type": "table", "rows": merged},
        {"type": "caption", "text": "표 둘"}, {"type": "table", "rows": merged},
        {"type": "caption", "text": "표 셋"}, {"type": "table", "rows": [["가", "나"], ["1", "2"]]}]}
    notices = [w for w in check_structure(doc, doc_type="report", style="simplified")["warnings"] if "표 셀 병합 사용" in w]
    assert [w.split(":")[0] for w in notices] == ["body[3]", "body[5]"]
    assert not any("표 셀 병합 사용" in w for w in check_structure(doc, doc_type="report")["warnings"])
