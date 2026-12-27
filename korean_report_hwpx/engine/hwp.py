"""HWP 5.x의 본문을 읽기 도구가 사용하는 구역·문단·표 DOM으로 옮긴다."""

import re
import struct
import zlib
from xml.dom.minidom import Document

from ..errors import OUT_OF_SCOPE, ClassifiedValueError
from .cfb import CompoundFile
from .form import PARAGRAPH_NS, SECTION_NS
from .zip_limits import MAX_ENTRIES, MAX_ENTRY_BYTES, MAX_TOTAL_BYTES

# 한컴 「HWP 5.0 문서 파일 구조」
PARA_HEADER, PARA_TEXT, CTRL_HEADER, LIST_HEADER, TABLE = 66, 67, 71, 72, 77
MAX_RECORDS = 200_000
MAX_DEPTH = 64
MAX_CHARACTERS = 2_000_000
MAX_INLINE = 200_000   # 탭·줄바꿈 같은 제어는 글자마다 DOM 요소가 하나씩 생기므로 따로 묶는다
MAX_CELL_AREA = 500_000
REGIONS = {b"tbl ": "tbl", b"head": "header", b"foot": "footer", b"fn  ": "footNote",
           b"en  ": "endNote", b"gso ": "drawText", b"tcmt": "hiddenComment"}
CONTROL = re.compile(rb"[\x00-\x1f]\x00")
INLINE = {9: "tab", 10: "lineBreak", 24: "hyphen", 30: "nbSpace", 31: "fwSpace"}
# 예약 코드도 인라인/확장 제어의 8 WCHAR 길이를 따른다.
LONG_CONTROL = {*range(1, 10), 11, 12, *range(14, 24)}


def _damaged(part):
    return ValueError(f"손상된 HWP 문서입니다({part}).")


class _Budget:
    def __init__(self):
        self.bytes = self.records = self.characters = self.area = self.inline = 0

    def unpack(self, raw, compressed):
        limit = min(MAX_ENTRY_BYTES, MAX_TOTAL_BYTES - self.bytes)
        if compressed:
            decoder = zlib.decompressobj(-15)
            try:
                raw = decoder.decompress(raw, limit + 1)
            except zlib.error:
                raise _damaged("압축 데이터") from None
            if len(raw) <= limit:
                if not decoder.eof:
                    raise _damaged("잘린 압축 스트림")
                trailer = decoder.unused_data
                if trailer and trailer != struct.pack("<II", zlib.crc32(raw), len(raw)):
                    raise _damaged("압축 스트림 끝의 검사값")
        if len(raw) > limit:
            raise ValueError("HWP 압축 해제 크기 상한을 초과했습니다.")
        self.bytes += len(raw)
        return memoryview(raw)

    def walk(self, data):
        pos = 0
        while pos < len(data):
            if len(data) - pos < 4:
                raise _damaged("레코드 머리 길이")
            header, = struct.unpack_from("<I", data, pos)
            pos += 4
            size, level = header >> 20, (header >> 10) & 1023
            if size == 4095:
                if len(data) - pos < 4:
                    raise _damaged("확장 레코드 길이")
                size, = struct.unpack_from("<I", data, pos)
                pos += 4
            if size > len(data) - pos or level > MAX_DEPTH:
                raise _damaged("레코드 길이 또는 중첩 깊이")
            self.records += 1
            if self.records > MAX_RECORDS:
                raise ValueError("HWP 레코드 수 상한을 초과했습니다.")
            yield header & 1023, level, data[pos:pos + size]
            pos += size


def _paragraph_text(run, payload, budget):
    # 제어 안에는 임의의 이진 값이 들어간다. 정렬된 WCHAR 경계에서 제어를
    # 건너뛰고, 실제 글 구간만 UTF-16으로 읽어 보충 평면 문자도 보존한다.
    data = payload.tobytes()
    text = _child(run, "t")
    start = cursor = 0
    try:
        while match := CONTROL.search(data, cursor):
            pos = match.start()
            if pos % 2:
                cursor = pos + 1
                continue
            if start < pos:
                text.appendChild(run.ownerDocument.createTextNode(data[start:pos].decode("utf-16le")))
            code = data[pos]
            if code in INLINE:
                budget.inline += 1
                if budget.inline > MAX_INLINE:
                    raise ValueError("HWP 탭·줄바꿈 등 제어 문자 수 상한을 초과했습니다.")
                _child(text, INLINE[code])
            start = pos + (16 if code in LONG_CONTROL else 2)
            if start > len(data) or (code in LONG_CONTROL and data[start - 2:start] != match[0]):
                raise _damaged("문단 제어 문자 길이")
            cursor = start
        if start < len(data):
            text.appendChild(run.ownerDocument.createTextNode(data[start:].decode("utf-16le")))
    except UnicodeDecodeError:
        raise _damaged("문단 글 인코딩") from None


def _child(parent, name, **attributes):
    node = parent.ownerDocument.createElementNS(PARAGRAPH_NS, "hp:" + name)
    parent.appendChild(node)
    for key, value in attributes.items():
        node.setAttribute(key, str(value))
    return node


