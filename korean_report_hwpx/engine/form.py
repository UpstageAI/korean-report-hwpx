"""Read and fill plain-text table cells in an existing HWPX package."""

import os
import re
from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from functools import cached_property, lru_cache
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.dom import Node
from xml.dom.expatbuilder import ExpatBuilderNS
from xml.dom.minidom import Element
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZipFile

from .. import http_security
from ..errors import OUT_OF_SCOPE, ClassifiedValueError
from ..format_check import HP, SECTION
from . import fit
from .xml import PT, _INVALID_XML
from .zip_limits import read_entry

HWP_READ_ONLY = "이 HWP 파일은 읽기만 됩니다. 고치거나 채우려면 한글에서 HWPX로 저장한 뒤 edit_hwpx·fill_form을 쓰세요."
MAX_PACKAGE = 64 * 1024 * 1024
CHECKBOXES = {"□": False, "■": True}
REVIEW_VALUES = {"", "○○○"}
PARAGRAPH_NS = HP[1:-1]
SECTION_NS = "http://www.hancom.co.kr/hwpml/2011/section"
HEAD_NS = "http://www.hancom.co.kr/hwpml/2011/head"
TEXT_NODES = {Node.TEXT_NODE, Node.CDATA_SECTION_NODE}


class SectionParser(ExpatBuilderNS):
    def start_doctype_decl_handler(self, *args):
        raise ClassifiedValueError("DTD가 포함된 HWPX 본문 XML은 지원하지 않음", kind=OUT_OF_SCOPE)


def _elements(node):
    return (child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE)


def _children(node, name, namespace=PARAGRAPH_NS):
    return (
        child for child in _elements(node)
        if child.namespaceURI == namespace and child.localName == name
    )


def _text(node):
    return "".join(child.data for child in node.childNodes if child.nodeType in TEXT_NODES)


def _number(element, attribute, default=0):
    raw = element.getAttribute(attribute) if element is not None else ""
    # HWPUNIT dimensions and style percentages fit in a 32-bit integer.
    if not re.fullmatch(r"-?[0-9]{1,10}", raw):
        return default
    return int(raw)


def _glyph_width(style):
    """글자 모양의 크기·장평·자간으로 한 글자의 폭(HWPUNIT)을 추정한다."""
    em = _number(style, "height", 1000)
    properties = {child.localName: child for child in (_elements(style) if style is not None else ()) if child.namespaceURI == HEAD_NS}

    @lru_cache(maxsize=256)
    def glyph_width(char):
        kind = fit.kind(char)
        script = {"latin": "latin", "upper": "latin", "digit": "latin", "hangul": "hangul"}.get(kind, "symbol")
        pt = em / PT * max(1, _number(properties.get("relSz"), script, 100)) / 100
        ratio = max(1, _number(properties.get("ratio"), script, 100))
        spacing = max(-99, _number(properties.get("spacing"), script))
        return fit.width(char, pt, spacing, ratio)

    return glyph_width


def _overflows(cell, text, style):
    # Trailing spaces do not start another line in the cell.
    text = text.rstrip(" ")
    size = next(_children(cell, "cellSz"), None)
    width, height = _number(size, "width"), _number(size, "height")
    em = _number(style, "height")
    if not text or min(width, height, em) <= 0:
        return False
    if cell.getAttribute("hasMargin") in ("1", "true"):
        margin = next(_children(cell, "cellMargin"), None)
    else:
        table = cell.parentNode.parentNode
        margin = next(_children(table, "inMargin"), None)
    width -= _number(margin, "left") + _number(margin, "right")
    height -= _number(margin, "top") + _number(margin, "bottom")
    # Allow one line and estimate room for wrapped lines at 160% line spacing.
    lines = 1 + max(0, height - em) // max(1, em * 160 // 100)
    glyph_width = _glyph_width(style)

    line = 1
    used = gap = 0
    for token in re.finditer(r" +|[^ ]+", text):
        word = token[0]
        if word[0] == " " and used:
            gap = len(word) * glyph_width(" ")
            continue
        if used:
            if used + gap + sum(map(glyph_width, word)) > width:
                line += 1
                used = 0
            else:
                used += gap
        gap = 0
        for char in word:
            advance = glyph_width(char)
            if advance > width:
                return True
            if used + advance > width:
                line += 1
                used = 0
            if line > lines:
                return True
            used += advance
    return False


@dataclass
class Field:
    section: str
    cell: Element
    runs: list
    nodes: list
    name: str
    value: str

    def describe(self, key):
        return {"id": key, "name": self.name, "value": CHECKBOXES.get(self.value.strip(), self.value)}

    def replace(self, value):
        document = self.cell.ownerDocument
        if not self.nodes:
            run = self.runs[0]
            tag = f"{run.prefix}:t" if run.prefix else "t"
            self.nodes.append(run.appendChild(document.createElementNS(PARAGRAPH_NS, tag)))
        first_text = next((node for node in self.nodes if _text(node)), self.nodes[0])
        for node in self.nodes:
            for child in list(node.childNodes):
                if child.nodeType in TEXT_NODES:
                    node.removeChild(child)
        if value:
            first_text.appendChild(document.createTextNode(value))
        self.value = value
        # Keep an inferred field identifiable after its previously blank cell is filled.
        if not self.cell.getAttribute("name").strip():
            self.cell.setAttribute("name", self.name)
        return first_text.parentNode


