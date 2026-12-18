from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

import pytest
from lxml import etree

from fixtures.form_template import make_form
from korean_report_hwpx import http_security, server
from korean_report_hwpx.format_check import HP


@pytest.fixture
def template(tmp_path):
    return make_form(tmp_path)


def test_read_form_lists_names_and_values(template):
    result = server.read_form(str(template))
    assert {field["name"]: field["value"] for field in result["fields"]} == {
        "신청인": "", "확인": True, "부서": "민원실",
    }
    assert len({field["id"] for field in result["fields"]}) == 3


def test_fill_form_round_trip(template):
    before = template.read_bytes()
    destination = template.with_name("filled.hwpx")
    result = server.fill_form(str(template), {"신청인": "김민원 & 이담당", "확인": False}, str(destination))
    assert result["path"] == str(destination)
    assert len(result["filled"]) == 2
    assert {field["name"]: field["value"] for field in server.read_form(str(destination))["fields"]} == {
        "신청인": "김민원 & 이담당", "확인": False, "부서": "민원실",
    }
    assert template.read_bytes() == before
    with ZipFile(template) as original, ZipFile(destination) as filled:
        assert filled.namelist() == original.namelist()
        section = "Contents/section0.xml"
        original_root = etree.fromstring(original.read(section))
        filled_root = etree.fromstring(filled.read(section))
        assert filled_root.nsmap == original_root.nsmap
        assert filled_root.getprevious().text == "Original form section"
        for name in original.namelist():
            if name != section:
                assert filled.read(name) == original.read(name)


@pytest.mark.parametrize("error", [BadZipFile, RuntimeError, NotImplementedError])
def test_fill_form_reports_save_error_for_unreadable_header(template, monkeypatch, error):
    original_read = ZipFile.read

    def read_entry(package, name, *args, **kwargs):
        filename = name.filename if isinstance(name, ZipInfo) else name
        if filename == "Contents/header.xml":
            raise error
        return original_read(package, name, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "read", read_entry)
    destination = template.with_name("filled.hwpx")
    with pytest.raises(ValueError, match="^새 HWPX 파일을 저장할 수 없음$"):
        server.fill_form(str(template), {"신청인": "김민원"}, str(destination))
    assert not destination.exists()


def test_fill_form_reports_unknown_name(template):
    destination = template.with_name("unknown.hwpx")
    result = server.fill_form(str(template), {"없는 칸": "값"}, str(destination))
    assert result["not_found"] == {"없는 칸": "찾지 못함"}
    assert result["warnings"] == []
    assert result["path"] is None
    assert not destination.exists()


def test_fill_form_warns_by_text_width_and_keeps_full_values(template, tmp_path):
    original = template.read_bytes()
    applicant, = server.read_form(str(template))["remaining_fields"]
    # This cell has 26,764 HWPUNIT of inner width and uses 11 pt with -2% spacing.
    cases = [("latin", "a" * 25, False), ("hangul-fit", "가" * 24, False),
             ("hangul-trailing-spaces", "가" * 24 + "  ", False),
             ("hangul-overflow", "가" * 25, True)]
    for label, text, overflows in cases:
        destination = tmp_path / f"{label}.hwpx"
        result = server.fill_form(str(template), {"신청인": text, "확인": False}, str(destination))
        assert result["path"] == str(destination)
        assert applicant["id"] in result["filled"]
        saved = {field["name"]: field["value"] for field in server.read_form(str(destination))["fields"]}
        assert saved == {"신청인": text, "확인": False, "부서": "민원실"}
        if overflows:
            warning, = result["warnings"]
            assert applicant["id"] in warning and "신청인" in warning and "초과" in warning
        else:
            assert result["warnings"] == []
    assert template.read_bytes() == original


