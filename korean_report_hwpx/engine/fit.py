"""줄 바꿈 예측과 자간 맞춤. 작성 Mia(윤승미)
한글(워드프로세서)은 어절 단위로 줄을 바꾸고, 글자 폭 = 글꼴 크기 × 글자 종류별 폭 비율 × 장평 + 자간(크기 × 자간%).
실물 HWPX의 lineseg(줄 시작 위치)로 폭 비율을 보정해 두고, 생성 시 문단마다 자간을 골라
① 줄 수를 최소로 ② 마지막 줄이 너무 짧지 않게(한두 어절 고아 줄 방지) 한다."""
import re, unicodedata
from .xml import PT

# 글자 종류별 폭(em). 보정값은 calibrate()로 갱신
W = {"hangul": 1.0, "space": 0.5, "digit": 0.5, "latin": 0.5, "upper": 0.62, "narrow": 0.3, "punct": 0.5, "wide": 1.0}
NARROW = set(".,:;'\"`!|()[]{}‘’“”")
MIDDOT = set("·‧ㆍ")


def kind(ch):
    if ch == " ": return "space"
    if "가" <= ch <= "힣" or "ㄱ" <= ch <= "ㆎ": return "hangul"
    if ch.isdigit(): return "digit"
    if "a" <= ch <= "z": return "latin"
    if "A" <= ch <= "Z": return "upper"
    if ch in MIDDOT: return "middot"
    if ch in NARROW: return "narrow"
    if ch in "□■○●◦◯〇ㅇ◇◆❍※①②③④⑤⑥⑦⑧⑨⑩▪▶►☞→←↑↓「」『』《》〈〉【】": return "wide"  # 기호·괄호는 전각(1칸)
    if unicodedata.east_asian_width(ch) in "WF": return "wide"
    return "punct"


SP_PROP = True   # 자간을 글자 폭에 비례로 적용(한글 실측 줄 배치와 더 맞음, scripts/calibrate_widths.py)


def width(s, pt, spacing, ratio=100, w=W):
    """글자 폭 합(HWPUNIT). 자간은 글자 폭의 spacing% (SP_PROP) — 한글 2020 맥 실측 lineseg 대조로 정함."""
    em = pt * PT  # HWPUNIT (1pt = 100)
    g = lambda c: w.get(kind(c), w.get("narrow", 0.35) if kind(c) == "middot" else 0.5)
    if SP_PROP: return sum(em * g(c) * ratio / 100 * (1 + spacing / 100) for c in s)
    return sum(em * (g(c) * ratio / 100 + spacing / 100) for c in s)


def wrap(text, pt, spacing, first_w, rest_w, ratio=100, w=W, keep_word=True):
    """줄 바꿈 → 각 줄 문자열 목록. keep_word=어절 단위(KEEP_WORD), False=한글 글자 단위(BREAK_WORD, 라틴 단어는 유지)."""
    words = re.split(r"(?<= )", text) if keep_word else re.findall(r"[A-Za-z0-9]+ ?|. ?", text)
    lines, cur, limit = [], "", first_w
    for wd in words:
        content = wd.rstrip(" ")
        if cur:
            if not content or width(cur + content, pt, spacing, ratio, w) <= limit:
                cur += wd
                continue
            lines.append(cur)
            limit = rest_w
        # 새 줄에서도 넘치는 어절만 글자 단위로 나눈다. 끝 공백은 마지막 조각에 둔다.
        start = 0
        text_end = len(content)
        while start + 1 < text_end:
            # Exponential probing bounds the search by one line's width.
            low, high = 1, 2
            remaining = text_end - start
            while high < remaining and width(wd[start:start + high], pt, spacing, ratio, w) <= limit:
                low, high = high, high * 2
            high = min(high, remaining)
            if high == remaining and width(wd[start:text_end], pt, spacing, ratio, w) <= limit:
                break
            while low < high:
                middle = (low + high + 1) // 2
                if width(wd[start:start + middle], pt, spacing, ratio, w) <= limit:
                    low = middle
                else:
                    high = middle - 1
            lines.append(wd[start:start + low])
            start += low
            limit = rest_w
        cur = wd[start:]
    if cur: lines.append(cur)
    return lines


def calibrate(samples, grid=None):
    """samples: [(text, pt, spacing, ratio, first_w, rest_w, 실제 줄 시작 위치 목록)] → 맞춘 비율 W와 일치율."""
    import itertools
    grid = grid or {"space": [0.25, 0.3, 0.33, 0.4, 0.5], "digit": [0.5, 0.55, 0.6], "narrow": [0.25, 0.3, 0.35, 0.5]}
    best = (-1, None)
    for vals in itertools.product(*grid.values()):
        w = dict(W); w.update(dict(zip(grid, vals))); ok = 0
        for text, pt, sp, ra, fw, rw, starts, kw, *_ in samples:
            ls = wrap(text, pt, sp, fw, rw, ra, w, kw)
            pos, acc = [], 0
            for l in ls: pos.append(acc); acc += len(l)
            ok += pos == starts
        if ok > best[0]: best = (ok, w)
    return best[1], best[0] / max(1, len(samples))
