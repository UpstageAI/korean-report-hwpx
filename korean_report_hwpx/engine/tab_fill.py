"""받은 서식에서 이름표 뒤의 왼쪽 탭을 원래 정렬 위치에 맞춘다."""

from bisect import bisect_right
from functools import cached_property

from .fit import W, kind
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

    @cached_property
    def latin_faces(self):
        """영문 글꼴 번호 → 글꼴 이름."""
        faces = {}
        for group in _children_of(self.document._style_header, "refList", "fontfaces", "fontface"):
            if group.getAttribute("lang") == "LATIN":
                faces.update({font.getAttribute("id"): font.getAttribute("face") for font in _children_of(group, "font")})
        return faces

    def value_width(self, home, value):
        """넣은 값의 폭과, 폭을 모르는 글자의 오차 어림(HWPUNIT)."""
        glyph = self.glyph(home)
        style = self.document._char_styles.get(home.parentNode.getAttribute("charPrIDRef"))
        refs = [child for child in (style.childNodes if style is not None else ())
                if child.nodeType == child.ELEMENT_NODE and child.localName == "fontRef"]
        face = self.latin_faces.get(refs[0].getAttribute("latin"), "") if refs else ""
        factors = FIXED if face in FIXED_FACES else FACTORS.get(face, {})
        width = unsure = 0.0
        for ch in value:
            base = glyph(ch)
            sort = kind(ch)
            factor = 1.0 if sort in SURE else factors.get(ch, factors.get(sort))
            if factor is None:
                factor = 1.0
                unsure += SLACK * base
            width += base * factor
        return width, unsure


# 글자 폭 추정과 실제 그리기의 차이로 탭 칸이 갈릴 수 있는 거리(HWPUNIT, 1.5pt).
# 한글(맥)에서 값 끝이 추정으로 탭 위치를 0.04pt 넘은 줄은 다음 탭으로 넘어가지 않았고(별지27 법인명),
# 6.84pt 넘은 줄은 넘어갔다(별지13 생년월일). 이 거리 안에서 넘은 탭은 넘지 않은 것으로 보고 원래 탭을 둔다.
EDGE = 150
# 폭 추정이 한글과 맞는 글자 종류. 공개 서식 탭 줄에서 한글 값은 렌더러 실측과 0.3pt 안에서 맞았다.
SURE = frozenset({"hangul", "space", "wide"})
# 그 밖의 글자(숫자·영문·문장부호)는 글꼴마다 폭이 다르다. 폭을 아는 글꼴은 아래 배율로 고쳐 탭 폭을 맞추고
# 줄 배치를 남긴다. 모르는 글꼴은 오차를 SLACK(18%)로 어림해 EDGE에 이르면 줄 배치를 지운다.
SLACK = 0.18
# 한글이 '바탕'을 그릴 때 쓰는 한컴 바탕(HBatang.TTF)의 반각 글자 폭(1000분의 1 em). 공백은 한글이 0.5em으로 그린다.
# 한글에서 확인했다(별지20 '(A)-12'가 MS 바탕 폭으로는 5~6pt 오른쪽, 이 폭으로는 1px 안).
_HANCOM_BATANG = {
    250: "'", 291: ",.ijl", 333: "/:;\\", 375: "Ift", 416: '!"r', 458: "Jz", 500: "()*?[]_acs",
    541: "bdeghknopquv", 583: "0123456789`xy{|}", 625: "$FLPSZ", 666: "BCERXY", 708: "DGOQV",
    750: "AHKNTU", 791: "w~", 833: "#&+-<=>m", 916: "%M", 958: "W", 1000: "@^",
}
# 글꼴별 실제 폭 ÷ 추정 폭. 바탕은 위 글꼴 파일 값, 나머지는 렌더러에서 10pt·장평 100·자간 0으로 같은 글자
# 다섯 개 폭을 한글 다섯 개와 견줘 잰 값이다.
FACTORS = {
    "바탕": {ch: advance / 1000 / W[kind(ch)] for advance, chars in _HANCOM_BATANG.items() for ch in chars},
    # 아래 셋은 한글에서 '(주)가상 A-12'로 확인했다. 별지17(HCI Poppy)은 줄 배치를 지우면 6pt 어긋났고
    # 이 배율로 줄 배치를 남기면 1pt 안에서 맞았다. 별지27(한양신명조)·국세심사22(돋움)는 둘 다 맞아
    # 저장된 탭 폭이 탭 자리와 다른 다른 서식에서도 맞도록 같은 방식(배율·줄 배치 남김)으로 둔다.
    "HCI Poppy": {"digit": 1.01, "upper": 1.26, "latin": 1.01, "-": 0.79, "(": 1.14, ")": 1.14, ".": 0.85},
    "한양신명조": {"digit": 1.01, "upper": 1.30, "latin": 1.03, "-": 1.10, "/": 0.81, "(": 1.31, ")": 1.31, ".": 0.84},
    "돋움": {"digit": 1.19, "upper": 1.09, "latin": 1.19, "/": 0.84, "(": 1.25, ")": 1.25, ".": 1.21},
}
# 고정폭 글꼴은 반각 글자가 모두 0.5em이다(별지13-1, 바탕체). 이름 끝의 '체'만으로 가리지 않는다.
# '휴먼편지체'처럼 '체'로 끝나는 비례폭 글꼴이 공개 서식에 있다.
FIXED_FACES = frozenset({"바탕체", "굴림체", "돋움체", "궁서체"})
FIXED = {"digit": 1.0, "latin": 1.0, "punct": 1.0, "upper": 0.5 / 0.62, "narrow": 0.5 / 0.3}


