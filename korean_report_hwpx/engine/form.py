"""Discover and fill text slots in an existing HWPX package."""
import os
import re
import tempfile
import zipfile
from bisect import bisect_right
from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

from lxml import etree

from . import fit
from .xml import PT, _INVALID_XML

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
HS = "{http://www.hancom.co.kr/hwpml/2011/section}"
SECTION = re.compile(r"Contents/section([0-9]+)\.xml")
CHECKBOX_MARKS = {False: "□", True: "■"}
MARKER = re.compile(r"\([\s_]*\)|（[\s_]*）|_{2,}|[□■]")
REQUIRED = re.compile(r"필수|[*＊]")
OPTIONAL = re.compile(r"선택|해당\s*시")
PACKAGE_LIMIT = 64 * 1024 * 1024


def _parse(data):
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        raise ValueError("DTD가 포함된 HWPX XML은 지원하지 않음")
    return root


def _number(node, key, default=0):
    try:
        return int(node.get(key, default)) if node is not None else default
    except ValueError:
        return default


def _groups(paragraph):
    """Plain text may span runs. Controls and mixed text delimit editable groups."""
    group = []
    for run in paragraph.findall(HP + "run"):
        for node in run:
            if node.tag == HP + "t" and not len(node):
                group.append(node)
            elif group:
                yield group
                group = []
    if group:
        yield group


def _label(text, fallback):
    return " ".join(text.strip(" \t:：,;/").split())[:100] or fallback


