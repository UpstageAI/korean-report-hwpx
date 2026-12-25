"""기존 HWPX 일부 고치기: 고친 곳만 바뀌고 나머지는 원본 그대로여야 한다."""
import re
from zipfile import ZipFile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import edit as E

SECTION = "Contents/section0.xml"
DOC = {"title": "2026년 가상 계획", "date": "2026. 1. 5.", "dept": "가상과", "body": [
    {"type": "l1", "text": "회신문 작성 시간이 **95분에서 41분으로 57% 줄고** 반려율도 낮아짐"},
    {"type": "l2", "text": "2026년 3개 부서에서 운영함"},
    {"type": "caption", "text": "부서별 결과"},
    {"type": "table", "rows": [["부서", "건수"], ["도로과", "98건"], ["교통과", ""]]},
    {"type": "l1", "text": "다음 해에도 이어 감"}]}


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    return server.build_document(DOC, "report")["hwpx"]


def _xml(path, name=SECTION):
    with ZipFile(path) as z:
        return z.read(name).decode()


def _find(path, text, **kw):
    return next(p for p in server.read_hwpx(path, include_empty=True, **kw)["paragraphs"] if text in p["text"])


def _runs(path, text):
    """그 글이 든 문단의 (글자 모양, 글) 목록."""
    for p in re.findall(r"<hp:p .*?</hp:p>", _xml(path), re.S):
        if text in re.sub(r"<[^>]+>", "", p.replace("<hp:nbSpace/>", " ")) and "<hp:tbl" not in p:
            return [(c, re.sub(r"<[^>]+>", "", t.replace("<hp:nbSpace/>", " "))) for c, t in re.findall(r'charPrIDRef="(\d+)"[^>]*>(.*?)</hp:run>', p, re.S)]


def test_read_shows_text_and_place(source):
    ps = server.read_hwpx(source, include_empty=True)["paragraphs"]
    assert next(p for p in ps if "98건" in p["text"])["where"] == "표 2행 2열(왼쪽: 도로과)"
    assert any(p["text"] == "" and p.get("where") == "표 3행 2열(왼쪽: 교통과)" for p in ps)
    assert [p["text"] for p in server.read_hwpx(source, query="교통과")["paragraphs"]] == ["교통과"]


def test_read_pages(source):
    first = server.read_hwpx(source, limit=2)
    rest = server.read_hwpx(source, start=first["next_start"], limit=400)
    assert len(first["paragraphs"]) == 2 and len(rest["paragraphs"]) == first["total"] - 2 and "next_start" not in rest


def test_edit_keeps_partial_bold_and_everything_else(source):
    before = _xml(source)
    target = _find(source, "95분에서")
    old = _runs(source, "95분에서")
    r = server.edit_hwpx(source, [{"id": target["id"], "text": target["text"].replace("41분으로 57%", "38분으로 60%")}])
    new = _runs(r["path"], "95분에서")
    assert [style for style, _ in new] == [style for style, _ in old]
    assert [t for _, t in new] == [t.replace("41분으로 57%", "38분으로 60%") for _, t in old]
    assert r["changes"][0]["action"] == "바꿈" and r["changed"] == 1
    # 고친 문단 말고는 그대로다(빈 태그를 적는 방식만 다를 수 있음)
    strip = lambda xml: [re.sub(r"<([\w:]+)([^<>]*)></\1>", r"<\1\2/>", p) for p in re.findall(r"<hp:p .*?</hp:p>", xml, re.S)
                         if "에서" not in p or "부서에서" in p]
    assert strip(before)[1:] == strip(_xml(r["path"]))[1:]
    with ZipFile(source) as a, ZipFile(r["path"]) as b:
        assert a.namelist() == b.namelist()
        for name in a.namelist():
            if name not in (SECTION, E.PREVIEW, E.THUMBNAIL):
                assert a.read(name) == b.read(name)


