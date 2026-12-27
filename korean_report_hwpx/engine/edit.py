"""기존 HWPX의 글 일부만 고친다. 고치지 않은 문단·글자 모양·표·그림은 원본 그대로 둔다."""

import os
import re
from collections import Counter
from difflib import SequenceMatcher
from xml.dom import Node
from xml.parsers.expat import ExpatError
from zipfile import ZipFile
from io import BytesIO

from . import parts, slots, tab_fill
from .form import HEAD_NS, PARAGRAPH_NS, TEXT_NODES, Form, SectionParser, _children, _elements, _number, _source, destination_path
from .xml import _INVALID_XML

PREVIEW = "Preview/PrvText.txt"
THUMBNAIL = "Preview/PrvImage.png"
HEADER = "Contents/header.xml"
# 흰 점 하나짜리 PNG. 미리보기 그림에 고치기 전 글이 남지 않게 바꿔 넣는다(한글에서 저장하면 새로 그려진다).
BLANK_PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8ffff3f0005fe02fe0def46b80000000049454e44ae426082")
PREVIEW_CHARS = 1000
MAX_LIST = 400
MAX_LIST_CHARS = 20_000
MAX_EDITS = 200
MAX_TEXT = 20_000
MAX_CHANGED = 400_000   # 한 번에 새로 적는 글자 수
MAX_ROWS = 100          # 한 번에 넣는 표 행 수
TALL_TABLE = 65_000     # 쪽을 나누지 않는 표가 이보다 높아지면(HWPUNIT, A4 본문 높이쯤) 알린다
MAX_COMPARE = 1_000_000  # 낱말 수의 곱이 이보다 크면 낱낱이 견주지 않고 한 덩어리로 바꾼다
# <hp:t> 안에서 글자 구실을 하는 요소. 화면 글과 견주기 쉽게 보통 글자로 보여 준다.
INLINE = {"nbSpace": " ", "fwSpace": " ", "tab": "\t", "lineBreak": "\n", "hyphen": "-"}
REGIONS = {"header": "머리말", "footer": "꼬리말", "footNote": "각주", "endNote": "미주", "drawText": "글상자", "hiddenComment": "숨은 설명"}


class _Slot:
    """글자 하나 또는 자리를 지켜야 하는 요소 하나. home은 들어 있던 <hp:t>."""
    __slots__ = ("char", "node", "home")

    def __init__(self, char, node, home):
        self.char, self.node, self.home = char, node, home


def _changes(old, new):
    """(지울 시작, 끝, 새 글) 목록. 낱말 단위로 견주고 바뀐 낱말의 같은 앞뒤 글자는 남긴다 —
    글자 단위로만 견주면 문장을 새로 썼을 때 우연히 같은 글자에 옛 모양(굵게 등)이 흩어져 남는다."""
    split = re.compile(r"[\n\t]| +|[^ \n\t]+").findall
    a, b = split(old), split(new)
    starts = [0]
    for token in a:
        starts.append(starts[-1] + len(token))
    # 앞뒤로 같은 낱말은 견주기 전에 뗀다(긴 문단에서 한두 낱말만 바꿀 때 빠르게).
    lead = 0
    while lead < min(len(a), len(b)) and a[lead] == b[lead]:
        lead += 1
    trail = 0
    while trail < min(len(a), len(b)) - lead and a[-1 - trail] == b[-1 - trail]:
        trail += 1
    left, right = a[lead:len(a) - trail], b[lead:len(b) - trail]
    if len(left) * len(right) > MAX_COMPARE:
        codes = [("replace", 0, len(left), 0, len(right))]
    else:
        codes = SequenceMatcher(lambda token: token[0] == " ", left, right).get_opcodes()
    out = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal":
            continue
        before, after, start = "".join(left[i1:i2]), "".join(right[j1:j2]), starts[lead + i1]
        head = len(os.path.commonprefix((before, after)))
        before, after = before[head:], after[head:]
        tail = len(os.path.commonprefix((before[::-1], after[::-1])))
        if before or after:
            out.append((start + head, start + head + len(before) - tail, after[:len(after) - tail]))
    return out


