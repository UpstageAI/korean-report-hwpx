"""관인생략·서명생략 표시 — 시행규칙 제11조④·별표 1(가로 3㎝·세로 1㎝, 발신 명의 오른쪽)."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import compose as C
from korean_report_hwpx.engine import official

from sample_official import SAMPLE_OFFICIAL


def _section(tmp_path, doc, name="out.hwpx"):
    path = tmp_path / name
    official.compose("", doc, str(path))
    with zipfile.ZipFile(path) as z:
        return z.read("Contents/section0.xml").decode("utf-8")


def _doc(**extra):
    doc = copy.deepcopy(SAMPLE_OFFICIAL)
    doc.update(extra)
    return doc


def test_default_output_unchanged_without_option(tmp_path):
    plain = _section(tmp_path, _doc(), "a.hwpx")
    empty = _section(tmp_path, _doc(seal_omission=""), "b.hwpx")
    strip = lambda xml: re.sub(r'<hp:tbl id="\d+"', "<hp:tbl", xml)
    assert strip(plain) == strip(empty)
    assert "관인생략" not in plain and "서명생략" not in plain


@pytest.mark.parametrize("mark", ["관인생략", "서명생략"])
def test_box_sits_right_of_sender_with_annex_size(tmp_path, mark):
    xml = _section(tmp_path, _doc(seal_omission=mark))
    assert xml.count(mark) == 1
    assert xml.index("행정안전부장관") < xml.index(mark) < xml.index("수신자  ")
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?" + mark + r".*?</hp:tc>", xml, re.S).group(0)
    width, height = map(int, re.search(r'<hp:cellSz width="(\d+)" height="(\d+)"', cell).groups())
    assert abs(width - 30 * C.HU_MM) <= 1
    assert abs(height - 10 * C.HU_MM) <= 1
    # 상자는 네 변 모두 선이 있다.
    border = re.search(r'borderFillIDRef="(\d+)"', cell).group(1)
    with zipfile.ZipFile(tmp_path / "out.hwpx") as z:
        header = z.read("Contents/header.xml").decode("utf-8")
    fill = re.search(rf'<hh:borderFill id="{border}".*?</hh:borderFill>', header, re.S).group(0)
    assert fill.count('type="SOLID"') == 4


def test_sender_stays_centered(tmp_path):
    xml = _section(tmp_path, _doc(seal_omission="관인생략"))
    table = re.search(r"<hp:tbl\b(?:(?!<hp:tbl\b).)*?관인생략.*?</hp:tbl>", xml, re.S).group(0)
    widths = [int(w) for w in re.findall(r'<hp:cellSz width="(\d+)"', table)]
    assert len(widths) == 4
    assert widths[0] == widths[2] + widths[3]      # 왼쪽 빈 칸 = 띄움 + 상자 → 명의는 본문 폭 가운데


def test_long_sender_keeps_box_inside_text_width(tmp_path):
    doc = _doc(seal_omission="관인생략", sender="가" * 24 + "위원회위원장")
    xml = _section(tmp_path, doc)
    table = re.search(r"<hp:tbl\b(?:(?!<hp:tbl\b).)*?관인생략.*?</hp:tbl>", xml, re.S).group(0)
    widths = [int(w) for w in re.findall(r'<hp:cellSz width="(\d+)"', table)]
    total = int(re.search(r'<hp:sz width="(\d+)"', table).group(1))
    assert len(widths) == 3 and sum(widths) == total


def _markdown(tmp_path, doc, doc_type="official"):
    out = server.build_document(doc, doc_type=doc_type, out_path=str(tmp_path / "m.hwpx"), export_markdown=True)
    with open(out["md"], encoding="utf-8") as f:
        return f.read().splitlines()


def test_markdown_shows_mark_next_to_sender(tmp_path):
    assert "행정안전부장관  [관인생략]" in _markdown(tmp_path, _doc(seal_omission="관인생략"))


def test_markdown_unchanged_without_mark_or_for_civil_reply(tmp_path):
    lines = _markdown(tmp_path, _doc())
    assert "행정안전부장관" in lines and not any("생략]" in line for line in lines)
    reply = _markdown(tmp_path, _doc(seal_omission="관인생략"), doc_type="civil_reply")
    assert "행정안전부장관" in reply and not any("생략]" in line for line in reply)


def test_validation_and_guide():
    with pytest.raises(ValueError, match="제11조"):
        server._validate_official(_doc(seal_omission="직인생략"))
    server._validate_official(_doc(seal_omission="서명생략"))
    assert "seal_omission" in server.OFFICIAL_RULES and "별표 1" in server.OFFICIAL_RULES


def test_civil_reply_ignores_mark(tmp_path):
    path = tmp_path / "reply.hwpx"
    official.compose_civil_reply("", _doc(seal_omission="관인생략"), str(path))
    with zipfile.ZipFile(path) as z:
        assert "관인생략" not in z.read("Contents/section0.xml").decode("utf-8")