def test_rewritten_sentence_does_not_scatter_old_bold(source):
    target = _find(source, "95분에서")
    r = server.edit_hwpx(source, [{"id": target["id"], "text": "ㅁ 전혀 다른 문장을 새로 적음"}])
    runs = [t for _, t in _runs(r["path"], "전혀 다른") if t]
    assert len(runs) <= 2 and "".join(runs) == "ㅁ 전혀 다른 문장을 새로 적음"


def test_source_is_untouched_and_existing_file_is_not_overwritten(source, tmp_path):
    raw = open(source, "rb").read()
    server.edit_hwpx(source, [{"find": "2026년", "replace": "2027년"}])
    assert open(source, "rb").read() == raw
    with pytest.raises(ValueError, match="이미 존재"):
        server.edit_hwpx(source, [{"find": "2026년", "replace": "2027년"}], source)


def test_find_replace_skips_paragraphs_edited_by_id(source):
    target = _find(source, "2026년 3개")
    r = server.edit_hwpx(source, [{"id": target["id"], "text": "ㅇ 2026년 5개 부서에서 운영함"}, {"find": "2026년", "replace": "2027년"}])
    texts = [p["text"] for p in server.read_hwpx(r["path"])["paragraphs"]]
    assert any("2027년 가상 계획" in t for t in texts) and any("2026년 5개" in t for t in texts)
    preview = _xml(r["path"], E.PREVIEW)
    assert "2027년 가상 계획" in preview and "2026년 가상 계획" not in preview


def test_insert_copies_shape_and_delete_removes(source):
    target, last = _find(source, "3개 부서"), _find(source, "다음 해에도")
    shape = re.search(r'<hp:p [^>]*paraPrIDRef="(\d+)"(?:(?!</hp:p>).)*?3개', _xml(source), re.S)[1]
    r = server.edit_hwpx(source, [{"after": target["id"], "texts": [" ㅇ 새 문단 하나", " ㅇ 새 문단 둘"]}, {"id": last["id"], "delete": True}])
    texts = [p["text"] for p in server.read_hwpx(r["path"])["paragraphs"]]
    at = next(i for i, t in enumerate(texts) if "3개 부서" in t)
    assert texts[at + 1:at + 3] == [" ㅇ 새 문단 하나", " ㅇ 새 문단 둘"] and not any("다음 해에도" in t for t in texts)
    assert re.search(r'paraPrIDRef="(\d+)"(?:(?!</hp:p>).)*?새 문단 둘', _xml(r["path"]), re.S)[1] == shape
    assert [c["action"] for c in r["changes"]] == ["뒤에 넣음", "뒤에 넣음", "지움"]


def test_empty_table_cell_can_be_filled(source):
    empty = next(p for p in server.read_hwpx(source, include_empty=True)["paragraphs"] if p.get("where") == "표 3행 2열(왼쪽: 교통과)")
    r = server.edit_hwpx(source, [{"id": empty["id"], "text": "71건 & 추가 <확인>"}])
    assert _find(r["path"], "71건")["text"] == "71건 & 추가 <확인>" and _find(r["path"], "71건")["where"] == empty["where"]


def test_old_values_left_elsewhere_are_reported(source):
    target = _find(source, "95분에서")
    first = server.edit_hwpx(source, [{"after": target["id"], "texts": ["작성 시간은 41분, 부서는 3개임"]}])["path"]
    r = server.edit_hwpx(first, [{"id": target["id"], "text": target["text"].replace("41분으로 57%", "38분으로 60%")}])
    left = r["old_values_left"]
    assert [item["value"] for item in left] == ["41분"]
    assert [_find(first, "작성 시간은 41분")["id"]] == left[0]["ids"]