class Paragraph:
    def __init__(self, key, element):
        self.key, self.element = key, element
        self.homes, self.slots = [], []
        for run in _children(element, "run"):
            for home in _children(run, "t"):
                self.homes.append(home)
                for child in home.childNodes:
                    if child.nodeType in TEXT_NODES:
                        self.slots += [_Slot(char, None, home) for char in child.data]
                    elif child.nodeType == Node.ELEMENT_NODE:
                        known = child.namespaceURI == PARAGRAPH_NS and child.localName in INLINE
                        self.slots.append(_Slot(INLINE[child.localName] if known else "", child, home))

    @property
    def text(self):
        return "".join(slot.char for slot in self.slots)

    @property
    def has_objects(self):
        """글이 아닌 것(표·그림·구역 설정·누름틀 등)이 든 문단인지."""
        return any(node.localName != "t" for run in _children(self.element, "run") for node in _elements(run))

    def insertion_home(self, visible, start, end):
        """교체할 때는 가장 많이 쓰인 모양, 삽입할 때는 바로 앞 글자의 모양."""
        if start == end:
            return visible[max(0, start - 1)].home if visible else self.homes[0]
        homes = [slot.home for slot in visible[start:end]]
        return Counter(homes).most_common(1)[0][0]

    def replace(self, text, changes=None, keep_line=False):
        """바뀐 글자만 갈아 끼운다. changes는 (시작, 끝, 새 글) 목록이고, 없으면 견주어 구한다.
        keep_line: 뒤 글자가 모두 원래 자리에 남는 한 줄 문단이면 이 문단의 저장된 줄 배치를 둔다."""
        old = self.text
        if text == old:
            return
        visible = [slot for slot in self.slots if slot.char]
        document = self.element.ownerDocument
        if not self.homes:
            run = next(_children(self.element, "run"), None)
            prefix = f"{self.element.prefix}:" if self.element.prefix else ""
            if run is None:
                raise ValueError(f"{self.key}: 글자 모양을 알 수 없는 문단이라 고칠 수 없음")
            for candidate in _children(self.element, "run"):
                run = candidate   # 표·구역 설정이 든 묶음보다 뒤에 둔다
            self.homes.append(run.appendChild(document.createElementNS(PARAGRAPH_NS, prefix + "t")))
        inserts = {}   # 이 글자 앞(번호)에 넣을 (새 글, 들어갈 <hp:t>)
        removed = set()
        for i1, i2, added in _changes(old, text) if changes is None else changes:
            if any(char in added for char in "\r\n\t"):
                raise ValueError(f"{self.key}: 새 글에 줄바꿈·탭을 넣을 수 없음 — 문단을 나누려면 after로 새 문단을 넣으세요")
            removed.update(range(i1, i2))
            if not added:
                continue
            home = self.insertion_home(visible, i1, i2)
            first = next((i for i in range(i1, i2) if visible[i].home is home), i1)
            inserts[first] = (added, home)
        slots, number = [], 0
        for slot in self.slots:
            if slot.char:
                if number in inserts:
                    added, home = inserts[number]
                    slots += [_Slot(char, None, home) for char in added]
                if number not in removed:
                    slots.append(slot)
                number += 1
            else:
                slots.append(slot)
        if number in inserts:
            added, home = inserts[number]
            slots += [_Slot(char, None, home) for char in added]
        self.slots = slots
        by_home = {id(home): [] for home in self.homes}
        for slot in slots:
            by_home[id(slot.home)].append(slot)
        for home in self.homes:
            for child in list(home.childNodes):
                home.removeChild(child)
            buffer = ""
            for slot in by_home[id(home)] + [None]:
                if slot is not None and slot.node is None:
                    buffer += slot.char
                    continue
                if buffer:
                    home.appendChild(document.createTextNode(buffer))
                    buffer = ""
                if slot is not None:
                    home.appendChild(slot.node)
        self.forget_layout(keep_line)

    def forget_layout(self, keep_line=False):
        """저장돼 있던 줄 배치를 지워 한글이 다시 계산하게 한다(이 문단과 이 문단이 든 표의 문단).
        keep_line이면 줄이 하나뿐인 이 문단의 줄 배치는 둔다(감싼 표의 문단 것은 지움)."""
        node = self.element
        if keep_line and sum(len(list(_children(layout, "lineseg"))) for layout in _children(node, "linesegarray")) == 1:
            node = node.parentNode
        while node is not None and node.nodeType == Node.ELEMENT_NODE:
            if node.namespaceURI == PARAGRAPH_NS and node.localName == "p":
                for layout in list(_children(node, "linesegarray")):
                    node.removeChild(layout)
            node = node.parentNode


