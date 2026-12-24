"""발신 명의의 권한대행·직무대리 표시 — 시행규칙 제10조(직위를 적는 두 줄 표시), 제11조③(보조기관·보좌기관 직무대리)."""
import copy
import re
import zipfile

import pytest

from korean_report_hwpx import server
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


def _table_at(xml, start):
    """start에서 시작하는 표 전체(안에 든 표 포함)."""
    depth, pos = 0, start
    for m in re.finditer(r"<hp:tbl\b|</hp:tbl>", xml[start:]):
        depth += 1 if m.group(0) != "</hp:tbl>" else -1
        if depth == 0:
            return xml[start:start + m.end()]
    raise AssertionError("표가 닫히지 않음")


def _acting_table(xml, word):
    """권한대행·직무대리 명의가 든 표: (표, 칸별 문단 글, 칸 폭). 상자처럼 칸 안에 든 표는 그 칸의 글로 센다."""
    table = _table_at(xml, xml.rindex("<hp:tbl", 0, xml.index(word)))
    row = table[table.index("<hp:tr>"):table.rindex("</hp:tr>")]
    cells, depth, start = [], 0, 0
    for m in re.finditer(r"<hp:tc\b|</hp:tc>", row):
        if m.group(0) != "</hp:tc>":
            if depth == 0:
                start = m.start()
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                cells.append(row[start:m.end()])
    texts = [[t for t in (re.sub(r"<[^>]+>", "", p) for p in re.findall(r"<hp:p\b.*?</hp:p>", c, re.S)) if t] or [""] for c in cells]
    widths = [int(re.findall(r'<hp:cellSz width="(\d+)"', c)[-1]) for c in cells]
    return table, texts, widths


def test_default_output_unchanged_without_option(tmp_path):
    strip = lambda xml: re.sub(r'<hp:tbl id="\d+"', "<hp:tbl", xml)
    plain = strip(_section(tmp_path, _doc(), "a.hwpx"))
    assert plain == strip(_section(tmp_path, _doc(sender_acting={}), "b.hwpx"))
    assert plain == strip(_section(tmp_path, _doc(sender_acting=None), "c.hwpx"))
    assert "권한대행" not in plain and "직무대리" not in plain


@pytest.mark.parametrize("kind", ["권한대행", "직무대리"])
def test_two_line_form_with_title(tmp_path, kind):
    """제10조 예시: "○○군수 권한대행" 아래 "부군수", 오른쪽에 성명."""
    xml = _section(tmp_path, _doc(sender="가상군수", sender_acting={"type": kind, "title": "부군수", "name": "김가상"}))
    table, texts, widths = _acting_table(xml, kind)
    block = next(t for t in texts if len(t) == 2)
    assert block == [f"가상군수 {kind}", "부군수"]
    assert texts.index(["김가상"]) > texts.index(block)                 # 성명은 두 줄의 오른쪽
    assert sum(widths) == int(re.search(r'<hp:sz width="(\d+)"', table).group(1))
    assert all(w > 0 for w in widths)
    # 명의와 성명 묶음은 본문 폭 가운데: 왼쪽·오른쪽 빈 칸 폭이 같다(±1)
    assert texts[0] == [""] and texts[-1] == [""] and abs(widths[0] - widths[-1]) <= 1
    # 직위는 첫 줄 폭에 고르게 편다
    spread = re.search(r'<hp:p id="0" paraPrIDRef="(\d+)"[^>]*>(?:(?!</hp:p>).)*부군수', table, re.S).group(1)
    with zipfile.ZipFile(tmp_path / "out.hwpx") as z:
        header = z.read("Contents/header.xml").decode("utf-8")
    assert 'horizontal="DISTRIBUTE"' in re.search(rf'<hh:paraPr id="{spread}".*?</hh:paraPr>', header, re.S).group(0)
    assert xml.count(f"가상군수 {kind}") == 1


def test_blank_name_leaves_signature_room(tmp_path):
    xml = _section(tmp_path, _doc(sender_acting={"type": "직무대리", "title": "차관", "name": ""}))
    _, texts, widths = _acting_table(xml, "직무대리")
    block = texts.index(["행정안전부장관 직무대리", "차관"])
    assert texts[block + 2] == [""] and widths[block + 2] >= 3 * 1800      # 18pt 세 글자 폭