class _Container:
    """제어 하나가 소유한 문단들. 표에서는 LIST_HEADER마다 새 칸을 연다."""

    def __init__(self, level, node):
        self.level = level
        self.node = self.parent = node
        self.run = None
        self.dimensions = None
        self.rows = {}
        self.covered = set()
        self.cells_left = []
        self.paragraphs_left = 0

    def finish(self):
        if self.node.localName == "tbl" and (
            self.dimensions is None or self.paragraphs_left or any(self.cells_left)
        ):
            raise _damaged("표 정보, 칸 또는 칸 문단 누락")

    def list_header(self, data):
        self.run = None
        if self.node.localName != "tbl":
            return
        if self.dimensions is None:  # TABLE 레코드 앞의 목록은 표 캡션이다.
            self.parent = _child(self.node, "caption")
            return
        if self.paragraphs_left:
            raise _damaged("표 칸의 문단 수")
        if len(data) < 34:
            raise _damaged("표 칸 정보 길이")
        col, row, across, down = struct.unpack_from("<4H", data, 8)
        rows, columns = self.dimensions
        if not across or not down or col + across > columns or row + down > rows:
            raise _damaged("표 칸 주소 또는 합친 범위")
        if self.cells_left[row] <= 0:
            raise _damaged("표 행의 칸 수")
        self.cells_left[row] -= 1
        self.paragraphs_left, = struct.unpack_from("<H", data)
        for y in range(row, row + down):
            for x in range(col, col + across):
                address = y << 16 | x
                if address in self.covered:
                    raise _damaged("겹치는 표 칸 주소")
                self.covered.add(address)
        if row not in self.rows:
            self.rows[row] = _child(self.node, "tr")
        cell = _child(self.rows[row], "tc")
        _child(cell, "cellAddr", colAddr=col, rowAddr=row)
        if across != 1 or down != 1:
            _child(cell, "cellSpan", colSpan=across, rowSpan=down)
        self.parent = _child(cell, "subList")


def _section(records, budget):
    section = Document()
    root = section.appendChild(section.createElementNS(SECTION_NS, "hs:sec"))
    stack = [_Container(-1, root)]
    for tag, level, payload in records:
        while stack[-1].level >= level:
            stack.pop().finish()
        owner = stack[-1]
        if tag == PARA_HEADER:
            if len(payload) < 22:
                raise _damaged("문단 머리")
            if owner.dimensions is not None:
                if not owner.paragraphs_left:
                    raise _damaged("표 칸의 문단 수")
                owner.paragraphs_left -= 1
            owner.run = _child(_child(owner.parent, "p"), "run")
        elif tag == PARA_TEXT:
            if owner.run is None or len(payload) % 2:
                raise _damaged("문단 글")
            budget.characters += len(payload) // 2
            if budget.characters > MAX_CHARACTERS:
                raise ValueError("HWP 문단 글자 수 상한을 초과했습니다.")
            _paragraph_text(owner.run, payload, budget)
        elif tag == CTRL_HEADER:
            if owner.run is None or len(payload) < 4:
                raise _damaged("문단 제어")
            name = REGIONS.get(bytes(payload[:4])[::-1], "ctrl")
            stack.append(_Container(level, _child(owner.run, name)))
        elif tag == TABLE:
            if owner.node.localName != "tbl" or owner.dimensions is not None or len(payload) < 8:
                raise _damaged("표 정보")
            owner.dimensions = struct.unpack_from("<HH", payload, 4)
            if not all(owner.dimensions):
                raise _damaged("표 행·열 수")
            rows, columns = owner.dimensions
            if len(payload) < 20 + rows * 2:
                raise _damaged("표 행별 칸 수 길이")
            owner.cells_left = list(struct.unpack_from(f"<{rows}H", payload, 18))
            budget.area += rows * columns
            if budget.area > MAX_CELL_AREA:
                raise ValueError("HWP 표 칸 수 상한을 초과했습니다.")
        elif tag == LIST_HEADER:
            owner.list_header(payload)
    for owner in stack:
        owner.finish()
    if not root.firstChild:
        raise _damaged("본문 구역에 문단 없음")
    return section


def sections(data):
    compound = CompoundFile(data)
    header = compound.read("FileHeader")
    if len(header) < 256 or header[:32].rstrip(b"\0") != b"HWP Document File":
        raise _damaged("FileHeader 서명 또는 길이")
    if header[35] != 5:
        raise ClassifiedValueError(f"HWP {header[35]}.x 문서는 지원하지 않습니다. HWP 5.x 문서를 지정하세요.", kind=OUT_OF_SCOPE)
    flags, = struct.unpack_from("<I", header, 36)
    if flags & (2 | 1 << 4 | 1 << 8 | 1 << 10):
        raise ClassifiedValueError("암호 또는 DRM으로 보호된 HWP 문서는 읽을 수 없습니다.", kind=OUT_OF_SCOPE)
    if flags & 4:
        raise ClassifiedValueError("배포용 HWP 문서는 읽을 수 없습니다.", kind=OUT_OF_SCOPE)
    budget = _Budget()
    docinfo = budget.unpack(compound.read("DocInfo"), flags & 1)
    count = None
    for tag, level, payload in budget.walk(docinfo):
        if tag == 16 and level == 0:
            if len(payload) < 26 or count is not None:
                raise _damaged("DocInfo 문서 속성")
            count, = struct.unpack_from("<H", payload)
    names = [p for p in compound.streams if len(p) == 2 and p[0] == "BodyText" and re.fullmatch(r"Section[0-9]+", p[1])]
    if count and count > MAX_ENTRIES:
        raise ValueError("HWP 본문 구역 수 상한을 초과했습니다.")
    if not count or count != len(names):
        raise _damaged("DocInfo와 본문 구역 수")
    result = {}
    for index in range(count):
        body = budget.unpack(compound.read("BodyText", f"Section{index}"), flags & 1)
        result[f"Contents/section{index}.xml"] = _section(budget.walk(body), budget)
    return result
