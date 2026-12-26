"""개발용, 패키지에 들어가지 않음. 예시 HWPX의 문단·표와 글자 서식을 읽는다."""
import re

from korean_report_hwpx.engine.hwpx_doc import Hwpx as Document, _without_tables, balanced


class Hwpx(Document):
    def __init__(self, path):
        super().__init__(path)
        self._fonts = {lang: dict(re.findall(r'<hh:font id="(\d+)" face="([^"]+)"', blk))
                       for lang, blk in re.findall(r'<hh:fontface lang="(\w+)".*?>(.*?)</hh:fontface>', self.header, re.S)}

    def paragraphs(self):
        """최상위 문단의 시작·끝 위치와 XML을 돌려준다."""
        return balanced(self.section, "p")

    def char(self, cid):
        m = re.search(r'<hh:charPr id="%s"[^>]*>.*?</hh:charPr>' % cid, self.header, re.S)
        if not m: return {}
        s = m.group(0)
        g = lambda pat, d=None: (re.search(pat, s) or [None, d])[1]
        return {"pt": int(g(r'height="(\d+)"', 1000)) / 100, "font": self._fonts.get("HANGUL", {}).get(g(r'<hh:fontRef hangul="(\d+)"', "0")),
                "spacing": int(g(r'<hh:spacing hangul="(-?\d+)"', 0)), "ratio": int(g(r'<hh:ratio hangul="(\d+)"', 100)),
                "bold": "<hh:bold" in s, "color": g(r'textColor="([^"]+)"')}

    def para(self, pid):
        m = re.search(r'<hh:paraPr id="%s"[^>]*>.*?</hh:paraPr>' % pid, self.header, re.S)
        if not m: return {}
        s = m.group(0)
        g = lambda pat, d=None: (re.search(pat, s) or [None, d])[1]
        return {"align": g(r'horizontal="(\w+)"'), "line": int(g(r'<hh:lineSpacing type="\w+" value="(\d+)"', 160)),
                "indent": int(g(r'<hc:intent value="(-?\d+)"', 0)), "left": int(g(r'<hc:left value="(-?\d+)"', 0)),
                "prev": int(g(r'<hc:prev value="(-?\d+)"', 0)), "next": int(g(r'<hc:next value="(-?\d+)"', 0))}

    @staticmethod
    def ids(p):
        pp = re.search(r'paraPrIDRef="(\d+)"', p).group(1)
        runs = re.findall(r'<hp:run charPrIDRef="(\d+)"[^>]*>(.*?)</hp:run>', _without_tables(p), re.S)
        # 글자가 가장 많은 조각의 글자 모양 = 대표
        best = max(runs, key=lambda r: len(Hwpx.text(r[1])), default=(None, ""))
        return pp, best[0]


def first_tbl(x):
    """첫 최상위 표 xml."""
    b = balanced(x, "tbl")
    return b[0][2] if b else None


def cells_of(tbl):
    """표의 직속 칸들(중첩 표 안 칸 제외): 표 안의 최상위 tr → 각 tr의 최상위 tc."""
    inner = tbl[tbl.index(">") + 1:]
    return [c for *_, tr in balanced(inner, "tr") for *_, c in balanced(tr[tr.index(">") + 1:], "tc")]


def rows_of(tbl):
    inner = tbl[tbl.index(">") + 1:]
    return [tr for *_, tr in balanced(inner, "tr")]


def tcs_of(tr):
    return [c for *_, c in balanced(tr[tr.index(">") + 1:], "tc")]


def paras_of(cell):
    """칸 안 직속 문단(subList 안 최상위 hp:p)."""
    sl = cell[cell.index("<hp:subList"):] if "<hp:subList" in cell else cell
    sl = sl[sl.index(">") + 1:]
    return [p for *_, p in balanced(sl, "p")]
