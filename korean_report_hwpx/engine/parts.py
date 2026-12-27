"""한 문단의 이름표와 실제로 글을 넣을 범위. 위치는 Paragraph.text의 문자 번호이다."""

import re
from typing import NamedTuple
from unicodedata import east_asian_width

SPACE = " \u00a0\u3000"
PAD = f"[{SPACE}]*"
WORD = r"[가-힣A-Za-z0-9]+"
# '성   명', '현 근무처', '법인명(상  호)'도 쌍점까지 하나의 이름이다.
LABEL = re.compile(
    rf"(?<![가-힣A-Za-z0-9:：])(?P<name>(?:[가-힣](?:[{SPACE}]+[가-힣](?![가-힣]))+|"
    rf"[가-힣A-Za-z][가-힣A-Za-z0-9]*(?: {WORD}){{0,2}})(?:\([가-힣A-Za-z0-9{SPACE}/]+\))?)"
    rf"{PAD}[:：]$"
)
PREFIX = re.compile(r"[\s(○◦●•◆①-⑳]*(?:\d+\.\s*)?(?:[가-힣]{1,10}\s*\(\s*)?")
SEPARATOR = re.compile(r"[\s,，()○◦●•]*(?:(?:당\s*세|서명|날인|인)\)\s*)?")
SIGN = r"\((?:서명|날인|인)(?:\s*또는\s*(?:서명|날인|인))?\)"
DATE = re.compile(
    rf"(?:{PAD}(?:생년월일|작\s*성\s*일\s*자|검토일자|제출일|서기|[․·]?[가-힣]+기간 연장|[․·]?[가-힣]+ 중지)(?:{PAD}[:：])?)?"
    rf"({PAD})(?:([0-9]{{1,4}}){PAD})?년({PAD})(?:([0-9]{{1,2}}){PAD})?월"
    rf"({PAD})(?:([0-9]{{1,2}}){PAD})?일(?:({PAD})(?:([0-9]{{1,2}}){PAD})?시)?{PAD}(?:{SIGN}{PAD})?"
)
# 쌍점이 없는 줄은 실제 항목명과 서명 표시만 연달아 나오는 경우에 한한다.
BARE = re.compile(r"(?:\((성명|직위|메시지 수신할 번호|사무실|휴대전화)\)|"
                  r"(성명|전화번호|전화|주소|소속|직급|직위))")
BARE_PREFIX = re.compile(r"[\s○]*(?:(?:위 서약자|전화번호\s*[:：])\s*)?")


class Part(NamedTuple):
    name: str
    start: int
    end: int
    before_unit: bool = False


def _date_parts(text):
    pieces = re.split(r"[~～]", text)
    if len(pieces) > 2:
        return None
    out, offset = [], 0
    for index, piece in enumerate(pieces):
        indent = len(piece) - len(piece.lstrip(SPACE + "\t"))
        # 탭은 글자처럼 지우지 않는다. 마지막 탭 다음의 공백만 첫 숫자 자리로 쓴다.
        after_tab = piece.rfind("\t", 0, indent) + 1
        match = DATE.fullmatch(piece[after_tab:])
        if not match or not (match[3] or match[4]) or not (match[5] or match[6]):
            return None
        prefix = ("시작 ", "종료 ")[index] if len(pieces) == 2 else ""
        for gap, unit in ((1, "년"), (3, "월"), (5, "일"), (7, "시")):
            if match[gap] is not None and not match[gap + 1]:
                out.append(Part(prefix + unit, offset + after_tab + match.start(gap), offset + after_tab + match.end(gap), True))
        offset += len(piece) + 1
    return out


def _bare_parts(text):
    heading = re.match(r"[\s○]*전화번호\s*[:：]\s*(?=\()", text)
    labels = list(BARE.finditer(text, heading.end() if heading else 0))
    if len(labels) < 2 or not BARE_PREFIX.fullmatch(text[:labels[0].start()]):
        return []
    out = []
    for i, label in enumerate(labels):
        end = labels[i + 1].start() if i + 1 < len(labels) else len(text)
        gap = re.fullmatch(rf"([{SPACE}\t]*)(?:{SIGN}{PAD})?", text[label.end():end])
        if not gap:
            # 이미 적은 값 뒤에도 다음 이름표의 빈자리는 남는다.
            if re.fullmatch(rf"[가-힣A-Za-z0-9@._+-]+{PAD}(?:{SIGN}{PAD})?", text[label.end():end]):
                continue
            return []
        if i + 1 < len(labels) and len(gap[1]) < 2:
            return []
        out.append(Part(label[1] or label[2], label.end(), label.end() + len(gap[1].split("\t")[0])))
    return out


def locate(text):
    """빈 부분만 돌려준다. 같은 이름이 둘이거나 글 중간의 안내문이면 짐작하지 않는다."""
    text = text.rstrip("\n")
    if "\n" in text:
        return []
    if "년" in text and "월" in text and "일" in text:
        dates = _date_parts(text)
        if dates is not None:
            return dates
    labels = []
    for colon in re.finditer("[:：]", text):
        # 이름표 끝에서 역으로 찾는다. 긴 공백이나 이미 채운 긴 값도 다음 이름표를 가리지 않는다.
        end = colon.end()
        last = colon.start()
        while last and text[last - 1] in SPACE:
            last -= 1
        label = LABEL.search(text, max(0, last - 80), end)
        if label:
            labels.append(label)
    if len(labels) < 2:
        parts = _bare_parts(text)
    else:
        if not PREFIX.fullmatch(text[:labels[0].start()]):
            return []
        names = ["".join(label["name"].split()) for label in labels]
        if len(set(names)) != len(names) or {"안내", "유의사항", "근거", "참고", "작성방법", "기재방법", "작성요령"} & set(names):
            return []
        parts = []
        for i, label in enumerate(labels):
            end = labels[i + 1].start() if i + 1 < len(labels) else len(text)
            between = text[label.end():end]
            closing = text[:label.start()].rstrip().endswith("(") and between.lstrip().startswith(")")
            stamp = re.fullmatch(r"[\s]+[\U000f0000-\U000ffffd]", between)
            blank = len(between) - len(between.lstrip(SPACE))
            # 다음 이름표 앞의 빈자리는 공백 두 칸 이상이나 탭이어야 한다('구분: 대표 성명:'의 한 칸은 빈자리가 아니다).
            spaced = i + 1 == len(labels) or blank >= 2 or "\t" in between or closing or stamp
            if (SEPARATOR.fullmatch(between) or closing or stamp) and spaced:
                parts.append(Part(names[i], label.end(), label.end() + blank))
    return parts if len({p.name for p in parts}) == len(parts) else []


def replacement(text, part, value):
    """값 너비만큼의 빈 글자만 교체한다. 날짜는 단위 앞에 붙이고 탭·나머지 공백은 보존한다."""
    start, end = part.start, part.end
    width = sum(2 if east_asian_width(ch) in "WF" else 1 for ch in value)
    if part.before_unit:
        start = end
        while start > part.start and width > 0:
            start -= 1
            width -= 2 if text[start] == "\u3000" else 1
    else:
        end = start
        while end < part.end and width > 0:
            width -= 2 if text[end] == "\u3000" else 1
            end += 1
        # 공백만으로 나눈 다음 이름표가 긴 값에 붙지 않게 한다.
        remaining = part.end - end
        if remaining < 2 and text[part.end:part.end + 1].isalnum():
            value += " " * (2 - remaining)
    return start, end, value
