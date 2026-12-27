import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from korean_report_hwpx import letter_forms
from korean_report_hwpx.server import (
    build_document,
    check_structure,
    get_rules,
    get_writing_guide,
    writing_guide_prompt,
)


@pytest.mark.parametrize(("kind", "alias", "basis", "label"), [
    ("prior_notice", "사전통지", "행정절차법 제21조①", "의견제출기한"),
    ("fine_prior_notice", "과태료 사전통지", "질서위반행위규제법 제16조①", "의견 제출 기한"),
])
def test_packaged_notice(tmp_path, kind, alias, basis, label):
    assert kind in get_writing_guide("auto")["guide"]
    guide = get_writing_guide(alias)
    example = guide[f"example_{kind}"]
    assert basis in guide["guide"]
    assert "deadline" in guide["schema"][kind]["body"]
    assert example["title"] in writing_guide_prompt(alias)
    assert get_rules(doc_type=alias) == get_rules(doc_type="official")
    checked = check_structure(example, alias)
    assert checked["ok"] and checked["doc_type"] == kind and checked["warnings"] == []
    violation = next(i for i, block in enumerate(example["body"])
                     if "(원고의 위반 사실)" in block["text"])
    assert {"위치": f"body[{violation}].text", "자리표시": "(원고의 위반 사실)"} in checked["blanks"]
    assert {"위치": "org", "자리표시": "○○"} in checked["blanks"]

    result = build_document(example, alias, out_path=str(tmp_path), export_markdown=True)
    assert result["doc_type"] == kind and result["warnings"] == []
    assert result["blanks"] == checked["blanks"]
    assert Path(result["hwpx"]).name.startswith(f'○○구_{result["문서종류"]}_')
    with ZipFile(result["hwpx"]) as archive:
        assert archive.testzip() is None
        assert result["문서종류"].encode() in archive.read("Contents/content.hpf")
        preview = archive.read("Preview/PrvText.txt").decode()
        assert f'\n1.{example["body"][0]["text"]}' in preview
        assert preview.count("끝.") == 1
    assert "1. " in Path(result["md"]).read_text()

    deadline = next(block for block in example["body"] if block["role"] == "deadline")
    example["body"].remove(deadline)
    for missing in (None, {**deadline, "text": "  "}):
        draft = {**example, "body": [*example["body"], missing] if missing else example["body"]}
        checked = check_structure(draft, kind)
        assert not checked["ok"]
        assert any(label in warning and "role='deadline'" in warning and basis in warning
                   for warning in checked["warnings"])


@pytest.mark.parametrize("kind", ["report", "objection", "press", "plan"])
def test_external_form_reserved_name(tmp_path, monkeypatch, kind, caplog):
    monkeypatch.setenv(letter_forms.LETTERS_DIR_ENV, str(tmp_path))
    form = json.loads((letter_forms.BUILTIN_DIR / "처분사전통지.json").read_text())
    form["doc_type"] = kind
    (tmp_path / f"{kind}.json").write_text(json.dumps(form))

    if kind == "plan":
        assert letter_forms.current()[kind] == form
    else:
        assert kind not in letter_forms.current()
        assert "예약어" in caplog.text


def test_external_forms_reload_and_override(tmp_path, monkeypatch):
    monkeypatch.setenv(letter_forms.LETTERS_DIR_ENV, str(tmp_path))
    form = json.loads((letter_forms.BUILTIN_DIR / "처분사전통지.json").read_text())
    form.update(doc_type="local_notice", label="기관 통지", aliases=["기관 별칭"])
    new_file = tmp_path / "기관서식.json"
    new_file.write_text(json.dumps(form))
    assert "example_local_notice" in get_writing_guide("기관 별칭")
    assert check_structure(form["example"], "local_notice")["ok"]

    override = tmp_path / "기관기본서식.json"
    form.update(doc_type="prior_notice", label="기관 처분 통지", aliases=["사전통지"])
    override.write_text(json.dumps(form))
    assert "기관 처분 통지" in get_writing_guide("사전통지")["guide"]
    stat = override.stat()
    form["label"] = "수정 처분 통지"
    override.write_text(json.dumps(form))
    os.utime(override, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert "수정 처분 통지" in get_writing_guide("prior_notice")["guide"]

    override.write_text("{")
    assert "[처분 사전통지" in get_writing_guide("prior_notice")["guide"]
    new_file.unlink()
    with pytest.raises(ValueError, match="doc_type"):
        get_writing_guide("local_notice")
