"""받은 HWPX 서식에서 채울 칸 목록 만들기: 이름 있는 빈칸, 글 안의 빈자리, 줄마다 채우는 목록 표."""

import re

from . import parts
from .form import PARAGRAPH_NS, _children, _elements, _number

OUTSIDE = ("header", "footer", "hiddenComment")   # 머리말·꼬리말·숨은 설명은 채울 곳으로 보지 않는다
MAX_SLOTS = 300
MAX_LIST_ROWS = 60
MIN_LIST_COLUMNS = 3
MAX_NAME = 25   # 위쪽 글이 이보다 길면 이름이 아니라 안내문으로 본다
# 글 안에서 채우라고 비워 둔 자리: ○○, 밑줄, 빈 괄호, 숫자 없는 년·월·일, 점 사이 빈 날짜, 서명란, 수신자, 끝이 쌍점인 이름표
GAP = re.compile(r"[○〇◯]{2,}|OO(?=[가-힣])|_{3,}|\([ \u3000]{2,}\)|(?<!생)(?<!생 )년[ \u3000]+월[ \u3000]+일|(?:년|월)[ \u3000]{2,}(?:월|일)|\.[ \u3000]{2,}\."
                 r"|[ \u3000]{3,}\((?:서명|날인|인)|^[ \t\u3000]*귀[ \u3000]*하[ \u3000]*$|[가-힣)][ \u3000]*[:：][ \u3000]*$")
NAME = re.compile(r"[가-힣A-Za-z0-9].*[가-힣A-Za-z0-9]")   # ▲·O 같은 표시만 있는 칸은 이름으로 보지 않는다
SERIAL = re.compile(r"\d{1,4}\.?")
CHOICE = re.compile(r"□")


def _squeeze(text, limit=30):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


class _Table:
    """표의 칸을 (행, 열) 자리로 찾는다. 안에 든 표의 칸은 세지 않는다."""

    def __init__(self, element, texts):
        self.element, self.rows, self.grid, self.texts = element, [], {}, texts
        self._above, self._heads = {}, {}
        for row in _children(element, "tr"):
            cells = list(_children(row, "tc"))
            self.rows.append(cells)
            for cell in cells:
                r, c, down, across = place(cell)
                for y in range(r, r + min(down, 1000)):
                    for x in range(c, c + min(across, 200)):
                        self.grid[y, x] = cell

    def text(self, cell):
        return self.texts.get(id(cell), "")

    def left(self, cell):
        r, c, _, _ = place(cell)
        near = self.grid.get((r, c - 1))
        return self.text(near) if near is not None else ""

    def above(self, cell):
        """바로 위로 이어진 빈칸을 지나 처음 만나는 글. 긴 표에서 되풀이해 거슬러 오르지 않게 지나온 칸의 값을 함께 기억한다."""
        passed, found = [], ""
        while cell is not None:
            if id(cell) in self._above:
                found = self._above[id(cell)]
                break
            passed.append(id(cell))
            r, c, _, _ = place(cell)
            cell = self.grid.get((r - 1, c))
            if cell is not None and self.text(cell):
                found = self.text(cell)
                break
        for key in passed:
            self._above[key] = found
        return found

    def head(self, row, column):
        """번호로 시작하는 목록 행의 열 머리: 첫 칸에 번호 아닌 글이 있는 가장 가까운 위 행의 같은 열."""
        if row not in self._heads:
            found = -1
            for above in range(row - 1, -1, -1):
                if above in self._heads:   # 위의 번호 행이 이미 찾은 값
                    found = self._heads[above]
                    break
                near = self.grid.get((above, 0))
                first = self.text(near) if near is not None else ""
                if first and not SERIAL.fullmatch(first):
                    found = above
                    break
            self._heads[row] = found
        near = self.grid.get((self._heads[row], column))
        return self.text(near) if near is not None else ""

    def name(self, cell):
        """빈칸의 이름: 왼쪽 칸의 글. 왼쪽이 비었으면 그 행이 모두 빈 행일 때만 위쪽 글을 쓴다.
        빈칸이 나란하고 위에도 저마다 글이 있으면(결재란의 직위 등) 위쪽 글을 함께 적는다."""
        r, c, _, across = place(cell)
        left = self.left(cell)
        row = [self.text(near) for near in _children(cell.parentNode, "tc")]
        if c and SERIAL.fullmatch(row[0]):   # 번호로 시작하는 목록 행: 열 머리(그 줄의 번호와 둘째 칸)
            head = self.head(r, c)
            if head:
                return f"{head}({' '.join(row[:2]).strip()})"
        if left:
            top, right, corner = (self.grid.get(at) for at in ((r - 1, c), (r, c + across), (r - 1, c + across)))
            paired = top is not None and right is not None and corner is not None and top is not corner and not self.text(right)
            return f"{left} / {self.text(top)}" if paired and self.text(top) and self.text(corner) and self.text(top) != left else left
        if any(row):
            return ""
        above = self.above(cell)
        return above if len(above) <= MAX_NAME else ""


def place(cell):
    address, span = next(_children(cell, "cellAddr"), None), next(_children(cell, "cellSpan"), None)
    return (_number(address, "rowAddr"), _number(address, "colAddr"), max(1, _number(span, "rowSpan", 1)), max(1, _number(span, "colSpan", 1)))


def _parent(element, name):
    node = element.parentNode
    while node is not None and getattr(node, "localName", None) != name:
        node = node.parentNode
    return node


