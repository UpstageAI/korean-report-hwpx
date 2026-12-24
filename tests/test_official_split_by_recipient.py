"""수신자별 시행문 — 영 제12조② 단서(수신자의 개인정보 보호 등을 위하여 필요할 때에는 수신자별로 작성·시행)."""
import copy
import json
import re
import zipfile
from pathlib import Path

import pytest

from korean_report_hwpx import server

from sample_official import SAMPLE_OFFICIAL

RECIPIENTS = SAMPLE_OFFICIAL["recipients"]


def _doc(**extra):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc.update(extra)
    return doc


def _lines(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode("utf-8")
    return [re.sub(r"<[^>]+>", "", t) for t in re.findall(r"<hp:t>(.*?)</hp:t>", xml)]


@pytest.fixture
def out_root(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    return tmp_path


def test_without_option_single_document_as_before(out_root):
    result = server.build_document(_doc(), "official", out_path=str(out_root / "a.hwpx"))
    again = server.build_document(_doc(split_by_recipient=False), "official", out_path=str(out_root / "b.hwpx"))
    assert "files" not in result and "files" not in again
    assert _lines(result["hwpx"]) == _lines(again["hwpx"])
    assert "수신자  " + ", ".join(RECIPIENTS) in _lines(result["hwpx"])


def test_one_document_per_recipient(out_root):
    result = server.build_document(_doc(split_by_recipient=True), "official", out_path=str(out_root / "안내.hwpx"))
    files = result["files"]
    assert [f["수신자"] for f in files] == RECIPIENTS
    assert result["hwpx"] == files[0]["hwpx"]
    assert len({f["hwpx"] for f in files}) == len(RECIPIENTS)
    for index, item in enumerate(files, 1):
        path = Path(item["hwpx"])
        assert path.parent == out_root and path.name.startswith(f"안내_{index:02d}_")
        lines = _lines(path)
        assert f"수신  {item['수신자']}" in lines
        others = [r for r in RECIPIENTS if r != item["수신자"]]
        text = "\n".join(lines)
        assert not any(other in text for other in others)       # 다른 수신자는 어디에도 없다
        assert not any(line.startswith("수신자  ") for line in lines)
        saved = json.loads(path.with_suffix(".json").read_text("utf-8"))
        assert saved["to"] == item["수신자"] and saved["recipients"] == []
    assert not (out_root / "안내.hwpx").exists()


def test_split_documents_omit_opinion_text(out_root):
    """나눠 만든 것은 시행문이므로 다른 의견 내용을 싣지 않는다."""
    opinions = [{"text": "기간을 줄일 필요", "by": "디지털정부국장 김가상"}]
    result = server.build_document(_doc(split_by_recipient=True, opinions=opinions), "official", out_path=str(out_root / "b.hwpx"))
    for item in result["files"]:
        assert "기간을 줄일 필요" not in "\n".join(_lines(item["hwpx"]))


def test_markdown_per_recipient(out_root):
    result = server.build_document(_doc(split_by_recipient=True), "official", out_path=str(out_root / "c.hwpx"), export_markdown=True)
    for item in result["files"]:
        md = Path(item["md"]).read_text("utf-8")
        assert f"수신  {item['수신자']}" in md and "수신자  " not in md


def test_warnings_are_not_repeated_per_recipient(out_root):
    doc = _doc(split_by_recipient=True)
    doc["body"].append({"type": "l1", "text": "지원 한도는 금3,000,000원입니다."})
    result = server.build_document(doc, "official", out_path=str(out_root / "d.hwpx"))
    assert sum("금액 한글 병기" in w for w in result["warnings"]) == 1


def test_default_file_names_are_distinct(out_root):
    result = server.build_document(_doc(split_by_recipient=True), "official")
    names = [Path(f["hwpx"]).name for f in result["files"]]
    assert len(set(names)) == len(RECIPIENTS) and all(Path(f["hwpx"]).exists() for f in result["files"])


@pytest.mark.parametrize("extra", [
    {"to": "기획재정부장관"},
    {"recipients": []},
    {"recipients": ["기획재정부장관", ""]},
    {"recipients": ["기획재정부장관", "기획재정부장관"]},
    {"split_by_recipient": "yes"},
    {"split_by_recipient": 1},
    {"recipients": ["기획재정부장관", "내부결재"]},
    {"recipients": ["수신자 참조"]},
])
def test_invalid_split_rejected(extra):
    with pytest.raises(ValueError, match="split_by_recipient"):
        server.check(_doc(**{"split_by_recipient": True, **extra}), "official")


def test_json_string_structure(out_root):
    """구조를 JSON 문자열로 넘겨도 같다(옵션 유무 모두)."""
    plain = server.build_document(json.dumps(_doc(), ensure_ascii=False), "official", out_path=str(out_root / "s.hwpx"))
    assert "files" not in plain
    split = server.build_document(json.dumps(_doc(split_by_recipient=True), ensure_ascii=False), "official", out_path=str(out_root / "t.hwpx"))
    assert [f["수신자"] for f in split["files"]] == RECIPIENTS