def _region(element):
    """문단이 있는 곳: 표의 행·열과 왼쪽 칸 이름, 머리말·각주 등. 본문이면 빈 문자열."""
    node = element.parentNode
    while node is not None and node.nodeType == Node.ELEMENT_NODE:
        if node.namespaceURI == PARAGRAPH_NS and node.localName in REGIONS:
            return REGIONS[node.localName]
        if node.namespaceURI == PARAGRAPH_NS and node.localName == "tc":
            address = next(_children(node, "cellAddr"), None)
            row, col = (address.getAttribute(name) for name in ("rowAddr", "colAddr")) if address is not None else ("", "")
            place = f"표 {int(row) + 1}행 {int(col) + 1}열" if row.isdigit() and col.isdigit() else "표"
            left = node.previousSibling
            while left is not None and left.nodeType != Node.ELEMENT_NODE:
                left = left.previousSibling
            label = " ".join("".join(child.data for t in left.getElementsByTagNameNS(PARAGRAPH_NS, "t") for child in t.childNodes
                                     if child.nodeType in TEXT_NODES).split()) if left is not None else ""
            return f"{place}(왼쪽: {label[:20]})" if label else place
        node = node.parentNode
    return ""


def _row_cells(model):
    """행을 차례로 훑어 겹침·빈자리·범위 밖 주소를 확인하고 본뜰 행을 덮는 칸을 열 순서로 돌려준다."""
    table = model.parentNode
    rows = list(_children(table, "tr"))
    width = _number(table, "colCnt")
    error = "표 격자의 행·열 주소 또는 합친 범위가 맞지 않아 행을 넣을 수 없음"
    if len(rows) != _number(table, "rowCnt") or width < 1:
        raise ValueError(error)
    active, found = [], []
    for index, row in enumerate(rows):
        active = [entry for entry in active if entry[2] > index]
        for cell in _children(row, "tc"):
            address = next(_children(cell, "cellAddr"), None)
            span = next(_children(cell, "cellSpan"), None)
            col = _number(address, "colAddr", -1)
            across, down = _number(span, "colSpan"), _number(span, "rowSpan")
            if _number(address, "rowAddr", -1) != index or min(across, down) < 1 or index + down > len(rows):
                raise ValueError(error)
            active.append((col, across, index + down, cell))
        active.sort(key=lambda entry: entry[0])
        end = 0
        for col, across, _, cell in active:
            if col != end:
                raise ValueError(error)
            end += across
        if end != width:
            raise ValueError(error)
        if row is model:
            found = [entry[3] for entry in active]
    return found


