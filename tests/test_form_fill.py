import asyncio
from pathlib import Path
from zipfile import ZipFile

import pytest
from lxml import etree

from fixtures.form_templates import make_forms

from korean_report_hwpx import http_security
from korean_report_hwpx.engine import blank, xml
from korean_report_hwpx.engine.form import HP, CellFit, Form
from korean_report_hwpx.server import fill_form, get_writing_guide, mcp, read_form

SECTION = "Contents/section0.xml"


@pytest.fixture(scope="module")
def form_files(tmp_path_factory):
    return make_forms(tmp_path_factory.mktemp("hwpx_forms"))


def fields(file):
    return {field["label"]: field for field in read_form(str(file))["fields"]}


def test_read_form_table_and_body(form_files):
    found = fields(form_files[0])
    assert set(found) == {"성명 (필수)", "연락처 (선택)", "신청 내용*", "방문", "우편", "신청일", "신청인"}
    name = found["성명 (필수)"]
    assert name == {"id": "section0.table0.row0.col1", "label": "성명 (필수)",
                    "location": {"section": 0, "table": 0, "row": 0, "col": 1},
                    "capacity": 11, "checkbox": False, "required": True}
    assert found["방문"]["checkbox"] is True
    assert found["신청인"]["capacity"] == 4
    assert found["연락처 (선택)"]["required"] is False


def test_fill_preserves_structure_and_reports_warnings(form_files, tmp_path):
    original = form_files[0].read_bytes()
    found = fields(form_files[0])
    values = {"성명 (필수)": "가상 <신청인> & 예시", "방문": True,
              "신청일": "2026. 12. 2.", "신청인": "가나다라"}
    output = tmp_path / "filled.hwpx"
    result = fill_form(str(form_files[0]), {found[k]["id"]: v for k, v in values.items()}, str(output))
    assert result["path"] == str(output)
    assert set(result["filled"]) == {found[k]["id"] for k in values}
    assert set(result["remaining"]) == {found[k]["id"] for k in ("우편", "신청 내용*", "연락처 (선택)")}
    assert any("신청 내용*" in warning and "필수" in warning for warning in result["warnings"])
    assert any("신청일" in warning and "초과" in warning for warning in result["warnings"])
    assert form_files[0].read_bytes() == original
    with ZipFile(form_files[0]) as source, ZipFile(output) as target:
        assert source.namelist() == target.namelist()
        assert target.testzip() is None
        for member in source.namelist():
            if member != SECTION:
                assert source.read(member) == target.read(member)
        before = etree.fromstring(source.read(SECTION))
        after = etree.fromstring(target.read(SECTION))
    text = " ".join(after.itertext())
    assert "가상 <신청인> & 예시" in text
    assert "■ 방문   □ 우편" in text
    assert "신청일 (2026. 12. 2.)" in text
    assert "신청인 가나다라 (서명)" in "".join(after.itertext())
    for root in (before, after):
        for node in root.iter(HP + "t"):
            node.text = None
    assert etree.tostring(before) == etree.tostring(after)


def test_fill_distinguishes_unchecked_from_missing_checkbox(tmp_path):
    source = tmp_path / "checkboxes.hwpx"
    output = tmp_path / "checkboxes_filled.hwpx"
    section = blank.sec_pr(blank.page_settings())
    paragraph = xml.para_xml(0, xml.run_xml(0, section + "<hp:t>□ 방문*   □ 우편*   □ 문자</hp:t>"))
    blank.save(source, blank.header_xml(), blank.section_xml([paragraph]), title="수령 방법")
    found = fields(source)
    visit = found["방문*"]["id"]
    mail = found["우편*"]["id"]
    sms = found["문자"]["id"]

    result = fill_form(str(source), {visit: False, sms: False}, str(output))

    assert result["filled"] == []
    assert result["remaining"] == [mail]
    assert result["warnings"] == [f"{mail} (우편*): 필수 칸이 비어 있음"]
    with ZipFile(source) as before, ZipFile(output) as after:
        assert after.read(SECTION) == before.read(SECTION)


def test_fill_unchecks_a_previously_checked_box(form_files, tmp_path):
    source = form_files[0]
    checked = tmp_path / "checked.hwpx"
    output = tmp_path / "unchecked.hwpx"
    visit = fields(source)["방문"]["id"]
    fill_form(str(source), {visit: True}, str(checked))
    assert fields(checked)["방문"]["id"] == visit

    result = fill_form(str(checked), {visit: False}, str(output))

    assert result["filled"] == [visit]
    assert visit not in result["remaining"]
    with ZipFile(checked) as before, ZipFile(output) as after:
        assert "■ 방문   □ 우편" in before.read(SECTION).decode()
        assert "□ 방문   □ 우편" in after.read(SECTION).decode()


