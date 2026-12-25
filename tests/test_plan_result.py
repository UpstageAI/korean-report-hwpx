"""계획서·결과보고: 일정표·예산표·정산표·사진 블록과 구성 점검."""
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import plans as PL


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    return tmp_path


def _section(path):
    with zipfile.ZipFile(path) as z:
        return z.read("Contents/section0.xml").decode()


def _rows(block):
    expanded, warnings, _ = PL.expand({"body": [block]})
    return expanded["body"][1]["rows"], warnings


@pytest.mark.parametrize("name", ["plan", "계획서", "result", "결과보고", "결과보고서"])
def test_guide_has_blocks_and_one_example(name):
    kind = PL.variant(name)
    g = server.get_writing_guide(name)
    assert PL.RULES[kind] in g["guide"] and "[1쪽 보고서]" not in g["guide"]
    assert f"example_{kind}" in g and "example_report" not in g
    assert {"schedule", "budget", "settlement", "photos"} <= set(g["schema"]["블록"])


@pytest.mark.parametrize("kind", ["plan", "result"])
def test_example_builds_without_warnings(out, kind):
    r = server.build_document(PL.EXAMPLES[kind], kind, export_markdown=True)
    assert r["warnings"] == [] and r["문서종류"] == PL.LABELS[kind] and r["doc_type"] == "report"
    text = _section(r["hwpx"])
    assert ("2,400" in text) and ("■" in text if kind == "plan" else "99.2%" in text and "1회차 교육" in text)


def test_plain_report_guide_and_checks_are_unchanged():
    g = server.get_writing_guide("report")
    assert "example_report" in g and "schedule" not in g["schema"]["블록"] and "[1쪽 보고서]" in g["guide"]
    doc = {"title": "가상 보고", "body": [{"type": "l1", "text": "가상 내용임"}]}
    assert server.check_structure(doc, "report")["warnings"] == []


def test_schedule_marks_ranges_and_lists():
    rows, _ = _rows({"type": "schedule", "periods": ["1월", "2월", "3월", "1~2주"], "items": [
        {"task": "가", "when": "1월~3월"}, {"task": "나", "when": ["1월", "3월"]}, {"task": "다", "when": "1~2주"}]})
    assert rows == [["추진 내용", "1월", "2월", "3월", "1~2주"], ["가", "■", "■", "■", ""], ["나", "■", "", "■", ""], ["다", "", "", "", "■"]]


@pytest.mark.parametrize("when", ["4월", "3월~1월", "1월~2월~3월"])
def test_schedule_rejects_unknown_period(when):
    with pytest.raises(ValueError, match="when"):
        PL.expand({"body": [{"type": "schedule", "periods": ["1월", "2월", "3월"], "items": [{"task": "가", "when": when}]}]})


def test_budget_sums_and_checks_basis():
    rows, warnings = _rows({"type": "budget", "unit": "천원", "total": 9999, "items": [
        {"item": "수당", "basis": "150,000원×15명", "amount": 2250},
        {"item": "오찬", "basis": "29,500원×26명", "amount": "7,670"},
        {"item": "임차", "basis": "견적서 기준", "amount": 100}]})
    assert rows[-1] == ["계", "", "10,020"]
    assert len(warnings) == 2
    assert "767천원인데 금액은 7,670천원" in warnings[0] and "항목 합계는 10,020천원" in warnings[1]


@pytest.mark.parametrize("basis, won", [
    ("150,000원×15명", 2_250_000), ("30만원 x 2명 x 3회", 1_800_000), ("35명 x 6,000원", 210_000), ("1.5백만원×2개월", 3_000_000),
    ("150,000원×15명+100원", None), ("100원×200원", None), ("1,000원×10%", None), ("견적서 기준", None), ("3명×2회", None),
    ("1,000원×2만명", None), ("500원×3천부", None), ("10,000원×2만", None), ("50,000원×10만원권", None), ("5백만원×2회", 10_000_000),
])
def test_basis(basis, won):
    assert PL._basis_won(basis) == won


def test_settlement_rates_and_overrun():
    rows, warnings = _rows({"type": "settlement", "items": [
        {"item": "가", "budget": 1000, "spent": 333}, {"item": "나", "budget": 0, "spent": 0}, {"item": "다", "budget": 100, "spent": 150}]})
    assert rows[1:] == [["가", "1,000", "333", "33.3%", "667"], ["나", "0", "0", "-", "0"], ["다", "100", "150", "150.0%", "-50"],
                        ["계", "1,100", "483", "43.9%", "617"]]
    assert len(warnings) == 1 and "예산액보다 많음" in warnings[0]