class Document(Form):
    def __init__(self, data, *, legacy=False):
        super().__init__(data, legacy=legacy)
        self.warnings, self.replaced = [], {}
        self._borders, self._inner = None, {}
        self._index()

    def _index(self):
        self.paragraphs, self.order = {}, []
        for index, (name, section) in enumerate(self.sections.items()):
            for number, element in enumerate(section.documentElement.getElementsByTagNameNS(PARAGRAPH_NS, "p"), 1):
                paragraph = Paragraph(f"s{index}.p{number}", element)
                paragraph.section = name
                self.paragraphs[paragraph.key] = paragraph
                self.order.append(paragraph)

    def listing(self, query="", include_empty=False, start=0, limit=200):
        if not 1 <= limit <= MAX_LIST or start < 0:
            raise ValueError(f"start는 0 이상, limit는 1~{MAX_LIST}")
        found = [p for p in self.order if (p.text.strip() or (include_empty and not p.has_objects)) and (not query or query in p.text)]
        out, size = [], 0
        for paragraph in found[start:start + limit]:
            size += len(paragraph.text)
            if out and size > MAX_LIST_CHARS:
                break
            item = {"id": paragraph.key, "text": paragraph.text}
            where = _region(paragraph.element)
            if where:
                item["where"] = where
            out.append(item)
        result = {"paragraphs": out, "total": len(found)}
        if start + len(out) < len(found):
            result["next_start"] = start + len(out)
        return result

    def _get(self, key):
        paragraph = self.paragraphs.get(key) if isinstance(key, str) else None
        if paragraph is None:
            raise ValueError(f"문단 ID를 찾을 수 없음: {str(key)[:40]} — read_hwpx로 다시 확인하세요")
        return paragraph

    def edit(self, edits):
        """edits를 반영한다. ID는 모두 고치기 전 문서 기준. find는 적은 순서와 관계없이 맨 뒤에, ID로 고치지 않은 원래 문단에만 쓴다."""
        if not isinstance(edits, list) or not 1 <= len(edits) <= MAX_EDITS:
            raise ValueError(f"edits는 1~{MAX_EDITS}개 객체 배열이어야 함")
        changes, touched, added, finds, new_rows = [], set(), {}, [], []
        layout = tab_fill.TabLayout(self)
        written = count = 0
        changed_sections = set()

        def note(paragraph, before, after, action):
            changed_sections.add(paragraph.section)
            change = {"id": paragraph.key, "action": action, "before": before, "after": after}
            where = _region(paragraph.element)
            if where:
                change["where"] = where
            changes.append(change)

        for index, edit in enumerate(edits):
            if not isinstance(edit, dict):
                raise ValueError(f"edits[{index}]는 객체여야 함")
            kinds = [key for key in ("id", "after", "row_after", "find") if key in edit]
            allowed = {"id": {"id", "text", "delete", "fill"}, "after": {"after", "texts"}, "row_after": {"row_after", "rows"}, "find": {"find", "replace"}}
            if len(kinds) != 1 or set(edit) - allowed[kinds[0]]:
                raise ValueError(f"edits[{index}]는 {{id, text}}·{{id, fill}}·{{id, delete: true}}·{{after, texts}}·{{row_after, rows}}·{{find, replace}} 중 한 모양이어야 함")
            if kinds[0] == "find":
                find, new = _line(edit["find"], index, "find"), _line(edit.get("replace"), index, "replace")
                if not find:
                    raise ValueError(f"edits[{index}].find가 비어 있음")
                finds.append((find, new))
                continue
            paragraph = self._get(edit[kinds[0]])
            if kinds[0] == "row_after":
                count += len(edit["rows"]) if isinstance(edit.get("rows"), list) else 0
                if count > MAX_ROWS:
                    raise ValueError(f"표 행은 한 번에 {MAX_ROWS}개까지 넣을 수 있음")
                new_rows.append((index, paragraph, *self._row(paragraph, edit.get("rows"), index)))
                written = _budget(written, sum(len(value) for row in edit["rows"] for value in row))
                continue
            if paragraph.element.parentNode is None:
                raise ValueError(f"{paragraph.key}: 앞에서 지운 문단임")
            if kinds[0] == "after":
                texts = edit.get("texts")
                if not isinstance(texts, list) or not 1 <= len(texts) <= 50:
                    raise ValueError(f"edits[{index}].texts는 1~50개 문자열 배열이어야 함")
                if paragraph.has_objects or not (paragraph.homes or any(_children(paragraph.element, "run"))):
                    raise ValueError(f"{paragraph.key}: 표·그림이나 구역 설정이 든 문단은 본떠 새 문단을 만들 수 없음 — 모양이 같은 글 문단을 after로 지정하세요")
                for text in texts:
                    last = added.get(paragraph.key, paragraph.element)
                    written = _budget(written, len(_line(text, index, "texts")))
                    clone = self._clone(paragraph, text)
                    last.parentNode.insertBefore(clone, last.nextSibling)
                    added[paragraph.key] = clone
                    note(paragraph, "", text, "뒤에 넣음")
                paragraph.forget_layout()
                continue
            if paragraph.key in touched:
                raise ValueError(f"{paragraph.key}: 같은 문단을 두 번 고칠 수 없음")
            touched.add(paragraph.key)
            before = paragraph.text
            if "fill" in edit:
                if set(edit) != {"id", "fill"} or not isinstance(edit["fill"], dict) or not edit["fill"]:
                    raise ValueError(f"edits[{index}]: 이름표를 채우려면 {{id, fill: {{이름: 값}}}}으로 적으세요")
                text, places, warnings, steady = _fill_parts(paragraph, edit["fill"], index, layout)
                self.warnings.extend(warnings)
                if text != before:
                    written = _budget(written, sum(len(value) for value in edit["fill"].values()))
                    paragraph.replace(text, places, keep_line=steady)
                    note(paragraph, before, paragraph.text, "바꿈")
                continue
            if "delete" in edit:
                if edit["delete"] is not True or "text" in edit:
                    raise ValueError(f"edits[{index}]: 지우려면 {{id, delete: true}}만 적으세요")
                siblings = list(_children(paragraph.element.parentNode, "p"))
                if paragraph.has_objects or len(siblings) < 2:
                    raise ValueError(f"{paragraph.key}: 표·그림·구역 설정이 들었거나 칸에 하나뿐인 문단은 지울 수 없음 — 글만 비우려면 text를 \"\"로 적으세요")
                note(paragraph, before, "", "지움")
                paragraph.forget_layout()
                paragraph.element.parentNode.removeChild(paragraph.element)
                continue
            text = edit.get("text")
            if not isinstance(text, str) or len(text) > max(MAX_TEXT, len(before)) or _INVALID_XML.search(text) or "\r" in text:
                raise ValueError(f"edits[{index}].text는 제어문자 없는 {MAX_TEXT:,}자 이하 문자열이어야 함")
            if text == before:
                continue
            written = _budget(written, len(text))
            paragraph.replace(text)
            note(paragraph, before, paragraph.text, "바꿈")
        for paragraph in self.order if finds else ():
            if paragraph.key in touched:
                continue
            before = paragraph.text
            for find, new in finds:
                text = paragraph.text
                count = text.count(find)
                if not count or find == new:
                    continue
                if len(text) + count * (len(new) - len(find)) > max(MAX_TEXT, len(text)):
                    raise ValueError(f"{paragraph.key}: 바꾼 문단이 {MAX_TEXT:,}자를 넘음")
                written = _budget(written, count * len(new))
                places, at = [], text.find(find)
                while at >= 0:
                    places.append((at, at + len(find), new))
                    at = text.find(find, at + len(find))
                paragraph.replace(text.replace(find, new), places)
            if paragraph.text != before:
                note(paragraph, before, paragraph.text, "바꿈")
        # 행은 마지막에 넣는다 — 먼저 넣으면 아래 행의 위치(where)가 고치기 전과 달라진다.
        last = {}
        for index, paragraph, row, cells, rows in new_rows:
            if paragraph.element.parentNode is None:
                raise ValueError(f"{paragraph.key}: 앞에서 지운 문단임")
            where = _region(paragraph.element)
            last[id(row)] = self._insert_rows(row, last.get(id(row), row), cells, rows)
            paragraph.forget_layout()
            changed_sections.add(paragraph.section)
            changes += [{"id": paragraph.key, "action": "행 넣음", "before": "", "after": " | ".join(values), "where": where} for values in rows]
        return changes, changed_sections

    def _row(self, paragraph, rows, index):
        """논리적인 칸마다 값을 하나씩 받는다. 여러 행이 함께 쓰는 칸의 값은 원본에만 있다."""
        cell = slots._parent(paragraph.element, "tc")
        if cell is None:
            raise ValueError(f"{paragraph.key}: 표 안의 문단이 아니라 행을 넣을 수 없음 — 본뜰 행의 칸에 있는 문단 ID를 적으세요")
        row = cell.parentNode
        cells = _row_cells(row)
        shared = [slots.place(item)[2] > 1 for item in cells]
        if all(shared):
            raise ValueError("모든 칸이 세로로 합쳐져 새 행에 글을 넣을 칸이 없음")
        for item, merged in zip(cells, shared):
            if merged:
                continue
            holder = next(_children(item, "subList"), None)
            inside = list(_children(holder, "p")) if holder is not None else []
            if not inside or any(Paragraph(paragraph.key, p).has_objects for p in inside):
                raise ValueError(f"{paragraph.key}: 표·그림·누름틀이 든 행은 본떠 넣을 수 없음 — 글만 든 행의 문단 ID를 적으세요")
        if not isinstance(rows, list) or not rows or not all(isinstance(values, list) and len(values) == len(cells) for values in rows):
            if any(shared):
                # 새 행의 모든 칸 자리를 지정하지 않은 호출에는 기존 거절 응답을 유지한다.
                raise ValueError(f"{paragraph.key}: 세로로 합친 칸이 걸린 행이라 행을 넣지 않음 — 합친 칸이 없는 행의 문단 ID를 적거나 한글에서 행을 추가하세요")
            raise ValueError(f'edits[{index}].rows는 행마다 칸 {len(cells)}개의 글을 담은 배열이어야 함(비울 칸은 "")')
        if any(value != "" for values in rows for value, merged in zip(values, shared) if merged):
            raise ValueError(f'edits[{index}].rows에서 세로로 합친 칸의 글은 유지되므로 그 자리에는 ""를 적으세요')
        for values in rows:
            for value in values:
                _line(value, index, "rows")
        return row, cells, rows

    def _insert_rows(self, model, after, cells, rows):
        """model과 모양이 같은 행을 after 바로 뒤에 넣고 아래 행 번호·행 수·표 높이를 맞춘다. 마지막에 넣은 행을 돌려준다."""
        table = model.parentNode
        copied = [cell for cell in cells if slots.place(cell)[2] == 1]
        height = max(_number(next(_children(cell, "cellSz"), None), "height") for cell in copied)
        table_rows = list(_children(table, "tr"))
        start = table_rows.index(after) + 1
        closing = {}
        if start == len(table_rows):
            # 합친 칸의 아래 선은 늘어난 칸의 맨 아래에 이미 있다.
            for cell in _children(after, "tc"):
                _, col, down, _ = slots.place(cell)
                if down == 1:
                    border = cell.getAttribute("borderFillIDRef")
                    closing[col] = border
                    cell.setAttribute("borderFillIDRef", self._inner_border(border))
        for cell in cells:
            _, _, down, _ = slots.place(cell)
            if down > 1:
                next(_children(cell, "cellSpan")).setAttribute("rowSpan", str(down + len(rows)))
                size = next(_children(cell, "cellSz"), None)
                if size is not None:
                    size.setAttribute("height", str(_number(size, "height") + height * len(rows)))
        for zones in _children(table, "cellzoneList"):
            for zone in _children(zones, "cellzone"):
                for attr in ("startRowAddr", "endRowAddr"):
                    n = _number(zone, attr)
                    if n >= start or (attr == "endRowAddr" and n == start - 1):
                        zone.setAttribute(attr, str(n + len(rows)))
        for row in _children(table, "tr"):
            for cell in _children(row, "tc"):
                address = next(_children(cell, "cellAddr"))
                if _number(address, "rowAddr") >= start:
                    address.setAttribute("rowAddr", str(_number(address, "rowAddr") + len(rows)))
        for offset, values in enumerate(rows):
            clone = model.cloneNode(False)
            for source, value in zip(cells, values):
                if slots.place(source)[2] > 1:
                    continue
                cell = clone.appendChild(source.cloneNode(True))
                next(_children(cell, "cellAddr")).setAttribute("rowAddr", str(start + offset))
                if cell.getAttribute("name"):
                    cell.setAttribute("name", "")   # 같은 이름의 칸이 둘이 되지 않게
                holder = next(_children(cell, "subList"))
                first, *rest = _children(holder, "p")
                for extra in rest:
                    holder.removeChild(extra)
                holder.replaceChild(self._clone(Paragraph("", first), value), first)
            table.insertBefore(clone, after.nextSibling)
            after = clone
        if closing:
            for cell in _children(after, "tc"):
                cell.setAttribute("borderFillIDRef", closing[slots.place(cell)[1]])
        table.setAttribute("rowCnt", str(_number(table, "rowCnt") + len(rows)))
        size = next(_children(table, "sz"), None)
        if size is not None and height > 0:
            total = _number(size, "height") + height * len(rows)
            size.setAttribute("height", str(total))
            position = next(_children(table, "pos"), None)
            fixed = table.getAttribute("pageBreak") == "NONE" or position is not None and position.getAttribute("treatAsChar") == "1"
            if fixed and total > TALL_TABLE and TALL not in self.warnings:
                self.warnings.append(TALL)
        return after

    def _inner_border(self, key):
        """아래 선만 위 선과 같게 바꾼 테두리의 ID. 두 선이 같거나 위 선이 겹선(머리 행 바로 아래)이면 그대로 둔다."""
        if self._borders is None:
            self._borders = {}
            try:
                with ZipFile(BytesIO(self.data)) as package:
                    self._header = SectionParser().parseString(package.read(HEADER))
                self._borders = {item.getAttribute("id"): item for item in self._header.getElementsByTagNameNS(HEAD_NS, "borderFill")}
            except (KeyError, ValueError, ExpatError):
                pass
        if key in self._inner:
            return self._inner[key]
        self._inner[key] = key
        border = self._borders.get(key)
        top, bottom = (next(_children(border, name, HEAD_NS), None) if border is not None else None for name in ("topBorder", "bottomBorder"))
        look = lambda line: [line.getAttribute(name) for name in ("type", "width", "color")]
        if top is None or bottom is None or look(top) == look(bottom) or top.getAttribute("type") not in ("SOLID", "DASH", "DOT", "NONE"):
            return key
        clone = border.cloneNode(True)
        for name, value in zip(("type", "width", "color"), look(top)):
            next(_children(clone, "bottomBorder", HEAD_NS)).setAttribute(name, value)
        holder = border.parentNode
        new = str(max(int(number) for number in self._borders if number.isdigit()) + 1)
        clone.setAttribute("id", new)
        holder.appendChild(clone)
        holder.setAttribute("itemCnt", str(len(list(_children(holder, "borderFill", HEAD_NS)))))
        self._borders[new] = clone
        self._inner[key], self._inner[new] = new, new
        self.replaced[HEADER] = self._header.toxml(encoding="UTF-8")
        return new

    def _clone(self, paragraph, text):
        clone = paragraph.element.cloneNode(True)
        clone.setAttribute("pageBreak", "0")
        clone.setAttribute("columnBreak", "0")
        model = Paragraph(paragraph.key, clone)
        if model.homes:
            # 첫 글자의 모양으로 새 글을 적고 나머지 글은 비운다.
            first = next((slot.home for slot in model.slots if slot.char.strip()), model.homes[0])
            for home in model.homes:
                for child in list(home.childNodes):
                    home.removeChild(child)
            if text:
                first.appendChild(clone.ownerDocument.createTextNode(text))
        else:
            model.replace(text)
        for layout in list(_children(clone, "linesegarray")):
            clone.removeChild(layout)
        return clone

    def preview(self):
        """탐색기 미리보기 글과 그림을 바꾼다(지운 글이 미리보기에 남지 않게). 숨은 설명은 미리보기에 넣지 않는다."""
        with ZipFile(BytesIO(self.data)) as package:
            names = set(package.namelist())
        self._index()
        text = "\r\n".join(p.text for p in self.order if p.text.strip() and _region(p.element) != REGIONS["hiddenComment"])[:PREVIEW_CHARS]
        return {name: data for name, data in ((PREVIEW, text.encode("utf-8")), (THUMBNAIL, BLANK_PNG)) if name in names}