def _plain_cell(cell):
    paragraphs = [p for sublist in _children(cell, "subList") for p in _children(sublist, "p")]
    if len(paragraphs) != 1:
        return None
    runs = list(_children(paragraphs[0], "run"))
    nodes = [node for run in runs for node in _elements(run)]
    if not runs or any(node.namespaceURI != PARAGRAPH_NS or node.localName != "t"
                       or any(_elements(node)) for node in nodes):
        return None
    return runs, nodes, "".join(_text(node) for node in nodes)


def _table_fields(section, table, prefix):
    for row_number, row in enumerate(_children(table, "tr"), 1):
        left_label = ""
        for column, cell in enumerate(_children(row, "tc"), 1):
            plain = _plain_cell(cell)
            name = cell.getAttribute("name").strip()
            if plain is not None:
                runs, nodes, value = plain
                text = value.strip()
                can_infer_name = text in REVIEW_VALUES or text in CHECKBOXES
                if not name and can_infer_name and cell.getAttribute("header") != "1":
                    name = left_label
                if name and cell.getAttribute("protect") != "1":
                    yield f"{prefix}.r{row_number}.c{column}", Field(section, cell, runs, nodes, name, value)
                left_label = text if not name and not can_infer_name else ""
            else:
                left_label = ""


def _source(file, root, *, read_only=False):
    path = Path(file).expanduser()
    suffix = path.suffix.lower()
    if suffix == ".hwp" and not read_only:
        raise ClassifiedValueError(HWP_READ_ONLY, kind=OUT_OF_SCOPE)
    if suffix not in (".hwp", ".hwpx"):
        raise ValueError("입력은 .hwpx 파일이어야 함")
    if root is not None:
        path = http_security.output_path(root, file, "", extension=suffix)
    try:
        stream, info = http_security._open_regular(path)
        with stream:
            if info.st_size > MAX_PACKAGE:
                raise ValueError(f"{suffix[1:].upper()} 파일은 64 MiB 이하여야 함")
            data = stream.read(MAX_PACKAGE + 1)
    except OSError:
        raise ValueError(f"읽을 수 있는 일반 {suffix} 파일을 지정해야 함") from None
    if len(data) > MAX_PACKAGE:
        raise ValueError(f"{suffix[1:].upper()} 파일은 64 MiB 이하여야 함")
    return path, data


