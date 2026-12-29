"""받은 서식에서 이름표 뒤의 왼쪽 탭을 원래 정렬 위치에 맞춘다."""

from bisect import bisect_right
from functools import cached_property

from .fit import kind
from .form import HEAD_NS, PARAGRAPH_NS, _glyph_width, _number


class TabLayout:
    def __init__(self, document):
        self.document = document
        self.widths = {}

    @cached_property
    def styles(self):
        return (self.document._styles("paraProperties", "paraPr"),
                self.document._styles("tabProperties", "tabPr"))

    def stops(self, paragraph):
        paragraphs, tabs = self.styles
        style = paragraphs.get(paragraph.element.getAttribute("paraPrIDRef"))
        tab = tabs.get(style.getAttribute("tabPrIDRef")) if style is not None else None
        items = tab.getElementsByTagNameNS(HEAD_NS, "tabItem") if tab is not None else []
        # HwpUnitChar의 case와 이전 판의 default가 함께 있으면 현대 단위의 위치만 쓴다.
        items = [item for item in items if item.hasAttribute("unit")] or items
        section = paragraph.element.ownerDocument.getElementsByTagNameNS(PARAGRAPH_NS, "secPr")
        props = next(iter(section), None)
        interval = _number(props, "tabStopVal") or _number(props, "tabStop") or 4000
        positions = sorted({_number(item, "pos") for item in items if _number(item, "pos") > 0})
        supported = all(item.getAttribute("type") in ("", "LEFT") and
                        item.getAttribute("unit") in ("", "HWPUNIT") for item in items)
        if props is not None and props.getAttribute("tabStopUnit") not in ("", "HWPUNIT"):
            supported = False
        return positions, interval if interval > 0 else 4000, supported

    def glyph(self, home):
        key = home.parentNode.getAttribute("charPrIDRef")
        if key not in self.widths:
            self.widths[key] = _glyph_width(self.document._char_styles.get(key))
        return self.widths[key]


# 글자 폭 추정과 실제 그리기의 차이로 탭 칸이 갈릴 수 있는 거리(HWPUNIT, 1.5pt).
# 한글(맥)에서 값 끝이 추정으로 탭 위치를 0.04pt 넘은 줄은 다음 탭으로 넘어가지 않았고(별지27 법인명),
# 6.84pt 넘은 줄은 넘어갔다(별지13 생년월일). 이 거리 안에서 넘은 탭은 넘지 않은 것으로 보고 원래 탭을 둔다.
EDGE = 150
# 폭 추정이 한글과 맞는 글자 종류. 공개 서식 탭 줄에서 한글 값은 렌더러 실측과 0.3pt 안에서 맞았다.
SURE = frozenset({"hangul", "space", "wide"})
# 그 밖의 글자는 실제 폭이 추정보다 넓다. 별지13 '1990-03-15'(추정 51.5pt)가 렌더러에서 61.0pt로 18% 넓었고,
# 한글에서도 같은 쪽으로 밀렸다.
SLACK = 0.18