TALL = "행을 넣은 표가 한 쪽보다 길어질 수 있는데, 이 표는 쪽을 넘겨 나뉘지 않는 설정임 — 한글에서 표 속성의 '글자처럼 취급'을 끄고 '쪽 경계에서 나눔'을 고르세요"


def _budget(written, more):
    if written + more > MAX_CHANGED:
        raise ValueError(f"한 번에 고칠 수 있는 글은 {MAX_CHANGED:,}자까지 — 나눠서 고치세요")
    return written + more


VALUE = re.compile(r"(?<![\d,.])(?:\d{4}\. ?\d{1,2}\. ?\d{1,2}\.|\d[\d,]{0,20}(?:\.\d{1,6})? ?(?:백만원|천원|만원|억원|조원|원|명|건|회|개소|개|대|일|시간|분|%|㎡))")


def _leftovers(document, changes):
    """고친 문단에서 사라진 날짜·수량이 다른 문단에 그대로 남은 곳. 한 곳만 고쳐 앞뒤 숫자가 어긋나는 일을 알린다."""
    def values(text):
        return {value.replace(" ", ""): value for value in reversed(VALUE.findall(text))}

    edited = {change["id"] for change in changes if change["action"] not in ("뒤에 넣음", "행 넣음")}
    places = {}
    for paragraph in document.order:
        if paragraph.key not in edited:
            for key in values(paragraph.text):
                places.setdefault(key, []).append(paragraph.key)
    out = {}
    for change in changes:
        kept = values(change["after"])
        for key, value in values(change["before"]).items():
            if key not in kept and key in places and key not in out:
                out[key] = {"value": value, "ids": places[key][:10]}
                if len(out) == 10:
                    return list(out.values())
    return list(out.values())


