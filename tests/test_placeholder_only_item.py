"""본문 항목(l1·l2·l3) 글이 '○○' 자리표시뿐일 때 build_document가 IndexError로 실패하던 회귀 테스트(사용자 제보).

원인: normalize()의 앞 기호 떼기(LEAD_MARK)가 '○'를 항목 기호로 보고 '○○'를 빈 글로 만들고,
pick_spacing()이 빈 줄 목록의 마지막 줄(ls[-1])을 읽었다."""
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import compose as C
from korean_report_hwpx.engine import report as R

LEVELS = ["l1", "l2", "l3"]


def _doc(lv, text):
    return {"title": "민원 담당자 교육 실시계획(안)", "date": "2027. 1. 1.", "dept": "○○과",
            "body": [{"type": "h", "text": "Ⅰ. 추진 배경"},
                     {"type": "l1", "text": "민원 담당자 60명 대상"},
                     {"type": lv, "text": text}]}


def _texts(section):
    return "".join(re.findall(r"<hp:t>([^<]*)</hp:t>", section))


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text, expected", [("○○", "○○"), ("○", "○"), ("□ ○○", "○○"), ("- ○○", "○○"), ("□ - ○○", "○○"),
                                            ("○○ ○○", "○○ ○○"), ("□ ○○ ○○", "○○ ○○"),
                                            ("○ 추진 배경", "추진 배경"), ("", ""), ("(목적)", "(목적)")])
def test_normalize_keeps_placeholder(lv, text, expected):
    assert C.normalize(text, lv) == expected


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text", ["○○", "○", "○○ ○○", "", "(목적)", "추진 배경: ○○"])
def test_render_placeholder_only(lv, text):
    c = R.ReportComposer("").render(_doc(lv, text))
    if text:
        assert text in _texts(c.section)


@pytest.mark.parametrize("doc_type", ["report", "plan"])
@pytest.mark.parametrize("lv", LEVELS)
def test_build_document_placeholder_only(tmp_path, doc_type, lv):
    def build(text, name):
        out = tmp_path / name
        r = server.build_document(_doc(lv, text), doc_type=doc_type, out_path=str(out))
        assert "error" not in r, r
        with zipfile.ZipFile(out) as z:
            return _texts(z.read("Contents/section0.xml").decode("utf-8"))

    # 부서 칸에도 '○○과'가 있어, 본문이 다른 글일 때보다 정확히 하나 더 나오는지 본다
    assert build("○○", "a.hwpx").count("○○") == build("교육", "b.hwpx").count("○○") + 1


# 띄어 쓴 같은 기호('○ ○ ○')는 항목 기호가 아니라 자리표시다: 앞쪽을 떼어 글자 수를 줄이지 않는다
SPACED = [("○ ○", "○ ○"), ("○ ○ ○", "○ ○ ○"), ("○  ○", "○  ○"), ("○\u3000○", "○\u3000○"), ("□ ○ ○", "○ ○"), ("□ - ○ ○ ○", "○ ○ ○"),
          ("○ ○○", "○○"), ("□ ○", "○"), ("□ □", "□ □")]
SYMBOLS = ["○○○", "□○○", "ㅇㅇ", "◇◇", "□", "-", "---", "·", "●●", "△△", "※", "*", "**", "**○○**", "□ **○○**", "(○○)", "(목적) ○ ○"]


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text, expected", SPACED)
def test_spaced_placeholder_kept(lv, text, expected):
    assert C.normalize(text, lv) == expected
    c = R.ReportComposer("").render(_doc(lv, text))
    assert list(c.items.values())[-1]["text"].endswith(" " + expected)


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text", SYMBOLS)
def test_symbol_only_item_kept(lv, text):
    c = R.ReportComposer("").render(_doc(lv, text))
    expected = re.sub(r"\*\*(.+?)\*\*", r"\1", text.removeprefix("□ "))
    assert list(c.items.values())[-1]["text"].endswith(" " + expected)


# 서로 다른 기호가 섞여도 글 전체가 기호면 줄이지 않는다. 떼는 것은 빈칸이 뒤따르는 한 글자 항목 기호뿐이다
MIXED = [(t, t) for t in ["○○●●", "○●", "●○", "○○△△", "○×", "○/×", "○○, ○○", "○○(○○)", "○○~○○", "○○ ●●", "○○ / ○○", "○ / ○", "○ · ○",
                          "○, ○", "● ○○", "※ ○○", "ㅇㅇ●●", "□□**○○**"]]
MIXED += [("□ ○○●●", "○○●●"), ("- ○●", "○●"), ("□ ●●", "●●"), ("□ (○○)", "(○○)"), ("- ○○ - ○○", "○○ - ○○"), ("□ ○ / ○", "○ / ○")]
# 기호 뒤에 글자·숫자가 이어지는 입력은 전과 같다
WITH_WORDS = [("□[ㅇ]", "[ㅇ]"), ("○[ㅇ]", "[ㅇ]"), ("□ ㅇㅇ과", "과"), ("□추진 배경", "추진 배경"), ("□ - 추진 배경", "추진 배경"),("□ 3개", "3개"), ("●● 현황", "●● 현황")]


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text, expected", MIXED)
def test_mixed_symbols_kept(lv, text, expected):
    assert C.normalize(text, lv) == expected
    c = R.ReportComposer("").render(_doc(lv, text))
    assert list(c.items.values())[-1]["text"].endswith(" " + expected.replace("**", ""))


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text, expected", WITH_WORDS)
def test_mark_before_words_unchanged(lv, text, expected):
    assert C.normalize(text, lv) == expected


def test_pick_spacing_empty_text():
    c = R.ReportComposer("")
    assert c.pick_spacing("", c.level("l1"), 0) == (0, 100)


# 앞 기호를 뗀 나머지에 글자·숫자가 있으면 0.14.0과 같은 결과(종전 LEAD_MARK만 뗌)
OLD_RULE_INPUTS = ["□[ㅇ]", "○[ㅇ]", "ㅇ(ㅇ) 현황", "□ ㅇㅇ과", "○○시 민원", "□ 3개", "- ㅇ 가", "◇ A안", "●● 현황", "○ 추진 배경"]


@pytest.mark.parametrize("lv", LEVELS)
@pytest.mark.parametrize("text", OLD_RULE_INPUTS)
def test_text_with_words_matches_old_rule(lv, text):
    old = C.bind_units(C.LEAD_MARK.sub("", C.DASHES.sub("-", text).strip()))
    assert C.normalize(text, lv) == old