def _next_stop(x, stops, interval):
    index = bisect_right(stops, x)
    return stops[index] if index < len(stops) else (int(x // interval) + 1) * interval


def _line_width(paragraph):
    """저장된 줄 배치가 한 줄뿐이면 그 줄의 너비, 아니면 None."""
    lines = [line for layout in paragraph.element.childNodes
             if layout.nodeType == layout.ELEMENT_NODE and layout.localName == "linesegarray"
             for line in layout.childNodes if line.nodeType == line.ELEMENT_NODE and line.localName == "lineseg"]
    return _number(lines[0], "horzsize") or None if len(lines) == 1 else None


def balance(layout, paragraph, changes):
    """원문 좌표로 편집을 따라가며 넘은 탭을 뺀다. 보관된 탭 폭도 남은 거리로 갱신한다.

    셋째 값(steady)은 저장된 줄 배치를 그대로 둬도 되는지다. 줄 배치가 있으면 탭의 저장된 폭대로 그리고,
    지우면 탭 위치를 다시 계산해 뒤 이름표가 원본보다 몇 pt 옮겨진다(별지13 위임장, 한글·렌더러에서 같음).
    그래서 탭 뒤 글자가 모두 원래 자리에 있고 줄이 한 줄 안에 들 때만 True다.
    탭 앞에 넣은 숫자·영문·문장부호의 폭 추정 오차가 EDGE에 이르면 False다. 이런 글자는 실제 폭이 추정보다
    넓어서 저장된 탭 폭을 쓰면 뒤 이름표가 밀린다(별지13 생년월일 '1990-03-15': 한글·렌더러 모두 약 10pt).
    13pt에서 이런 글자 두 개부터 지운다. 마지막 탭 뒤의 값(전화번호 '000-…')은 뒤 이름표를 옮기지 않는다."""
    text = paragraph.text
    places = [place for _, place in changes]
    if "\t" not in text:
        return places, [], False
    last_letter = next((i for i in range(len(text) - 1, -1, -1) if text[i].isalnum()), -1)
    targets = {part.end: part.name for part, _ in changes if part.end < last_letter
               and text[part.end] == "\t" and not part.before_unit}
    limit = _line_width(paragraph)
    steady = limit is not None
    stops, interval, supported = layout.stops(paragraph)
    visible = [slot for slot in paragraph.slots if slot.char]
    insertions = {start: (end, value) for start, end, value in places}
    old_x = new_x = 0.0
    i = skip = 0
    warnings = []
    lost = False   # 앞 이름표의 탭을 못 맞추면 그 뒤 글자의 위치는 추정할 수 없다.
    uncertain = 0.0   # 넣은 숫자·영문 등의 폭 추정 오차 합(HWPUNIT)
    while i < len(visible):
        if i in insertions:
            skip, value = insertions[i]
            # 바꾸는 공백이 여러 글자 모양에 걸치면 Paragraph.replace와 같은 모양을 쓴다.
            home = paragraph.insertion_home(visible, i, skip)
            new_x += sum(map(layout.glyph(home), value))
            glyph = layout.glyph(home)
            uncertain += sum(SLACK * glyph(ch) for ch in value if kind(ch) not in SURE)
        slot = visible[i]
        if slot.char != "\t":
            width = layout.glyph(slot.home)(slot.char)
            old_x += width
            if i >= skip:
                new_x += width
            i += 1
            continue
        start = i
        aligned = new_x == old_x
        if uncertain >= EDGE:
            steady = False   # 이 탭 뒤 글자의 실제 자리는 추정과 1.5pt 넘게 다를 수 있다.
        if abs(new_x - old_x) >= 1 and start not in targets:
            steady = False   # 저장된 탭 폭으로는 뒤 글자가 옮겨진다.
        ends = []
        while i < len(visible) and visible[i].char == "\t":
            cached = _number(visible[i].node, "width")
            old_x = old_x + cached if cached > 0 else _next_stop(old_x, stops, interval)
            ends.append(old_x)
            i += 1
        if start in targets and lost:
            steady = False
            warnings.append(f"{paragraph.key}: {targets[start]} — 앞 이름표의 탭 위치를 맞추지 못해 이 이름표의 탭도 원래대로 두었습니다.")
        elif start in targets:
            # 실제 탭 요소의 width가 있으면 원본 글꼴로 저장된 거리다.
            passed = bisect_right(ends, new_x)
            # 글자가 바로 이어지면 다음번에 뒤 이름표의 이름을 복원할 수 없다.
            joins_label = passed == len(ends) and i < len(text) and text[i].isalnum()
            if supported and new_x <= ends[-1] and not joins_label:
                # 추정으로만 겨우 넘은 탭(값 끝이 탭 위치와 꼭 같은 0 포함): 한글은 넘기지 않으므로 탭을 그대로 두고
                # 탭 위치를 다시 계산하게 한다. 탭 위치 바로 앞에서 끝나면(아래) 남은 폭만 줄여 같은 자리에 둔다.
                if passed and new_x - ends[passed - 1] < EDGE:
                    steady = False
                    warnings.append(f"{paragraph.key}: {targets[start]} — 채운 값의 끝이 탭 위치와 거의 같아, "
                                    "보는 프로그램에 따라 뒤 이름표가 탭 한 칸 옮겨 보일 수 있습니다.")
                    new_x = old_x
                    continue
                if passed:
                    places.append((start, start + passed, ""))
                if passed < len(ends):
                    node = visible[start + passed].node
                    if node is not None and node.hasAttribute("width"):
                        node.setAttribute("width", str(max(1, round(ends[passed] - new_x))))
                    else:
                        steady = False
                # 값 끝이 탭 위치와 거의 같으면 글자 폭을 조금 다르게 재는 프로그램에서 뒤 이름표가 탭 한 칸 옮겨진다.
                if any(abs(end - new_x) < EDGE for end in ends):
                    warnings.append(f"{paragraph.key}: {targets[start]} — 채운 값의 끝이 탭 위치와 거의 같아, "
                                    "보는 프로그램에 따라 뒤 이름표가 탭 한 칸 옮겨 보일 수 있습니다.")
                new_x = old_x
                continue
            warnings.append(f"{paragraph.key}: {targets[start]} — 뒤 이름표의 탭 위치를 맞출 수 없어 원래 탭을 유지했습니다.")
            lost = True
            steady = False
        if aligned:
            new_x = old_x
        else:
            for _ in ends:
                new_x = _next_stop(new_x, stops, interval)
    # 마지막 탭 뒤의 값은 줄 끝만 늘린다. 한 줄 안에 들어야 저장된 줄 배치가 맞다.
    if steady and new_x > old_x and new_x > limit:
        steady = False
    return places, warnings, steady