def test_fill_uses_snapshot_if_input_changes_after_parsing(form_files, tmp_path, monkeypatch):
    source = tmp_path / "source.hwpx"
    original = form_files[0].read_bytes()
    source.write_bytes(original)
    field_id = fields(source)["성명 (필수)"]["id"]
    fill = Form.fill

    def fill_after_source_change(self, values, destination):
        source.write_bytes(b"changed after parsing")
        return fill(self, values, destination)

    monkeypatch.setattr(Form, "fill", fill_after_source_change)
    output = tmp_path / "filled.hwpx"
    fill_form(str(source), {field_id: "신청인 이름"}, str(output))
    with ZipFile(form_files[0]) as template, ZipFile(output) as result:
        assert result.namelist() == template.namelist()
        assert result.read("Contents/header.xml") == template.read("Contents/header.xml")
        assert "신청인 이름" in result.read(SECTION).decode()


def test_below_labels_overflow_and_default_unique_output(form_files, tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    found = fields(form_files[1])
    assert found["변경 전"]["location"]["row"] == 1
    changed = found["변경 후 (필수)"]
    assert changed["location"]["col"] == 1
    reason = found["신고 사유"]
    result = fill_form(str(form_files[1]), {changed["id"]: "가" * (changed["capacity"] + 1), reason["id"]: "정정"})
    another = fill_form(str(form_files[1]), {})
    assert result["path"] != another["path"]
    assert Path(result["path"]).parent == tmp_path
    assert any(changed["id"] in w and "초과" in w for w in result["warnings"])
    assert any(changed["id"] in w and "필수" in w for w in another["warnings"])
    with ZipFile(result["path"]) as package:
        assert "신고 사유 정정" in package.read(SECTION).decode()
        assert "위와 같이 신고합니다." in package.read(SECTION).decode()


def test_refuses_existing_output_and_invalid_values(form_files, tmp_path):
    output = tmp_path / "original.hwpx"
    original = form_files[0].read_bytes()
    output.write_bytes(original)
    with pytest.raises(ValueError, match="이미 존재"):
        fill_form(str(output), {}, str(output))
    assert output.read_bytes() == original
    with pytest.raises(ValueError, match="칸 ID"):
        fill_form(str(output), {"unknown": "값"}, str(tmp_path / "new.hwpx"))
    assert not (tmp_path / "new.hwpx").exists()
    with pytest.raises(ValueError, match="true 또는 false"):
        fill_form(str(output), {fields(output)["방문"]["id"]: "true"}, str(tmp_path / "new.hwpx"))


@pytest.mark.parametrize("directory_exists", [False, True])
def test_fill_accepts_folder_without_trailing_slash(form_files, tmp_path, directory_exists):
    folder = tmp_path / "완성 서식"
    if directory_exists:
        folder.mkdir()
    result = fill_form(str(form_files[0]), {}, str(folder))
    output = Path(result["path"])
    assert output.parent == folder
    assert output.suffix == ".hwpx"
    with ZipFile(output) as package:
        assert package.testzip() is None


@pytest.mark.parametrize(("value", "overflows"), [("i" * 23, False), ("i" * 24, True)])
def test_cell_width_distinguishes_latin_from_hangul(form_files, tmp_path, value, overflows):
    field = fields(form_files[0])["성명 (필수)"]
    output = tmp_path / "filled.hwpx"
    result = fill_form(str(form_files[0]), {field["id"]: value}, str(output))
    assert any(field["id"] in warning and "초과" in warning for warning in result["warnings"]) == overflows


def test_cell_fit_reuses_glyph_measurements(monkeypatch):
    measurements = []
    measure = CellFit._measure_glyph

    def record_measurement(self, char):
        measurements.append(char)
        return measure(self, char)

    monkeypatch.setattr(CellFit, "_measure_glyph", record_measurement)
    cell = CellFit(width=10000, lines=1, pt=10, style=None)
    assert cell.capacity > 0
    assert not cell.overflows("가a")
    assert not cell.overflows("a가")
    assert measurements == ["가", "a"]


@pytest.mark.parametrize(("value", "overflows"), [
    ("ABCD", False), ("ABCDE", True), ("가나다라", False), ("가나다라마", True),
])
def test_inline_capacity_counts_characters(form_files, tmp_path, value, overflows):
    source = form_files[1]
    field = fields(source)["신고 사유"]
    assert field["capacity"] == 4
    result = fill_form(str(source), {field["id"]: value}, str(tmp_path / "filled.hwpx"))
    assert any(field["id"] in warning and "초과" in warning for warning in result["warnings"]) == overflows


def test_form_tools_guide_and_input_scope(form_files):
    registered = {tool.name for tool in asyncio.run(mcp.list_tools())}
    assert {"read_form", "fill_form"} <= registered
    assert "개인정보" in get_writing_guide("form")["guide"]
    with pytest.raises(ValueError, match="다른 이름으로 저장"):
        read_form("구형 양식.hwp")
    token = http_security.current_http.set(object())
    try:
        with pytest.raises(ValueError, match="로컬 stdio"):
            read_form(str(form_files[0]))
        with pytest.raises(ValueError, match="로컬 stdio"):
            fill_form(str(form_files[0]), {})
    finally:
        http_security.current_http.reset(token)