def _line(value, index, name):
    if not isinstance(value, str) or len(value) > MAX_TEXT or _INVALID_XML.search(value) or any(char in value for char in "\r\n\t"):
        raise ValueError(f"edits[{index}].{name}는 줄바꿈·탭·제어문자 없는 문자열이어야 함")
    return value


def _fill_parts(paragraph, values, index, layout):
    """문단 원문 좌표로 고칠 범위를 먼저 모두 확인한다. 다른 이름표의 모양과 위치는 건드리지 않는다."""
    fields = {part.name: part for part in slots.paragraph_parts(paragraph)}
    if not fields:
        raise ValueError(f"{paragraph.key}: 이름표별 빈자리를 구분할 수 없거나 이미 채운 문단임"
                         " — 인쇄된 자리표시 글자(주소, (직위/직급) 등)를 바꾸려면 {id, text}나 {find, replace}로 고치세요")
    before = paragraph.text
    changes = []
    for name, value in values.items():
        if name not in fields:
            raise ValueError(f"{paragraph.key}: 빈 이름표를 찾을 수 없음: {str(name)[:40]} — blanks=True로 확인하세요")
        _line(value, index, "fill")
        if any(ch in value for ch in "\x85\u2028\u2029"):
            raise ValueError(f"edits[{index}].fill 값에는 줄바꿈을 넣을 수 없음")
        if value:
            changes.append((fields[name], parts.replacement(before, fields[name], value)))
    # steady: 뒤 이름표가 모두 원래 자리에 있어 저장된 줄 배치를 둬도 되는 채움(tab_fill.balance 참고).
    places, warnings, steady = tab_fill.balance(layout, paragraph, changes)
    places.sort()
    pieces, offset = [], 0
    for start, end, value in places:
        pieces.extend((before[offset:start], value))
        offset = end
    pieces.append(before[offset:])
    if sum(map(len, pieces)) > max(MAX_TEXT, len(before)):
        raise ValueError(f"{paragraph.key}: 채운 문단이 {MAX_TEXT:,}자를 넘음")
    return "".join(pieces), places, warnings, steady


def read(file, root, query, include_empty, start, limit, blanks=False):
    document = Document.open_for_read(file, root)
    result = slots.describe(document) if blanks else document.listing(query, include_empty, start, limit)
    return {**result, **document.source_info}


def edit(file, edits, out_path, root, default_dir, blanks=False):
    path, data = _source(file, root)
    destination = destination_path(path, out_path, root, default_dir, "edit")
    document = Document(data)
    changes, sections = document.edit(edits)
    result = {"path": None, "changes": changes, "changed": len(changes)}
    if changes:
        leftovers = _leftovers(document, changes)
        if leftovers:
            result["old_values_left"] = leftovers
        document._save(destination, sections, {**document.replaced, **document.preview()})
        result["path"] = str(destination)
    if document.warnings:
        result["warnings"] = document.warnings
    if blanks:
        if not changes:
            document._index()
        result["blanks_left"] = slots.describe(document)   # ID는 새 파일 기준
    return result
