"""내부결재문서의 발신 명의 — 영 제13조③(발신할 필요가 없는 내부결재문서는 발신 명의를 표시하지 아니한다)."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_INTERNAL, SAMPLE_OFFICIAL


def _section(tmp_path, doc, name="out.hwpx"):
    path = tmp_path / name
    official.compose("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        return z.read("Contents/section0.xml").decode("utf-8")


def _internal(**extra):
    doc = copy.deepcopy(SAMPLE_INTERNAL)
    doc.update(extra)
    return doc


def _closing(xml):
    """결문 표(마지막 표)의 칸 글."""
    table = xml[xml.rindex("<hp:tbl"):]
    return [re.sub(r"<[^>]+>", "", cell) for cell in re.findall(r"<hp:tc\b.*?</hp:tc>", table, re.S)]


def test_sender_given_keeps_previous_output(tmp_path):
    """sender를 적은 내부결재문서는 이전 출력 그대로(발신 명의 줄이 있다)."""
    cells = _closing(_section(tmp_path, _internal()))
    assert cells[0] == "행정안전부장관"


@pytest.mark.parametrize("sender", ["", "  ", None])
def test_internal_without_sender_has_no_sender_row(tmp_path, sender):
    doc = _internal(sender=sender)
    if sender is None:
        del doc["sender"]
    with_sender = _closing(_section(tmp_path, _internal(), "a.hwpx"))
    cells = _closing(_section(tmp_path, doc, "b.hwpx"))
    assert "행정안전부장관" not in "".join(cells)
    assert cells == with_sender[1:]              # 발신 명의 칸만 빠지고 나머지 결문은 같다


def test_internal_without_sender_table_rows_match(tmp_path):
    xml = _section(tmp_path, _internal(sender=""))
    table = xml[xml.rindex("<hp:tbl"):]
    assert int(re.search(r'rowCnt="(\d+)"', table).group(1)) == table.count("<hp:tr>")
    rows = [int(r) for r in re.findall(r'rowAddr="(\d+)"', table)]
    assert rows[0] == 0 and sorted(set(rows)) == list(range(max(rows) + 1))


def test_sender_still_required_when_not_internal():
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["sender"] = ""
    with pytest.raises(ValueError, match="sender"):
        server.check(doc, "official")


def test_seal_omission_needs_sender():
    with pytest.raises(ValueError, match="제13조"):
        server.check(_internal(sender="", seal_omission="관인생략"), "official")


def test_build_document_warns_only_when_internal_has_sender(tmp_path):
    with_sender = server.build_document(_internal(), "official", out_path=str(tmp_path / "a.hwpx"))
    without = server.build_document(_internal(sender=""), "official", out_path=str(tmp_path / "b.hwpx"), export_markdown=True)
    assert any("제13조" in w for w in with_sender["warnings"])
    assert not any("제13조" in w for w in without["warnings"])
    md = (tmp_path / "b.md").read_text("utf-8")
    assert "행정안전부장관" not in md and "수신  내부결재" in md


def test_external_document_gets_no_internal_warning(tmp_path):
    result = server.build_document(copy.deepcopy(SAMPLE_OFFICIAL), "official", out_path=str(tmp_path / "c.hwpx"))
    assert not any("제13조" in w for w in result["warnings"])