def test_find_order_does_not_matter_and_each_paragraph_is_reported_once(source):
    target = _find(source, "2026년 3개")
    finds = [{"find": "2026년", "replace": "2027년"}, {"find": "2027년", "replace": "2028년"}]
    for edits in ([*finds, {"id": target["id"], "text": "2026년 그대로"}], [{"id": target["id"], "text": "2026년 그대로"}, *finds]):
        r = server.edit_hwpx(source, edits)
        assert len({c["id"] for c in r["changes"]}) == len(r["changes"])
        assert any(c["before"] == "2026년 가상 계획" and c["after"] == "2028년 가상 계획" for c in r["changes"])
        assert _find(r["path"], "그대로")["text"] == "2026년 그대로"


def test_growing_replacements_are_refused_quickly(source):
    for edits in ([{"find": "가", "replace": "가" * 20_000}], [{"find": "가", "replace": "가가"}] * 60):
        with pytest.raises(ValueError, match="자"):
            server.edit_hwpx(source, edits)


def test_repeated_words_and_long_numbers_stay_fast(source):
    import time
    start = time.monotonic()
    old, new = "가 나 " * 3000, "가 다 " * 3000
    text = old
    for i1, i2, added in reversed(E._changes(old, new)):
        text = text[:i1] + added + text[i2:]
    assert text == new
    assert E.VALUE.findall("1" * 20_000) == [] and E.VALUE.findall("총 1,200천원, 2027. 1. 8.까지 60 명") == ["1,200천원", "2027. 1. 8.", "60 명"]
    assert time.monotonic() - start < 5


def test_preview_picture_is_blanked(source, tmp_path):
    with ZipFile(source) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    entries[E.THUMBNAIL] = b"old picture"
    copy = tmp_path / "그림있음.hwpx"
    with ZipFile(copy, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    r = server.edit_hwpx(str(copy), [{"find": "2026년", "replace": "2027년"}])
    with ZipFile(r["path"]) as z:
        assert z.read(E.THUMBNAIL) == E.BLANK_PNG


def test_nothing_changed_saves_nothing(source):
    target = _find(source, "3개 부서")
    assert server.edit_hwpx(source, [{"id": target["id"], "text": target["text"]}]) == {"path": None, "changes": [], "changed": 0}


@pytest.mark.parametrize("edits", [
    [], [{}], ["글"], [{"id": "s0.p999", "text": "가"}], [{"id": "s0.p3", "text": "가", "delete": True}], [{"id": "s0.p3", "글": "가"}],
    [{"find": "", "replace": "가"}], [{"find": "가"}], [{"after": "s0.p1", "texts": ["가"]}], [{"id": "s0.p1", "delete": True}],
    [{"id": "s0.p3", "text": "\x00"}], [{"id": "s0.p3", "text": "가\r나"}], [{"after": "s0.p3", "texts": ["가\n나"]}], [{"id": "s0.p3", "find": "가", "text": "나"}],
])
def test_bad_edits_are_refused(source, edits):
    with pytest.raises(ValueError):
        server.edit_hwpx(source, edits)


def test_same_paragraph_twice_or_after_delete_is_refused(source):
    key = _find(source, "3개 부서")["id"]
    for edits in ([{"id": key, "text": "가"}, {"id": key, "text": "나"}], [{"id": key, "delete": True}, {"after": key, "texts": ["가"]}]):
        with pytest.raises(ValueError):
            server.edit_hwpx(source, edits)


@pytest.mark.parametrize("old, new, expected", [
    ("41분으로 줄음", "57분으로 줄음", [(0, 2, "57")]),
    ("가 나", "가 다 나", [(2, 2, "다 ")]),
    ("가 나 다", "가 다", [(2, 4, "")]),
    ("가\t나\n다", "라\t나\n마", [(0, 1, "라"), (4, 5, "마")]),
])
def test_changes_are_small(old, new, expected):
    got = E._changes(old, new)
    text = old
    for i1, i2, added in reversed(got):
        text = text[:i1] + added + text[i2:]
    assert text == new and sum(i2 - i1 for i1, i2, _ in got) == sum(i2 - i1 for i1, i2, _ in expected)