@dataclass
class CellFit:
    width: int
    lines: int
    pt: float
    style: etree._Element | None

    def __post_init__(self):
        self.glyph_width = lru_cache(maxsize=256)(self._measure_glyph)

    def _measure_glyph(self, char):
        script = {
            "hangul": "hangul", "latin": "latin", "upper": "latin", "digit": "latin",
        }.get(fit.kind(char), "symbol")
        ratio = self.style.find(HH + "ratio") if self.style is not None else None
        spacing = self.style.find(HH + "spacing") if self.style is not None else None
        relative_size = self.style.find(HH + "relSz") if self.style is not None else None
        pt = self.pt * max(1, _number(relative_size, script, 100)) / 100
        return fit.width(char, pt, max(-99, _number(spacing, script)),
                         max(1, _number(ratio, script, 100)))

    @property
    def capacity(self):
        """Approximate capacity in full-width Hangul characters."""
        return int(self.width // self.glyph_width("가")) * self.lines

    def overflows(self, text):
        line = 1
        used = gap = 0
        for match in re.finditer(r" +|[^ ]+", text):
            word = match[0]
            if word[0] == " " and used:
                gap = len(word) * self.glyph_width(" ")
                continue
            widths = [self.glyph_width(char) for char in word]
            if used and used + gap + sum(widths) > self.width:
                line += 1
                used = gap = 0
            used += gap
            gap = 0
            for width in widths:
                if width > self.width:
                    return True
                if used + width > self.width:
                    line += 1
                    used = 0
                if line > self.lines:
                    return True
                used += width
        return False


@dataclass
class Slot:
    info: dict
    parts: list
    cell_fit: CellFit | None = None
    checked: bool | None = None

    def overflows(self, value):
        if self.cell_fit is not None:
            return self.cell_fit.overflows(value)
        capacity = self.info["capacity"]
        return capacity is not None and len(value) > capacity

    def edit(self, value, edits):
        for index, (node, start, end) in enumerate(self.parts):
            if node.tag == HP + "run":
                node = etree.SubElement(node, HP + "t")
            edits[node].append((start, end, value if index == 0 else ""))


@dataclass
class Cell:
    node: etree._Element
    row: int
    col: int
    rows: int
    cols: int
    paragraphs: list
    text: str

    @classmethod
    def read(cls, node):
        addr, span = node.find(HP + "cellAddr"), node.find(HP + "cellSpan")
        if addr is None:
            return None
        paragraphs = node.findall(f"{HP}subList/{HP}p")
        label = " ".join(
            "".join(p.itertext()) for p in node.findall(f"{HP}subList/{HP}p/{HP}run/{HP}t")
        ).strip()
        return cls(node, _number(addr, "rowAddr"), _number(addr, "colAddr"),
                   _number(span, "rowSpan", 1), _number(span, "colSpan", 1), paragraphs, label)

    def blank_nodes(self):
        if self.text or self.node.get("header") == "1":
            return []
        nodes, empty_runs = [], []
        for paragraph in self.paragraphs:
            for run in paragraph:
                if run.tag != HP + "run" or any(child.tag != HP + "t" or len(child) for child in run):
                    return []
                nodes.extend(run)
                if not len(run):
                    empty_runs.append(run)
        return nodes or empty_runs

    def text_fit(self, node, table, styles):
        size = self.node.find(HP + "cellSz")
        margin = self.node.find(HP + "cellMargin") if self.node.get("hasMargin") == "1" else table.find(HP + "inMargin")
        width = _number(size, "width") - _number(margin, "left") - _number(margin, "right")
        height = _number(size, "height") - _number(margin, "top") - _number(margin, "bottom")
        run = node if node.tag == HP + "run" else node.getparent()
        style = styles.get(run.get("charPrIDRef"))
        em = max(1, _number(style, "height", 1000))
        return CellFit(max(0, width), max(1, height // (em * 16 // 10)), em / PT, style)


def _slot(location, label, capacity, parts, checked=None, cell_fit=None):
    slot_id = ".".join(f"{key}{value}" for key, value in location.items())
    return Slot({"id": slot_id, "label": label, "location": location,
                 "capacity": capacity, "checkbox": checked is not None,
                 "required": bool(REQUIRED.search(label) and not OPTIONAL.search(label))},
                parts, cell_fit, checked)


def _inline(paragraph, location, fallback="본문"):
    index = 0
    for nodes in _groups(paragraph):
        offsets = [0]
        for node in nodes:
            offsets.append(offsets[-1] + len(node.text or ""))
        text = "".join(node.text or "" for node in nodes)
        matches = list(MARKER.finditer(text))
        for i, match in enumerate(matches):
            index += 1
            start, end = match.span()
            left = text[matches[i - 1].end() if i else 0:start]
            right = text[end:matches[i + 1].start() if i + 1 < len(matches) else len(text)]
            checkbox = match[0] in CHECKBOX_MARKS.values()
            label = _label(right if checkbox else left, fallback)
            parts = []
            node_index = bisect_right(offsets, start) - 1
            while offsets[node_index] < end:
                offset, next_offset = offsets[node_index:node_index + 2]
                if next_offset > offset:
                    parts.append((nodes[node_index], max(0, start - offset), min(end, next_offset) - offset))
                node_index += 1
            # Keep the parentheses and replace only their blank interior.
            if match[0][0] in "(（":
                node, begin, stop = parts[0]
                parts[0] = (node, begin + 1, stop)
                node, begin, stop = parts[-1]
                parts[-1] = (node, begin, stop - 1)
            capacity = 1 if checkbox else len(match[0].strip("()（）")) or None
            checked = match[0] == CHECKBOX_MARKS[True] if checkbox else None
            yield _slot({**location, "mark": index}, label, capacity, parts, checked=checked)


def _table_slots(table, location, styles):
    cells = [cell for node in table.findall(f"{HP}tr/{HP}tc")
             if (cell := Cell.read(node)) is not None]
    left_neighbors_by_col = defaultdict(list)
    above_neighbors_by_row = defaultdict(list)
    for cell in cells:
        if cell.text and not MARKER.fullmatch(cell.text):
            left_neighbors_by_col[cell.col + cell.cols].append(cell)
            above_neighbors_by_row[cell.row + cell.rows].append(cell)
    for cell in cells:
        if cell.node.get("protect") == "1":
            continue
        pos = {**location, "row": cell.row, "col": cell.col}
        nodes = cell.blank_nodes()
        left = [c for c in left_neighbors_by_col[cell.col] if c.row < cell.row + cell.rows and cell.row < c.row + c.rows]
        above = [c for c in above_neighbors_by_row[cell.row] if c.col < cell.col + cell.cols and cell.col < c.col + c.cols]
        neighbors = left or above
        label = _label(neighbors[0].text, "표") if len(neighbors) == 1 else "표"
        if nodes and len(neighbors) == 1:
            first = nodes[0]
            cell_fit = cell.text_fit(first, table, styles)
            yield _slot(pos, label, cell_fit.capacity, [(first, 0, len(first.text or ""))],
                        cell_fit=cell_fit)
        else:
            for i, paragraph in enumerate(cell.paragraphs):
                yield from _inline(paragraph, {**pos, "p": i}, label)


class Form:
    def __init__(self, package_bytes: bytes):
        """Parse an immutable snapshot of the input HWPX package."""
        self._package_bytes = package_bytes
        self.slots = {}
        self.warnings = []
        try:
            with zipfile.ZipFile(BytesIO(self._package_bytes)) as package:
                infos = package.infolist()
                names = package.namelist()
                if (len(infos) > 4096 or len(names) != len(set(names))
                        or sum(info.file_size for info in infos) > PACKAGE_LIMIT):
                    raise ValueError("HWPX 항목이 중복되었거나 압축 해제 크기 제한을 초과함")
                if package.read("mimetype").strip() != b"application/hwp+zip":
                    raise ValueError("HWPX 문서가 아님")
                self.header = _parse(package.read("Contents/header.xml"))
                self.sections = {name: _parse(package.read(name)) for name in names if SECTION.fullmatch(name)}
        except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSyntaxError, RuntimeError, NotImplementedError):
            raise ValueError("HWPX 패키지 또는 본문 XML을 읽을 수 없음") from None
        if not self.sections or any(root.tag != HS + "sec" for root in self.sections.values()):
            raise ValueError("HWPX 본문 구역을 찾을 수 없음")
        styles = {node.get("id"): node
                   for node in self.header.iter(HH + "charPr")}
        for name in sorted(self.sections, key=lambda name: int(SECTION.fullmatch(name)[1])):
            root = self.sections[name]
            location = {"section": int(SECTION.fullmatch(name)[1])}
            for i, table in enumerate(root.iter(HP + "tbl")):
                self._add(name, _table_slots(table, {**location, "table": i}, styles))
            for i, paragraph in enumerate(root.findall(HP + "p")):
                self._add(name, _inline(paragraph, {**location, "p": i}))
        if not self.slots:
            self.warnings.append("인식된 채울 칸이 없음")

    def _add(self, name, slots):
        for slot in slots:
            key = slot.info["id"]
            if key in self.slots:
                raise ValueError("HWPX에서 중복된 칸 위치를 찾음")
            self.slots[key] = (name, slot)

    def read(self):
        return {"fields": [slot.info for _, slot in self.slots.values()], "warnings": self.warnings.copy()}

    def fill(self, values, destination):
        unknown = values.keys() - self.slots.keys()
        if unknown:
            raise ValueError("read_form에서 반환한 칸 ID만 입력할 수 있음")
        filled, remaining = [], []
        warnings = self.warnings.copy()
        edits = defaultdict(list)
        changed = set()
        for key, (name, slot) in self.slots.items():
            info = slot.info
            value = values.get(key)
            if value is not None and info["checkbox"] and type(value) is not bool:
                raise ValueError(f"{key}: 체크박스 값은 true 또는 false여야 함")
            if value is not None and not info["checkbox"] and not isinstance(value, str):
                raise ValueError(f"{key}: 텍스트 칸 값은 문자열이어야 함")
            if value is None or (isinstance(value, str) and not value.strip()):
                remaining.append(key)
                if info["required"]:
                    warnings.append(f"{key} ({info['label']}): 필수 칸이 비어 있음")
                continue
            if info["checkbox"]:
                if value == slot.checked:
                    continue
                value = CHECKBOX_MARKS[value]
            if _INVALID_XML.search(value) or any(c in value for c in "\r\n\t"):
                raise ValueError(f"{key}: 줄바꿈·탭·제어문자 없이 입력해야 함")
            if slot.overflows(value):
                warnings.append(f"{key} ({info['label']}): 글자 수 여유 초과 (약 {info['capacity']}자)")
            slot.edit(value, edits)
            changed.add(name)
            filled.append(key)
        for node, replacements in edits.items():
            text = node.text or ""
            for start, end, value in sorted(replacements, reverse=True):
                text = text[:start] + value + text[end:]
            node.text = text
        self._save(destination, changed)
        return {"path": str(destination), "filled": filled, "remaining": remaining, "warnings": warnings}

    def _save(self, destination, changed):
        # Write a complete package before publishing. A hard link fails if the
        # destination already exists, including symlinks and concurrent outputs.
        try:
            with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
                temporary = os.path.join(directory, "form.hwpx")
                with (zipfile.ZipFile(BytesIO(self._package_bytes)) as source,
                      zipfile.ZipFile(temporary, "w") as target):
                    target.comment = source.comment
                    for info in source.infolist():
                        data = source.read(info)
                        if info.filename in changed:
                            data = etree.tostring(self.sections[info.filename].getroottree(),
                                                  encoding="UTF-8", xml_declaration=True)
                        target.writestr(copy(info), data)
                os.chmod(temporary, 0o600)
                os.link(temporary, destination)
        except FileExistsError:
            raise ValueError("out_path가 이미 존재함. 새 HWPX 파일 이름을 지정하세요") from None
        except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise ValueError("새 HWPX 파일을 저장할 수 없음") from None