def test_seal_omission_box_stays_rightmost(tmp_path):
    xml = _section(tmp_path, _doc(sender_acting={"type": "직무대리", "title": "차관", "name": "김가상"}, seal_omission="관인생략"))
    table, texts, widths = _acting_table(xml, "직무대리")
    assert texts[-1] == ["관인생략"]
    assert abs(widths[-1] - 30 * official.C.HU_MM) <= 1
    assert sum(widths) == int(re.search(r'<hp:sz width="(\d+)"', table).group(1))
    assert xml.index("행정안전부장관 직무대리") < xml.index("김가상") < xml.index("관인생략")


def test_seal_omission_box_keeps_annex_size(tmp_path):
    """두 줄 명의 옆에서도 상자는 별표 1의 가로 3㎝·세로 1㎝ 그대로다."""
    xml = _section(tmp_path, _doc(sender_acting={"type": "직무대리", "title": "차관", "name": "김가상"}, seal_omission="서명생략"))
    cell = re.search(r"<hp:tc\b(?:(?!<hp:tc\b).)*?서명생략.*?</hp:tc>", xml, re.S).group(0)
    width, height = map(int, re.search(r'<hp:cellSz width="(\d+)" height="(\d+)"', cell).groups())
    assert abs(width - 30 * official.C.HU_MM) <= 1 and abs(height - 10 * official.C.HU_MM) <= 1


@pytest.mark.parametrize("name", ["", "김가상", "가" * 60])
@pytest.mark.parametrize("mark", ["", "관인생략"])
def test_cell_widths_stay_positive_for_long_inputs(tmp_path, name, mark):
    doc = _doc(sender="가" * 40 + "위원회위원장", sender_acting={"type": "권한대행", "title": "부위원장", "name": name}, seal_omission=mark)
    table, _, widths = _acting_table(_section(tmp_path, doc), "권한대행")
    assert all(w > 0 for w in widths)
    assert sum(widths) == int(re.search(r'<hp:sz width="(\d+)"', table).group(1))


def test_null_optional_fields_are_accepted(tmp_path):
    doc = _doc(sender_acting={"type": "권한대행", "title": "부군수", "name": None})
    server.check(doc, "official")
    assert "권한대행" in _section(tmp_path, doc)
    server.check(_doc(sender="정보공개과장", sender_acting={"type": "직무대리", "title": None, "name": None}), "official")


def test_long_sender_shrinks_instead_of_overflowing(tmp_path):
    doc = _doc(sender="가" * 26 + "위원회위원장", sender_acting={"type": "권한대행", "title": "부위원장", "name": "김가상"},
               seal_omission="관인생략")
    xml = _section(tmp_path, doc)
    table, texts, widths = _acting_table(xml, "권한대행")
    assert sum(widths) == int(re.search(r'<hp:sz width="(\d+)"', table).group(1))
    assert all(w > 0 for w in widths)


def test_one_line_form_for_assistant_organ(tmp_path):
    """제11조③: 보조기관·보좌기관의 직무대리는 서명 앞에 "직무대리"."""
    xml = _section(tmp_path, _doc(sender="정보공개과장", sender_acting={"type": "직무대리", "name": "김가상"}))
    assert "<hp:t>정보공개과장 직무대리 김가상</hp:t>" in xml
    blank = _section(tmp_path, _doc(sender="정보공개과장", sender_acting={"type": "직무대리"}), "b.hwpx")
    assert "<hp:t>정보공개과장 직무대리</hp:t>" in blank


@pytest.mark.parametrize("acting, message", [
    ("직무대리", "객체"),
    ({"type": "대리", "title": "차관"}, "type"),
    ({"type": "권한대행"}, "title"),
    ({"type": "직무대리", "title": 3}, "객체"),
])
def test_invalid_input_is_rejected(acting, message):
    with pytest.raises(ValueError, match=message):
        server.check(_doc(sender_acting=acting), "official")


def test_acting_needs_sender():
    doc = _doc(to="내부결재", sender="", sender_acting={"type": "직무대리", "title": "차관"})
    with pytest.raises(ValueError, match="sender"):
        server.check(doc, "official")


def test_markdown_shows_both_lines(tmp_path):
    doc = _doc(sender="가상군수", sender_acting={"type": "권한대행", "title": "부군수", "name": "김가상"})
    server.build_document(doc, "official", out_path=str(tmp_path / "a.hwpx"), export_markdown=True)
    lines = (tmp_path / "a.md").read_text("utf-8").splitlines()
    at = lines.index("가상군수 권한대행 김가상")
    assert lines[at + 1] == "부군수"