def _lists(table, first, objects, number):
    """머리 행 아래 빈 행이 이어진 표(명단·목록): 열 이름과 행마다 칸 ID. 이 칸들은 낱낱이 적지 않는다."""
    out, used, current = [], set(), None
    for index, cells in enumerate(table.rows):
        values = [table.text(cell) for cell in cells]
        blank = (len(cells) >= MIN_LIST_COLUMNS and all(place(cell)[2] == 1 and id(cell) in first for cell in cells) and not any(id(cell) in objects for cell in cells)
                 and not any(value for value in values[1:]) and (not values[0] or SERIAL.fullmatch(values[0])))
        if not blank:
            current = None
            continue
        if current and len(current["columns"]) == len(cells):
            used.update(id(cell) for cell in cells)
            current["rows"].append([first[id(cell)] for cell in cells])
            continue
        columns = [_squeeze(table.head(*place(cell)[:2]) if values[0] else table.above(cell)) for cell in cells]
        if sum(bool(NAME.search(column)) for column in columns) < MIN_LIST_COLUMNS or any(table.left(cell) and not SERIAL.fullmatch(table.left(cell)) for cell in cells):
            current = None
            continue
        current = {"table": number, "columns": columns, "rows": []}
        out.append(current)
        used.update(id(cell) for cell in cells)
        current["rows"].append([first[id(cell)] for cell in cells])
    return out, used


def find(document):
    """(slots, lists). ID는 read_hwpx의 문단 ID와 같다."""
    texts, first, objects, order = {}, {}, set(), []
    for paragraph in document.order:
        cell = _parent(paragraph.element, "tc")
        if cell is not None:
            texts[id(cell)] = (texts.get(id(cell), "") + " " + paragraph.text).strip()
            first.setdefault(id(cell), paragraph.key)
            if paragraph.has_objects:
                objects.add(id(cell))
    tables, lists, listed = {}, [], set()
    for section in document.sections.values():
        for element in section.documentElement.getElementsByTagNameNS(PARAGRAPH_NS, "tbl"):
            table = tables[id(element)] = _Table(element, texts)
            if any(_parent(element, region) is not None for region in OUTSIDE):
                continue
            found, used = _lists(table, first, objects, len(tables))
            lists += found
            listed |= used
    seen = set()
    for paragraph in document.order:
        if any(_parent(paragraph.element, region) is not None for region in OUTSIDE):
            continue
        cell, text = _parent(paragraph.element, "tc"), paragraph.text
        if cell is None:
            if GAP.search(text):
                order.append({"id": paragraph.key, "text": text})
            continue
        if id(cell) in listed or cell.getAttribute("protect") == "1":
            continue
        table = tables[id(_parent(cell, "tbl"))]
        if not texts[id(cell)]:
            name = table.name(cell)
            if id(cell) not in seen and id(cell) not in objects and NAME.search(name):
                order.append({"id": paragraph.key, "name": _squeeze(name)})
            seen.add(id(cell))
            continue
        choices = len(CHOICE.findall(text))
        if choices > 1 or choices and len(text.strip()) <= 15 or GAP.search(text):
            r, c, _, across = place(cell)
            right = table.grid.get((r, c + across))
            if not choices and text.rstrip().endswith((":", "：")) and right is not None and not table.text(right):
                continue   # 오른쪽 빈칸의 이름표
            item = {"id": paragraph.key, "text": text}
            if table.left(cell):
                item["name"] = _squeeze(table.left(cell))
            order.append(item)
    return order, lists


def describe(document):
    slots, lists = find(document)
    result = {"slots": slots[:MAX_SLOTS], "lists": [{**item, "rows": item["rows"][:MAX_LIST_ROWS]} for item in lists]}
    more = max(0, len(slots) - MAX_SLOTS) + sum(max(0, len(item["rows"]) - MAX_LIST_ROWS) for item in lists)
    if more:
        result["not_shown"] = more
    # 목록 길이·순서·잘린 개수도 기존 호출자가 쓰므로 새로 발견한 문단은 새 열쇠에 싣는다.
    by_id = {slot["id"]: slot for slot in result["slots"]}
    extra = []
    for paragraph in document.order:
        fields = paragraph_parts(paragraph)
        if fields:
            item = by_id.get(paragraph.key)
            if item is None:
                item = {"id": paragraph.key, "text": paragraph.text}
                extra.append(item)
            item["parts"] = [{"name": field.name, "start": field.start, "end": field.end} for field in fields]
    if extra:
        result["part_slots"] = extra[:MAX_SLOTS]
        if len(extra) > MAX_SLOTS:
            result["part_slots_not_shown"] = len(extra) - MAX_SLOTS
    return result


def paragraph_parts(paragraph):
    fields = parts.locate(paragraph.text)
    if not fields or any(_parent(paragraph.element, region) is not None for region in OUTSIDE):
        return []
    if paragraph.has_objects:
        for run in _children(paragraph.element, "run"):
            for node in _elements(run):
                column_setup = node.localName == "ctrl" and all(ch.localName == "colPr" for ch in _elements(node))
                if node.namespaceURI != PARAGRAPH_NS or not (node.localName in ("t", "secPr") or column_setup):
                    return []
    cell = _parent(paragraph.element, "tc")
    return [] if cell is not None and cell.getAttribute("protect") == "1" else fields
