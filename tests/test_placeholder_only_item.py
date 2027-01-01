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


def test_pick_spacing_empty_text():
    c = R.ReportComposer("")
    assert c.pick_spacing("", c.level("l1"), 0) == (0, 100)
