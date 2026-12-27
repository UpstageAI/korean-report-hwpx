from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine import hancom, polish, report


def paragraph(p_attrs, second_line_attrs):
    return (
        f'<hp:p {p_attrs}><hp:run><hp:t>기록물 이관계획</hp:t></hp:run>'
        '<hp:linesegarray><hp:lineseg textpos="0" vertpos="0"/>'
        f'<hp:lineseg {second_line_attrs}/></hp:linesegarray></hp:p>'
    )


@pytest.mark.parametrize("p_attrs", ['id="12" styleIDRef="0"', 'styleIDRef="0" id="12"'])
@pytest.mark.parametrize("line_attrs", ['textpos="7" vertpos="800"', 'vertpos="800" textpos="7"'])
def test_score_same_two_lines_in_any_attribute_order(p_attrs, line_attrs):
    assert polish.score(paragraph(p_attrs, line_attrs), "12") == (1, 1, 2)


def test_score_distinguishes_adjacent_paragraphs_and_missing_id():
    section = (
        paragraph('id="120"', 'textpos="7"')
        + '<hp:p styleIDRef="0" id="2"/>'
        + paragraph('styleIDRef="0" id="12"', 'vertpos="800" textpos="4"')
    )
    assert polish.score(section, "1") is None
    assert polish.score(section, "2") == (0, 0, 0)
    assert polish.score(section, "12") == (0, 0, 2)
    assert polish.score(section, "120") == (1, 1, 2)


def test_polish_uses_reordered_line_positions_to_choose_spacing(monkeypatch, tmp_path):
    spacing_trials = []

    def build(org, doc, dst, override):
        spacing = override.get("12", (0, 100))
        spacing_trials.append(spacing)
        return SimpleNamespace(items={"12": {"sp": spacing}})

    def layout(dst):
        start = 7 if spacing_trials[-1] == (0, 100) else 4
        return paragraph('styleIDRef="0" id="12"', f'vertpos="800" textpos="{start}"')

    monkeypatch.setattr(polish, "IS_MAC", True)
    monkeypatch.setattr(hancom, "layout", layout)
    dst = tmp_path / "report.hwpx"
    assert polish.polish("", {}, dst, build=build) == (dst, {"12": (-1, 100)}, {})
    assert spacing_trials == [(0, 100), (-1, 100), (-1, 100)]


def test_auto_override_saves_word_spacing(tmp_path):
    sentence = "기록물 이관 계획을 확인하고 담당 부서에 처리 결과를 제출한다."
    text = f"{sentence} {sentence}"
    doc = {"title": "기록물 이관", "body": [{"type": "p", "text": text}]}
    paragraph_id, = report.compose("", doc, None).items
    dst = tmp_path / "word-spacing.hwpx"
    report.compose("", doc, dst, override={paragraph_id: (0, 100, "auto")})

    with ZipFile(dst) as package:
        header = ET.fromstring(package.read("Contents/header.xml"))
        section = ET.fromstring(package.read("Contents/section0.xml"))
    paragraph = section.find(f".//{{*}}p[@id='{paragraph_id}']")
    run = next(r for r in paragraph.findall("{*}run") if r.findtext("{*}t") == text)
    char = header.find(f".//{{*}}charPr[@id='{run.get('charPrIDRef')}']")
    para = header.find(f".//{{*}}paraPr[@id='{paragraph.get('paraPrIDRef')}']")
    assert char.find("{*}spacing").get("hangul") == "-6"
    assert char.find("{*}ratio").get("hangul") == "100"
    assert para.find("{*}breakSetting").get("breakNonLatinWord") == "BREAK_WORD"
