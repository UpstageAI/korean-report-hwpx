"""문서 종류 한 항목이 안내부터 HWPX·마크다운까지 같은 원고를 처리하는지 확인한다."""

from dataclasses import replace
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from korean_report_hwpx import doctypes, letter_forms, server
from korean_report_hwpx.engine import plans


def test_one_entry_serves_every_tool(monkeypatch, tmp_path):
    base = doctypes.get("report")
    manuscript = {"title": "업무 메모", "date": "2026. 1. 2.", "body": [{"type": "l1", "text": "점검 일정 확정"}]}
    guide = replace(
        base.guide, sections=("업무 메모의 결론을 먼저 적습니다.",), example=lambda ministry: manuscript
    )
    memo = replace(base, key="memo_test", label="업무 메모", aliases=("메모",), guide=guide)
    monkeypatch.setitem(doctypes.BUILTINS, memo.key, memo)

    response = server.get_writing_guide("메모")
    assert guide.sections[0] in response["guide"]
    assert response["schema"] == {memo.key: base.guide.schema, "블록": base.guide.blocks}
    assert response["example_memo_test"] == manuscript
    prompt = server.writing_guide_prompt(memo.key)
    assert guide.sections[0] in prompt
    assert json.loads(prompt.split("[구조 예시]\n")[1]) == manuscript
    assert server.get_rules(doc_type=memo.key) == server.get_rules(doc_type=base.key)

    checked = server.check_structure(manuscript, "메모")
    assert checked["ok"] and checked["doc_type"] == memo.key and checked["warnings"] == []
    result = server.build_document(manuscript, memo.key, out_path=str(tmp_path), export_markdown=True)
    assert result["doc_type"] == memo.key and result["문서종류"] == memo.label
    assert result["분량"] == checked["분량"]
    target = Path(result["hwpx"])
    assert target.name.startswith("공통_업무 메모_")
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert "점검 일정 확정" in archive.read("Contents/section0.xml").decode()
    assert Path(result["md"]).read_text("utf-8") == "# 업무 메모\n\n- 작성일: 2026. 1. 2.\n\n점검 일정 확정"
    assert result["structure"] == manuscript
    assert json.loads(target.with_suffix(".json").read_text("utf-8")) == {**manuscript, "appendix": []}


def test_real_entries_cover_sources_and_required_fields():
    entries = {spec.key: spec for spec in doctypes.registered()}
    builtins = {"auto", "report", "press_release", "official", "minutes", "annex4"}
    assert builtins <= entries.keys()
    assert set(plans.LABELS) <= entries.keys()
    assert set(letter_forms.current()) <= entries.keys()
    for key, spec in entries.items():
        assert doctypes.get(key).document_key == spec.document_key
        assert doctypes.get(key).label == spec.label
        assert spec.key and spec.label and spec.family
        assert spec.guide.schema and isinstance(spec.guide.example(""), dict)
        assert callable(spec.build.compose) and spec.build.filename_title
        assert callable(spec.markdown.lines) and callable(spec.check_ministry) and callable(spec.load_rules)
        assert spec.checks.block_hint


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"label": ""}, "label"),
        ({"guide": None}, "guide"),
        ({"build": replace(doctypes.REPORT.build, compose=None)}, "build.compose"),
        ({"guide": replace(doctypes.REPORT.guide, schema={})}, "guide.schema"),
    ],
)
def test_missing_field_names_entry_and_field(changes, field):
    with pytest.raises(ValueError) as error:
        replace(doctypes.REPORT, key="incomplete", **changes)
    assert "incomplete" in str(error.value) and field in str(error.value)


def test_form_snapshot_and_variant_precedence(monkeypatch, tmp_path):
    template = letter_forms.current()["prior_notice"]
    monkeypatch.setenv(letter_forms.LETTERS_DIR_ENV, str(tmp_path))
    form = dict(template, doc_type="plan", label="기관 계획 통지", aliases=["계획 통지"])
    path = tmp_path / "form.json"
    path.write_text(json.dumps(form), encoding="utf-8")

    @letter_forms.snapshot
    def change_during_request():
        assert "plan(기관 계획 통지)" in server.get_writing_guide("auto")["guide"]
        path.write_text(json.dumps(dict(form, label="변경한 계획 통지")), encoding="utf-8")
        assert doctypes.get("계획 통지").label == "기관 계획 통지"
        assert server.get_writing_guide("plan")["example_plan"] == plans.EXAMPLES["plan"]
        assert doctypes.get("plan").document_key == "report"

    change_during_request()
    assert doctypes.get("계획 통지").label == "변경한 계획 통지"
    assert "plan(변경한 계획 통지)" in server.get_writing_guide("auto")["guide"]
