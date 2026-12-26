from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine import fit
from korean_report_hwpx.server import build_document
from scripts.fit_calibration import calibrate


@pytest.mark.parametrize(("text", "first", "rest", "expected"), [
    ("가나다라마바", 2000, 2000, ["가나", "다라", "마바"]),
    ("가나다라마바", 1000, 3000, ["가", "나다라", "마바"]),
    ("가나다라마바", 3000, 1000, ["가나다", "라", "마", "바"]),
    ("가나다", 500, 2000, ["가", "나다"]),
    ("가나다  ", 500, 500, ["가", "나", "다  "]),
    ("ab12cd345", 2000, 1500, ["ab12", "cd3", "45"]),
    ("가나다  라 마 ", 2000, 3000, ["가나", "다  라 ", "마 "]),
    (" 가 나다라 ", 2500, 2000, [" 가 ", "나다", "라 "]),
    ("가나 다라 마", 3500, 3500, ["가나 ", "다라 마"]),
    ("", 2000, 2000, []),
    ("   ", 500, 500, ["   "]),
])
def test_wrap_preserves_words_and_spaces(text, first, rest, expected):
    lines = fit.wrap(text, 10, 0, first, rest)
    assert lines == expected
    assert "".join(lines) == text


def test_break_word_keeps_latin_digits_together_when_they_fit():
    text = "ab123가ab12"
    assert fit.wrap(text, 10, 0, 1500, 2000, keep_word=False) == ["ab1", "23가", "ab12"]


def test_calibrate_uses_first_word_line_starts():
    sample = ("가나다라마바", 10, -10, 80, 1080, 1620, [0, 2, 5], True)
    widths, score = calibrate([sample], {"hangul": [1.0, 0.75]})
    assert score == 1
    assert widths["hangul"] == 0.75


def test_exact_fit_uses_calibrated_width():
    line = "가" * 20
    limit = fit.width(line, 10, -9, ratio=97)
    assert fit.wrap(line + "나", 10, -9, limit, limit, ratio=97) == [line, "나"]


def test_official_table_wraps_unspaced_cell(tmp_path):
    identifier = "가나다라마바" * 12
    doc = {
        "org": "시청", "to": "수신 기관", "sender": "시장", "title": "자료 식별자 안내",
        "approval": {"drafter": {"title": "주무관"}, "approver": {"title": "시장"}},
        "body": [{"type": "table", "rows": [["구분", "자료 식별자"], ["접수", identifier]]}],
    }
    result = build_document(doc, "official", out_path=str(tmp_path / "official.hwpx"))
    with ZipFile(result["hwpx"]) as hwpx:
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
        header = ET.fromstring(hwpx.read("Contents/header.xml"))
    paragraph = next(p for p in section.findall(".//{*}tc/{*}subList/{*}p")
                     if "".join(p.itertext()) == identifier)
    style = paragraph.get("paraPrIDRef")
    align = header.find(f".//{{*}}paraPr[@id='{style}']/{{*}}align")
    assert align.get("horizontal") == "JUSTIFY"