def _children_of(node, *names):
    nodes = [node] if node is not None else []
    for name in names:
        nodes = [child for parent in nodes for child in parent.childNodes
                 if child.nodeType == child.ELEMENT_NODE and child.namespaceURI == HEAD_NS and child.localName == name]
    return nodes


def _spare_spaces(layout, visible, i, insertions, over):
    """탭 바로 뒤 보통 공백 중 몇 개를 지우면 넘친 폭(over)을 EDGE 여유까지 받는지: (개수, 지운 폭) 또는 None.
    여유가 모자라도 공백 뒤에 지우지 않는 빈칸(전각 공백 등)이 남아 있으면 넘친 폭만 받아도 쓴다.
    다른 빈자리와 겹치거나 전각 공백 등 요소로 된 칸에 닿으면 멈춘다."""
    spare, j = 0.0, i
    taken = {k for begin, (end, _) in insertions.items() for k in range(begin, max(end, begin + 1))}
    while j < len(visible) and visible[j].char == " " and visible[j].node is None and j not in taken:
        spare += layout.glyph(visible[j].home)(" ")
        j += 1
        if spare >= over + EDGE:
            return j - i, spare
    # 공백이 다 돼 여유가 1.5pt보다 작아도 넘친 폭을 받으면 쓴다. 뒤에 남은 전각 공백 등이 값과 이름표를 띄운다(별지21-2).
    gap_follows = j < len(visible) and visible[j].node is not None and visible[j].char == " " and j not in taken
    return (j - i, spare) if j > i and spare - over >= 1 and gap_follows else None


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
    넣은 값의 숫자·영문·문장부호는 글꼴별 배율로 폭을 고친다(TabLayout.value_width). 폭을 모르는 글꼴이면
    오차 어림이 EDGE에 이를 때 False다(13pt에서 이런 글자 두 개부터). 마지막 탭 뒤의 값은 뒤 이름표를 옮기지 않는다.
    값이 탭 칸보다 길면 탭 바로 뒤 공백을 넘친 만큼 지우고 마지막 탭 폭으로 메운다(_spare_spaces). 그래도 모자랄 때만 알린다."""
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
    unsure = 0.0   # 폭을 모르는 글꼴의 숫자·영문 등을 넣은 오차 어림
    while i < len(visible):
        if i in insertions:
            skip, value = insertions[i]
            # 바꾸는 공백이 여러 글자 모양에 걸치면 Paragraph.replace와 같은 모양을 쓴다.
            home = paragraph.insertion_home(visible, i, skip)
            width, error = layout.value_width(home, value)
            new_x += width
            unsure += error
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
        if unsure >= EDGE:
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
            # 폭을 모르는 글자의 오차 어림만큼 여유를 더 둔다.
            room = _spare_spaces(layout, visible, i, insertions, new_x - old_x + unsure)
            last = visible[i - 1].node
            if supported and room and not joins_label and last is not None and last.hasAttribute("width"):
                # 값이 탭 칸보다 길어도 탭 뒤 빈칸 안에 들면(별지20 대표자) 그만큼 빈칸을 지우고 마지막 탭 폭으로
                # 나머지를 메워 뒤 이름표를 원래 자리에 둔다.
                count, spare = room
                if len(ends) > 1:
                    places.append((start, i - 1, ""))
                places.append((i, i + count, ""))
                last.setAttribute("width", str(max(1, round(old_x + spare - new_x))))
                old_x = new_x = old_x + spare
                i += count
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
