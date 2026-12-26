"""HWPX 읽기 기본기 (자체 엔진). 작성 Mia(윤승미)
크기 한도를 검사해 HWPX의 본문과 머리 XML을 읽고, 중첩 표를 구분해 텍스트를 추출한다.
문단·표·모양 분석 도우미(개발용)는 scripts/hwpx_inspect.py에 있다."""
import html
import re
from zipfile import ZipFile

from .zip_limits import read_entries

T_RE = re.compile(r"<hp:t\b[^>]*>(.*?)</hp:t>|<hp:t\s*/>", re.S)


class Hwpx:
    def __init__(self, path):
        with ZipFile(path) as archive:
            _, data = read_entries(archive)
        self.header = data["Contents/header.xml"].decode("utf-8")
        self.section = data["Contents/section0.xml"].decode("utf-8")

    @staticmethod
    def text(p, tables=False):
        """본문 텍스트 추출. <hp:tab>은 공백 한 칸으로 읽는다(<hp:nbSpace/>와 같은 방식)."""
        body = p if tables else _without_tables(p)
        parts = []
        for m in T_RE.finditer(body):
            s = m.group(1) or ""
            s = s.replace("<hp:nbSpace/>", " ")          # 묶음 빈칸 → 일반 공백
            s = re.sub(r"<hp:tab\b[^>]*/>", " ", s)     # 탭 요소 → 공백 한 칸
            s = re.sub(r"<[^>]+>", "", s)               # 나머지 태그 제거
            parts.append(html.unescape(s))
        return "".join(parts)


def balanced(x, tag):
    """중첩을 고려해 최상위 <hp:tag> 요소들만 [(시작, 끝, xml)] 로."""
    out, depth, start = [], 0, None
    for m in re.finditer(r"<hp:%s\b[^>]*?(/?)>|</hp:%s>" % (tag, tag), x):
        if m.group(0).startswith("</"):
            depth -= 1
            if depth == 0: out.append((start, m.end(), x[start:m.end()]))
        elif m.group(1) == "/":
            if depth == 0: out.append((m.start(), m.end(), m.group(0)))
        else:
            if depth == 0: start = m.start()
            depth += 1
    return out


def _without_tables(xml):
    """최상위 표 사이의 본문 조각을 원래 순서로 잇는다."""
    if "<hp:tbl" not in xml:
        return xml
    parts = []
    cursor = 0
    for start, end, _ in balanced(xml, "tbl"):
        parts.append(xml[cursor:start])
        cursor = end
    parts.append(xml[cursor:])
    return "".join(parts)
