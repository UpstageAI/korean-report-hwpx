"""표본 없이 만든 CFB의 HWP 5.x 문서를 공개 도구로 읽는다."""

import struct
import zlib
from zipfile import ZipFile

import pytest

from korean_report_hwpx import http_security, server
from korean_report_hwpx.engine import hwp

FREE, END = 0xFFFFFFFF, 0xFFFFFFFE


def record(tag, level, data):
    header = tag | level << 10 | min(len(data), 4095) << 20
    length = struct.pack("<I", len(data)) if len(data) >= 4095 else b""
    return struct.pack("<I", header) + length + data


def control(code, name):
    return struct.pack("<H4s8xH", code, name[::-1], code)


def paragraph(level, text="", controls=b""):
    chars = text.encode("utf-16le") + controls + b"\r\0"
    head = struct.pack("<IIHBBHHHI", len(chars) // 2, 0, 0, 0, 0, 1, 0, 1, 0)
    return record(66, level, head) + (record(67, level + 1, chars) if text or controls else b"")


def table():
    cells = []
    rows = [[("성명", 2), ("", 1)], [("순번", 1), ("소속", 1), ("직위", 1)],
            [("1", 1), ("", 1), ("", 1)]]
    for row, values in enumerate(rows):
        col = 0
        for text, across in values:
            cells.append(record(72, 2, struct.pack("<II4HII10x", 1, 0, col, row, across, 1, 2000, 1000)))
            cells.append(paragraph(2, text))
            col += across
    return (record(71, 1, b" lbt" + bytes(40))
            + record(77, 2, struct.pack("<IHH10x3H4x", 0, 3, 3, 2, 3, 3))
            + b"".join(cells))


def section():
    tab = control(9, b"\0" * 4)
    body = (paragraph(0, "첫 문단𠀀", tab) + paragraph(0, "둘째 문단", control(11, b"tbl ")) + table())
    for name, text in [(b"head", "머리말 본문"), (b"foot", "꼬리말 본문"), (b"fn  ", "각주 본문"),
                       (b"en  ", "미주 본문"), (b"gso ", "글상자 본문")]:
        body += (paragraph(0, controls=control(11, name)) + record(71, 1, name[::-1] + bytes(8))
                 + record(72, 2, bytes(8)) + paragraph(2, text))
    return body


def raw_deflate(data):
    compressor = zlib.compressobj(wbits=-15)
    return compressor.compress(data) + compressor.flush()


def document(body=None, flags=0, docinfo=None, *, unit=512, extra_sections=()):
    """일반 스트림과 미니 스트림을 각각 FAT·MiniFAT 체인에 둔다."""
    if body is None:
        body = section()
    if docinfo is None:
        docinfo = record(16, 0, struct.pack("<H24x", 1 + len(extra_sections)))
    header = b"HWP Document File".ljust(32, b"\0") + struct.pack("<II216x", 0x05010001, flags)
    streams = [header, docinfo, body, *extra_sections]
    if flags & 1:
        streams[1:] = [raw_deflate(s) for s in streams[1:]]
    sectors = [bytes(unit)]   # FAT
    fat = [0xFFFFFFFD]
    minis, minifat = bytearray(), []

    def allocate(data):
        start = len(fat)
        for pos in range(0, len(data), unit):
            sectors.append(data[pos:pos + unit].ljust(unit, b"\0"))
            fat.append(len(fat) + 1)
        fat[-1] = END
        return start

    entries = []
    for data in streams:
        if len(data) >= 4096:
            entries.append((allocate(data), len(data)))
        else:
            entries.append((len(minifat), len(data)))
            count = (len(data) + 63) // 64
            minis.extend(data.ljust(count * 64, b"\0"))
            minifat.extend(range(len(minifat) + 1, len(minifat) + count + 1))
            minifat[-1] = END
    mini_root = allocate(minis)
    mini_fat = allocate(struct.pack(f"<{len(minifat)}I", *minifat).ljust(unit, b"\xff"))

    def entry(name, kind, child=FREE, left=FREE, right=FREE, stream=(END, 0)):
        name_bytes = (name + "\0").encode("utf-16le")
        data = bytearray(128)
        data[:len(name_bytes)] = name_bytes
        struct.pack_into("<HBBIII", data, 64, len(name_bytes), kind, 1, left, right, child)
        struct.pack_into("<IQ", data, 116, *stream)
        return data

    directory = allocate(b"".join([
        entry("Root Entry", 5, child=3, stream=(mini_root, len(minis))),
        entry("FileHeader", 2, stream=entries[0]), entry("DocInfo", 2, stream=entries[1]),
        entry("BodyText", 1, child=4, left=2, right=1),
        *(entry(f"Section{i}", 2, stream=stream, right=5 + i if i < len(extra_sections) else FREE)
          for i, stream in enumerate(entries[2:])),
    ]))
    sectors[0] = struct.pack(f"<{len(fat)}I", *fat).ljust(unit, b"\xff")
    superblock = bytearray(unit)
    superblock[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    version, shift = (3, 9) if unit == 512 else (4, 12)
    struct.pack_into("<5H", superblock, 24, 0x3E, version, 0xFFFE, shift, 6)
    struct.pack_into("<9I", superblock, 40, len(fat) - directory if version == 4 else 0, 1, directory, 0, 4096, mini_fat, 1, END, 0)
    superblock[76:512] = bytes(4) + b"\xff" * 432
    return superblock + b"".join(sectors)


@pytest.mark.parametrize("flags", [0, 1])
def test_read_hwp(tmp_path, flags):
    path = tmp_path / "서식.HWP"
    path.write_bytes(document(flags=flags))
    result = server.read_hwpx(str(path), include_empty=True)
    assert result["format"] == "hwp" and "HWPX로 저장" in result["notice"]
    assert result["paragraphs"][:4] == [
        {"id": "s0.p1", "text": "첫 문단𠀀\t"}, {"id": "s0.p2", "text": "둘째 문단"},
        {"id": "s0.p3", "text": "성명", "where": "표 1행 1열"},
        {"id": "s0.p4", "text": "", "where": "표 1행 3열(왼쪽: 성명)"},
    ]
    assert [item["where"] for item in result["paragraphs"][-5:]] == ["머리말", "꼬리말", "각주", "미주", "글상자"]
    assert server.read_hwpx(str(path), limit=1)["next_start"] == 1
    assert server.read_hwpx(str(path), start=1, limit=1)["paragraphs"] == [result["paragraphs"][1]]
    assert server.read_hwpx(str(path), query="둘째")["total"] == 1
    blanks = server.read_hwpx(str(path), blanks=True)
    assert blanks["format"] == "hwp" and blanks["notice"] == result["notice"]
    assert blanks["slots"] == [{"id": "s0.p4", "name": "성명"}]
    assert blanks["lists"] == [{"table": 1, "columns": ["순번", "소속", "직위"], "rows": [["s0.p8", "s0.p9", "s0.p10"]]}]
    form = server.read_form(str(path))
    assert form["fields"] == form["remaining_fields"] == [
        {"id": "s0.t1.r1.c2", "name": "성명", "value": ""},
        {"id": "s0.t1.r3.c2", "name": "1", "value": ""},
    ]
    assert form["format"] == "hwp" and form["notice"] == result["notice"]


def test_hwp_hwpx_equivalent(tmp_path):
    hwp_path = tmp_path / "표.hwp"
    hwp_path.write_bytes(document(body=paragraph(0, "안내") + paragraph(0) + table()))
    hwpx_path = hwp_path.with_suffix(".hwpx")
    def para(t):
        return f"<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p>"
    def cell(r, c, span, t):
        return (f'<hp:tc><hp:cellAddr rowAddr="{r}" colAddr="{c}"/><hp:cellSpan rowSpan="1" colSpan="{span}"/>'
                f'<hp:subList>{para(t)}</hp:subList></hp:tc>')
    rows = [cell(0, 0, 2, "성명") + cell(0, 2, 1, ""),
            "".join(cell(1, c, 1, t) for c, t in enumerate(["순번", "소속", "직위"])),
            "".join(cell(2, c, 1, t) for c, t in enumerate(["1", "", ""]))]
    table_xml = "<hp:tbl>" + "".join(f"<hp:tr>{row}</hp:tr>" for row in rows) + "</hp:tbl>"
    with ZipFile(hwpx_path, "w") as z:
        z.writestr("mimetype", b"application/hwp+zip")
        z.writestr("Contents/section0.xml", f'<hs:sec xmlns:hs="{hwp.SECTION_NS}" xmlns:hp="{hwp.PARAGRAPH_NS}">'
                   + para("안내") + f"<hp:p><hp:run>{table_xml}</hp:run></hp:p></hs:sec>")
    for tool, options in [(server.read_hwpx, {"include_empty": True}), (server.read_hwpx, {"blanks": True}),
                          (server.read_form, {})]:
        actual = tool(str(hwp_path), **options)
        del actual["format"], actual["notice"]
        assert actual == tool(str(hwpx_path), **options)


def test_regular_stream_extended_record(tmp_path):
    path = tmp_path / "긴문단.hwp"
    text = "긴문단" * 800
    path.write_bytes(document(paragraph(0, text)))
    assert server.read_hwpx(str(path))["paragraphs"] == [{"id": "s0.p1", "text": text}]


@pytest.mark.parametrize("data,message", [
    (document(flags=2), "암호"), (document(flags=4), "배포용"),
    (b"HWP Document File V3.00", "3.x 이하"), (b"truncated", "손상"),
    (document(body=b"\xff"), "레코드"), (document(body=record(67, 1, b"bad")), "문단"),
    (document(docinfo=record(16, 0, bytes(26))), "구역 수"),
])
def test_reject_hwp(tmp_path, data, message):
    path = tmp_path / "입력.hwp"
    path.write_bytes(data)
    with pytest.raises(ValueError, match=message):
        server.read_hwpx(str(path))


def test_cfb_cycle(tmp_path):
    path = tmp_path / "고리.hwp"
    data = document()
    directory, = struct.unpack_from("<I", data, 48)
    struct.pack_into("<I", data, 512 + directory * 4, directory)
    path.write_bytes(data)
    with pytest.raises(ValueError, match="섹터 고리"):
        server.read_form(str(path))


def test_hwp_limits(tmp_path, monkeypatch):
    path = tmp_path / "상한.hwp"
    path.write_bytes(document(body=record(100, 0, bytes(100_000)), flags=1))
    monkeypatch.setattr(hwp, "MAX_ENTRY_BYTES", 4096)
    with pytest.raises(ValueError, match="압축 해제 크기"):
        server.read_form(str(path))
    path.write_bytes(document(body=paragraph(0, "본문") + record(100, 0, b"") * 50))
    monkeypatch.setattr(hwp, "MAX_RECORDS", 20)
    with pytest.raises(ValueError, match="레코드 수"):
        server.read_hwpx(str(path))
    # 줄바꿈 같은 한 글자 제어는 요소를 하나씩 만들므로 글자 수와 따로 막는다(작은 파일로 큰 메모리 쓰기 방지).
    path.write_bytes(document(body=paragraph(0, "가\n" * 30)))
    monkeypatch.setattr(hwp, "MAX_INLINE", 10)
    with pytest.raises(ValueError, match="제어 문자 수"):
        server.read_hwpx(str(path))


@pytest.mark.parametrize("tool,args", [(server.edit_hwpx, ([],)), (server.fill_form, ({},)),
                                       (server.check_official_format, ())])
def test_hwp_read_only(tmp_path, tool, args):
    with pytest.raises(ValueError, match="HWPX로 저장한 뒤 edit_hwpx·fill_form"):
        tool(str(tmp_path / "문서.hwp"), *args)


def test_http_hwp(tmp_path, monkeypatch):
    root = tmp_path / "output"
    root.mkdir()
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(root))
    path = root / "문서.hwp"
    path.write_bytes(document())
    link = root / "링크.hwp"
    link.symlink_to(path)
    ctx = http_security.current_http.set(object())
    try:
        assert server.read_hwpx(path.name)["format"] == "hwp"
        assert server.read_form(str(path))["format"] == "hwp"
        for other in (str(tmp_path / path.name), "../문서.hwp", "sub/문서.hwp", "sub\\문서.hwp", str(link)):
            with pytest.raises(ValueError):
                server.read_hwpx(other)
    finally:
        http_security.current_http.reset(ctx)


def test_v4_and_section_order(tmp_path):
    path = tmp_path / "여러구역.hwp"
    path.write_bytes(document(paragraph(0, "시작"), unit=4096,
                              extra_sections=[paragraph(0, str(i)) for i in range(1, 12)]))
    result = server.read_hwpx(str(path))
    assert result["paragraphs"] == [{"id": "s0.p1", "text": "시작"}, *[
        {"id": f"s{i}.p1", "text": str(i)} for i in range(1, 12)]]


def test_cell_overlap_and_controls(tmp_path):
    path = tmp_path / "입력.hwp"
    one = record(72, 2, struct.pack("<II4HII10x", 1, 0, 0, 0, 2, 1, 2000, 1000))
    path.write_bytes(document(paragraph(0) + table().replace(one, one + paragraph(2) + one)))
    with pytest.raises(ValueError, match="겹치는 표 칸"):
        server.read_hwpx(str(path))
    # 누름틀의 표시 글은 문단에, 필드 명령은 별도 레코드에 있다.
    field = control(3, b"%clk") + "기입한 값".encode("utf-16le") + control(4, b"\0" * 4)
    path.write_bytes(document(paragraph(0, "항목\x1e", field) + record(71, 1, b"klc%" + bytes(8))))
    assert server.read_hwpx(str(path))["paragraphs"][0]["text"] == "항목 기입한 값"
    path.write_bytes(document(paragraph(0, "깨진 제어\x03")))
    with pytest.raises(ValueError, match="제어 문자"):
        server.read_hwpx(str(path))


def test_difat_extension_and_cycle(tmp_path):
    # 헤더의 FAT 주소 109개를 넘겨 다음 DIFAT 섹터에서 마지막 주소를 읽는다.
    path = tmp_path / "큰복합문서.hwp"
    data = document()
    sector_count = 109 * 128 + 1
    first_extra = sector_count - 110
    difat = sector_count - 1
    fat_ids = [0, *range(first_extra, difat)]
    fat = [FREE] * (128 * 110)
    fat[:128] = struct.unpack_from("<128I", data, 512)
    for sid in fat_ids:
        fat[sid] = 0xFFFFFFFD
    fat[difat] = 0xFFFFFFFC
    data.extend(bytes((sector_count + 1) * 512 - len(data)))
    for index, sid in enumerate(fat_ids):
        struct.pack_into("<128I", data, (sid + 1) * 512, *fat[index * 128:(index + 1) * 128])
    struct.pack_into("<109I", data, 76, *fat_ids[:109])
    struct.pack_into("<I", data, 44, 110)
    struct.pack_into("<II", data, 68, difat, 1)
    struct.pack_into("<128I", data, (difat + 1) * 512, fat_ids[-1], *([FREE] * 126), END)
    path.write_bytes(data)
    assert server.read_form(str(path))["fields"][0]["name"] == "성명"
    struct.pack_into("<I", data, len(data) - 4, difat)
    path.write_bytes(data)
    with pytest.raises(ValueError, match="섹터 고리"):
        server.read_hwpx(str(path))


def test_bad_compression_and_mini_cycle(tmp_path):
    path = tmp_path / "손상.hwp"
    data = document(flags=1)
    # 미니 스트림 첫 네 섹터는 256바이트 FileHeader, 다음은 DocInfo.
    data[2 * 512 + 256:2 * 512 + 260] = b"\xff" * 4
    path.write_bytes(data)
    with pytest.raises(ValueError, match="압축"):
        server.read_hwpx(str(path))
    data = document()
    mini_fat, = struct.unpack_from("<I", data, 60)
    struct.pack_into("<I", data, (mini_fat + 1) * 512, 0)
    path.write_bytes(data)
    with pytest.raises(ValueError, match="섹터 고리"):
        server.read_form(str(path))


def test_truncated_table_records(tmp_path):
    path = tmp_path / "잘린표.hwp"
    # 레코드 경계에서 잘려도 표가 선언한 마지막 칸의 문단 수로 알아낸다.
    path.write_bytes(document(paragraph(0) + table()[:-len(paragraph(2))]))
    with pytest.raises(ValueError, match="칸 문단 누락"):
        server.read_hwpx(str(path))


def test_table_caption_and_nested_cell(tmp_path):
    path = tmp_path / "중첩표.hwp"
    inner = (record(71, 3, b" lbt" + bytes(40)) +
             record(77, 4, struct.pack("<IHH10xH4x", 0, 1, 1, 1)) +
             record(72, 4, struct.pack("<II4HII10x", 1, 0, 0, 0, 1, 1, 2000, 1000)) +
             paragraph(4, "안쪽"))
    outer = (record(71, 1, b" lbt" + bytes(40)) + record(72, 2, bytes(22)) + paragraph(2, "표 설명") +
             record(77, 2, struct.pack("<IHH10xH4x", 0, 1, 2, 2)) +
             record(72, 2, struct.pack("<II4HII10x", 1, 0, 0, 0, 1, 1, 2000, 1000)) +
             paragraph(2, "바깥", control(11, b"tbl ")) + inner +
             record(72, 2, struct.pack("<II4HII10x", 1, 0, 1, 0, 1, 1, 2000, 1000)) +
             paragraph(2, "다음 칸"))
    path.write_bytes(document(paragraph(0, controls=control(11, b"tbl ")) + outer))
    result = server.read_hwpx(str(path))
    assert [p["text"] for p in result["paragraphs"]] == ["표 설명", "바깥", "안쪽", "다음 칸"]
    assert result["paragraphs"][-1]["where"].startswith("표 1행 2열")
