"""공개 구분의 비공개 사유 호 번호 — 별지 제1호서식 작성 방법: '부분공개( )'·'비공개( )' 괄호 안에 해당 호 번호."""
import copy
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL


def _doc(disclosure):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc["contact"]["disclosure"] = disclosure
    return doc


@pytest.mark.parametrize("value", ["공개", "부분공개", "비공개", "비공개(5)", "부분공개(1, 6)", "비공개(5,6)", "비공개( 6 )", ""])
def test_accepted_values(value):
    server._validate_official(_doc(value))


@pytest.mark.parametrize("value", ["공개(5)", "비공개()", "비공개(오)", "비공개(5", "대외비", "비공개(5) 참고", "비공개 (5)", 5])
def test_rejected_values(value):
    with pytest.raises(ValueError, match="disclosure"):
        server._validate_official(_doc(value))


def test_value_is_printed_as_given(tmp_path):
    path = tmp_path / "out.hwpx"
    official.compose("", _doc("비공개(5)"), str(path))
    with zipfile.ZipFile(path) as z:
        assert "/  비공개(5)<" in z.read("Contents/section0.xml").decode("utf-8")
    out = server.build_document(_doc("부분공개(1, 6)"), doc_type="official", out_path=str(tmp_path / "m.hwpx"), export_markdown=True)
    with open(out["md"], encoding="utf-8") as f:
        assert f.read().rstrip().endswith("/  부분공개(1, 6)")
    assert "비공개(5)" in server.OFFICIAL_RULES