def test_fill_form_uses_two_lines_when_the_cell_has_room(template, tmp_path):
    source = tmp_path / "two-lines.hwpx"
    with ZipFile(template) as original, ZipFile(source, "w") as target:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "Contents/section0.xml":
                root = etree.fromstring(data)
                cell = root.find(f".//{HP}tc[@name='부서']")
                cell.set("hasMargin", "1")
                cell.find(HP + "cellMargin").attrib.update(dict(left="0", right="0", top="0", bottom="0"))
                cell.find(HP + "cellSz").attrib.update(dict(width="2156", height="2860"))
                data = etree.tostring(root)
            target.writestr(entry, data)

    field_id = next(f["id"] for f in server.read_form(str(source))["fields"] if f["name"] == "부서")
    for filename, value in [("fits.hwpx", "가가 가가"), ("trailing-space.hwpx", "가가 가가 ")]:
        fits = server.fill_form(str(source), {field_id: value}, str(tmp_path / filename))
        assert fits["filled"] == [field_id]
        assert fits["warnings"] == []
    longer = server.fill_form(str(source), {field_id: "가가 가가 가"}, str(tmp_path / "extra-line.hwpx"))
    assert longer["filled"] == [field_id]
    warning, = longer["warnings"]
    assert field_id in warning and "부서" in warning


def test_form_http_rejects_paths_outside_output_directory(template, monkeypatch):
    allowed = template.parent / "allowed"
    allowed.mkdir()
    inside = allowed / template.name
    inside.write_bytes(template.read_bytes())
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(allowed))
    context = http_security.current_http.set(http_security.Downloads("", server.out_dir))
    try:
        assert server.read_form(inside.name)["fields"]
        filled = server.fill_form(inside.name, {"신청인": "김민원"}, "filled")
        assert filled["path"] == str(allowed.resolve() / "filled.hwpx")
        assert server.read_form("filled.hwpx")["fields"]
        with pytest.raises(ValueError, match="기본 저장 폴더"):
            server.read_form(str(template))
        with pytest.raises(ValueError, match="기본 저장 폴더"):
            server.fill_form(inside.name, {"신청인": "김민원"}, "../outside.hwpx")
        assert not (template.parent / "outside.hwpx").exists()
    finally:
        http_security.current_http.reset(context)


def test_filled_form_passes_official_format_check(template):
    result = server.fill_form(str(template), {"신청인": "김민원"}, str(template.with_name("checked.hwpx")))
    original = server.check_official_format(str(template))
    checked = server.check_official_format(result["path"])
    assert checked["틀린 규칙 수"] == 0
    assert checked == original
    assert checked["규칙별 결과"][0]["판정"] == "맞음"


def test_fill_form_rejects_existing_destination(template):
    original_bytes = template.read_bytes()
    with pytest.raises(ValueError, match="이미 존재"):
        server.fill_form(str(template), {"신청인": "김민원"}, str(template))
    assert template.read_bytes() == original_bytes


def test_fill_form_rejects_other_extensions(template):
    with pytest.raises(ValueError, match="새 .hwpx 파일 경로"):
        server.fill_form(str(template), {"신청인": "김민원"}, str(template.parent / "form.zip"))


def test_fill_form_adds_extension_and_creates_parent_folders(template):
    destination = template.parent / "new" / "nested" / "filled"
    result = server.fill_form(str(template), {"신청인": "김민원"}, str(destination))
    assert result["path"] == str(destination.with_suffix(".hwpx"))
    assert {field["name"]: field["value"] for field in server.read_form(result["path"])["fields"]}["신청인"] == "김민원"


@pytest.mark.parametrize("existing", [True, False])
def test_fill_form_accepts_local_directory(template, existing):
    directory = template.parent / "output"
    if existing:
        directory.mkdir()
    out_path = str(directory) if existing else f"{directory}/"
    result = server.fill_form(str(template), {"신청인": "김민원"}, out_path)
    assert list(directory.glob("*.hwpx")) == [Path(result["path"])]
    assert server.read_form(result["path"])["fields"]