class Form:
    def __init__(self, data, *, legacy=False):
        self.data = data
        self.source_info = {"format": "hwp", "notice": HWP_READ_ONLY} if legacy else {}
        if legacy:
            from .hwp import sections
            self.sections = sections(data)
        else:
            self.sections = self._package_sections()

    @classmethod
    def open_for_read(cls, file, root):
        path, data = _source(file, root, read_only=True)
        return cls(data, legacy=path.suffix.lower() == ".hwp")

    @cached_property
    def fields(self):
        fields = {}
        for index, (name, section) in enumerate(self.sections.items()):
            for number, table in enumerate(section.documentElement.getElementsByTagNameNS(PARAGRAPH_NS, "tbl"), 1):
                fields.update(_table_fields(name, table, f"s{index}.t{number}"))
        return fields

    def _package_sections(self):
        sections = {}
        read_error = "HWPX 파일 또는 본문 XML을 읽을 수 없음"
        try:
            with ZipFile(BytesIO(self.data)) as package:
                entries = package.infolist()
                if (len(entries) > 4096 or len(package.namelist()) != len(set(package.namelist()))
                        or sum(entry.file_size for entry in entries) > MAX_PACKAGE):
                    raise ValueError("HWPX 항목이 중복되었거나 압축 해제 크기 제한을 초과함")
                if read_entry(package, "mimetype", read_error).strip() != b"application/hwp+zip":
                    raise ValueError("HWPX 문서가 아님")
                names = sorted(
                    (name for name in package.namelist() if SECTION.fullmatch(name)),
                    key=lambda name: (int(SECTION.fullmatch(name)[1]), name),
                )
                for name in names:
                    section = SectionParser().parseString(read_entry(package, name, read_error))
                    root = section.documentElement
                    if root.namespaceURI != SECTION_NS or root.localName != "sec":
                        raise ClassifiedValueError("지원하지 않는 HWPX 본문 XML", kind=OUT_OF_SCOPE)
                    sections[name] = section
        except (BadZipFile, KeyError, ExpatError, OSError, RuntimeError):
            raise ValueError(read_error) from None
        if not sections:
            raise ValueError("HWPX 본문 구역을 찾을 수 없음")
        return sections

    def _remaining_fields(self):
        return [field.describe(key) for key, field in self.fields.items()
                if field.value.strip() in REVIEW_VALUES]

    @cached_property
    def _style_header(self):
        with ZipFile(BytesIO(self.data)) as package:
            try:
                return SectionParser().parseString(package.read("Contents/header.xml")).documentElement
            except (ValueError, ExpatError, LookupError, BadZipFile, OSError, RuntimeError):
                return None

    def _styles(self, group, tag):
        styles = [self._style_header] if self._style_header is not None else []
        for name in ("refList", group, tag):
            styles = [child for node in styles for child in _children(node, name, HEAD_NS)]
        return {style.getAttribute("id"): style for style in styles}

    @cached_property
    def _char_styles(self):
        return self._styles("charProperties", "charPr")

    def read(self):
        return {
            "fields": [field.describe(key) for key, field in self.fields.items()],
            "remaining_fields": self._remaining_fields(),
        }

    def fill(self, values, destination):
        names = defaultdict(list)
        for key, field in self.fields.items():
            names[field.name].append(key)

        filled, missing, ambiguous, changed = [], [], [], set()
        warnings = []
        for name, value in values.items():
            matches = [name] if name in self.fields else names.get(name, [])
            if not matches:
                missing.append(name)
                continue
            if len(matches) > 1:
                ambiguous.append(name)
                continue
            key = matches[0]
            if key in filled:
                raise ValueError("같은 칸에는 이름 또는 ID 중 하나로만 값을 지정하세요")
            field = self.fields[key]
            symbol = field.value.strip()
            if symbol in CHECKBOXES:
                if not isinstance(value, bool):
                    raise ValueError("체크 칸 값은 true 또는 false여야 함")
                value = field.value.replace(symbol, "■" if value else "□")
            elif not isinstance(value, str) or _INVALID_XML.search(value) or any(c in value for c in "\r\n\t"):
                raise ValueError("칸 값은 줄바꿈·탭·제어문자 없는 문자열이어야 함")
            run = field.replace(value)
            if value and _overflows(field.cell, value, self._char_styles.get(run.getAttribute("charPrIDRef"))):
                warnings.append(f"{key} ({field.name}): 입력한 글이 칸 크기를 초과할 수 있습니다.")
            changed.add(field.section)
            filled.append(key)

        result = {
            "path": None, "filled": filled, "warnings": warnings,
            "not_found": {name: "찾지 못함" for name in missing},
            "ambiguous": {name: names[name] for name in ambiguous},
            "remaining_fields": self._remaining_fields(),
        }
        if filled:
            self._save(destination, changed)
            result["path"] = str(destination)
        return result

    def _save(self, destination, changed, replaced=None):
        save_error = "새 HWPX 파일을 저장할 수 없음"
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination.parent) as directory:
                temporary = Path(directory) / "form.hwpx"
                with ZipFile(BytesIO(self.data)) as source, ZipFile(temporary, "w") as target:
                    target.comment = source.comment
                    for entry in source.infolist():
                        name = entry.filename
                        if name in changed:
                            data = self.sections[name].toxml(encoding="UTF-8")
                        elif replaced and name in replaced:
                            data = replaced[name]
                        else:
                            data = read_entry(source, entry, save_error)
                        target.writestr(copy(entry), data)
                temporary.chmod(0o600)
                os.link(temporary, destination)
        except FileExistsError:
            raise ValueError("out_path가 이미 존재함. 새 .hwpx 파일 이름을 지정하세요") from None
        except (BadZipFile, OSError, RuntimeError):
            raise ValueError(save_error) from None


def read(file, root):
    form = Form.open_for_read(file, root)
    return {**form.read(), **form.source_info}


def destination_path(path, out_path, root, default_dir, prefix):
    """새로 저장할 .hwpx 경로. 이미 있는 파일은 저장할 때 막는다."""
    if root is not None:
        if out_path.endswith(os.sep):
            raise ValueError("out_path는 기본 저장 폴더의 .hwpx 파일이어야 함")
        destination = http_security.output_path(root, out_path, f"{prefix}-{uuid4().hex}.hwpx")
    else:
        base = f"{path.stem}_{uuid4().hex}.hwpx"
        if out_path:
            destination = Path(out_path).expanduser()
            if out_path.endswith(("/", os.sep)) or destination.is_dir():
                destination = destination / base
            elif not destination.suffix:
                destination = destination.with_suffix(".hwpx")
            elif destination.suffix.lower() != ".hwpx":
                raise ValueError("out_path에는 새 .hwpx 파일 경로를 지정하세요")
        else:
            destination = default_dir() / base
    return destination


def fill(file, values, out_path, root, default_dir):
    path, data = _source(file, root)
    return Form(data).fill(values, destination_path(path, out_path, root, default_dir, "form"))