@pytest.mark.parametrize("amount", [None, True, "많음", "1e30", "1e-20", float("nan")])
def test_amount_must_be_a_number(amount):
    with pytest.raises(ValueError, match="금액"):
        PL.expand({"body": [{"type": "budget", "items": [{"item": "가", "amount": amount}]}]})


@pytest.mark.parametrize("budget, spent", [(-100, 50), (100, -1)])
def test_settlement_rejects_negative_amounts(budget, spent):
    with pytest.raises(ValueError, match="0 이상"):
        PL.expand({"body": [{"type": "settlement", "items": [{"item": "가", "budget": budget, "spent": spent}]}]})


@pytest.mark.parametrize("periods", ["1~3월", 3, None, []])
def test_periods_must_be_a_list(periods):
    with pytest.raises(ValueError, match="periods"):
        PL.expand({"body": [{"type": "schedule", "periods": periods, "items": [{"task": "가", "when": "1월"}]}]})


def test_photo_paths_are_checked_for_every_document_type():
    from korean_report_hwpx.structure_limits import validate_structure
    seen = []
    validate_structure({"body": [{"type": "photos", "items": [{"path": "/가상/a.png"}, {"caption": "빈칸"}]}]}, seen.append)
    assert seen == ["/가상/a.png"]
    seen.clear()
    validate_structure(PL.expand({"body": [{"type": "photos", "items": [{"path": "/가상/a.png", "caption": "가"}]}]})[0], seen.append)
    assert seen == ["/가상/a.png"]
    with pytest.raises(ValueError):
        validate_structure({"body": [{"type": "photos", "items": ["글"]}]})


def test_long_photo_caption_grows_the_row(out):
    def height(caption):
        r = server.build_document({"title": "가상", "body": [{"type": "photos", "items": [{"caption": caption}]}]}, "report")
        return int(re.search(r'rowCnt="2" colCnt="2".*?<hp:sz width="\d+" widthRelTo="ABSOLUTE" height="(\d+)"', _section(r["hwpx"]), re.S)[1])
    short, long = height("개회식"), height("본관 3층 대회의실에서 열린 1회차 교육의 개회식과 강사 소개, 이어진 실습 장면을 담은 사진")
    assert long - short >= 1100 * 1.3


def test_missing_sections_are_reported_and_blocks_count_as_sections():
    doc = {"title": "가상 계획(안)", "body": [{"type": "l1", "text": "가상 사업을 추진하고자 함"}]}
    w = server.check_structure(doc, "plan")["warnings"]
    assert [re.search("'(.*?)'", x)[1] for x in w] == [name for name, _ in PL.SECTIONS["plan"]]
    doc["body"].append({"type": "schedule", "title": "기간별 할 일", "periods": ["1월"], "items": [{"task": "가", "when": "1월"}]})
    assert not any("추진 일정" in x for x in server.check_structure(doc, "plan")["warnings"])


def test_blocks_work_in_appendix_and_input_is_not_changed():
    block = {"type": "settlement", "items": [{"item": "가", "budget": 10, "spent": 5}]}
    doc = {"title": "가상", "body": [{"type": "l1", "text": "가상 내용임"}], "appendix": [{"title": "붙임 1", "heading": "정산", "body": [block]}]}
    r = server.check_structure(doc, "report")
    assert r["warnings"] == [] and doc["appendix"][0]["body"] == [block]


def test_photos_embed_pictures_and_keep_empty_slots(out, tmp_path):
    from pathlib import Path
    import struct
    import zlib
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x88\x88\x88" * 40 for _ in range(30))
    png = Path(tmp_path / "가상.png")
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 40, 30, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    doc = {"title": "가상 결과", "body": [{"type": "photos", "title": "현장 사진", "items": [
        {"path": str(png), "caption": "개회식"}, {"caption": "실습"}, {"caption": "폐회식"}]}]}
    r = server.build_document(doc, "report")
    section = _section(r["hwpx"])
    assert section.count("<hp:pic ") == 1 and 'rowCnt="4" colCnt="2"' in section
    assert all(name in section for name in ("개회식", "실습", "폐회식", "현장 사진"))
    # 저장된 구조로 다시 만들어도 같은 사진 칸이 나온다
    again = server.build_document(r["structure"], "report")
    assert _section(again["hwpx"]).count("<hp:pic ") == 1
    doc["body"][0]["items"][0]["path"] = str(tmp_path / "없음.png")
    with pytest.raises(ValueError, match="그림 파일"):
        server.check_structure(doc, "report")
