import asyncio
import json
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from fixtures.form_template import make_form
from korean_report_hwpx import server
from korean_report_hwpx.format_check import HP
from sample_official import SAMPLE_OFFICIAL


def call_tool(name, **arguments):
    response = asyncio.run(server.mcp.call_tool(name, arguments))
    return json.loads(response.content[0].text)


@pytest.fixture
def template(tmp_path):
    source = tmp_path / "application.hwpx"
    rows = [
        ["항목", "기재 내용"],
        ["담당자", ""],
        ["담당자", "○○○"],
        ["수기 서명", ""],
        ["비고(선택)", ""],
        ["동의", "□"],
    ]
    document = {**SAMPLE_OFFICIAL, "body": [{"type": "table", "rows": rows}]}
    server.build_document(document, "official", out_path=str(source))
    return source


def test_remaining_fields_round_trip_with_duplicate_names(template, tmp_path):
    original = template.read_bytes()
    initial = call_tool("read_form", file=str(template))
    remaining = initial["remaining_fields"]
    assert [(f["name"], f["value"]) for f in remaining] == [
        ("담당자", ""), ("담당자", "○○○"), ("수기 서명", ""), ("비고(선택)", ""),
    ]
    assert all(f in initial["fields"] for f in remaining)
    assert remaining[0]["id"].endswith(".r2.c2")
    assert remaining[1]["id"].endswith(".r3.c2")
    checkbox = next(f for f in initial["fields"] if f["name"] == "동의")
    assert checkbox["value"] is False

    first, second = (f["id"] for f in remaining[:2])
    destination = tmp_path / "partially-filled.hwpx"
    values = {"담당자": "미지정", second: "민원 담당", "없는 칸": "값"}
    result = call_tool("fill_form", file=str(template), values=values, out_path=str(destination))
    assert result["path"] == str(destination)
    assert result["filled"] == [second]
    assert result["ambiguous"] == {"담당자": [first, second]}
    assert result["not_found"] == {"없는 칸": "찾지 못함"}
    assert result["remaining_fields"] == [remaining[0], *remaining[2:]]

    saved = call_tool("read_form", file=result["path"])
    assert saved["remaining_fields"] == result["remaining_fields"]
    assert saved["fields"] == [
        {**f, "value": "민원 담당"} if f["id"] == second else f
        for f in initial["fields"]
    ]
    assert template.read_bytes() == original

    # A filled namesake still makes a name-only request ambiguous.
    unused = tmp_path / "unresolved.hwpx"
    retry = call_tool("fill_form", file=result["path"], values={"담당자": "다음 담당"}, out_path=str(unused))
    assert retry["ambiguous"] == {"담당자": [first, second]}
    assert retry["remaining_fields"] == saved["remaining_fields"]
    assert retry["filled"] == [] and retry["path"] is None
    assert not unused.exists()


@pytest.mark.parametrize("values", [{}, {"담당자": "민원 담당", "없는 칸": "값"}])
def test_no_matching_write_returns_original_remaining_fields(template, tmp_path, values):
    original = template.read_bytes()
    destination = tmp_path / "unused.hwpx"
    initial = server.read_form(str(template))
    result = server.fill_form(str(template), values, str(destination))
    assert result["path"] is None
    assert result["filled"] == []
    assert result["remaining_fields"] == initial["remaining_fields"]
    assert not destination.exists()
    assert template.read_bytes() == original


@pytest.mark.parametrize("replacement", ["", "  ", "○○○", " ○○○ ", "○○○ 민원실"])
def test_remaining_fields_follow_saved_text(tmp_path, replacement):
    source = make_form(tmp_path)
    initial = server.read_form(str(source))
    by_name = {f["name"]: f for f in initial["fields"]}
    assert initial["remaining_fields"] == [by_name["신청인"]]
    result = server.fill_form(
        str(source), {"부서": replacement, "신청인": "김민원", "확인": False},
        str(tmp_path / "changed.hwpx"),
    )
    expected = [] if replacement == "○○○ 민원실" else [{**by_name["부서"], "value": replacement}]
    assert result["remaining_fields"] == expected
    assert server.read_form(result["path"])["remaining_fields"] == expected


@pytest.mark.parametrize(("symbol", "checked"), [("□", False), ("■", True)])
def test_padded_checkbox_does_not_label_the_next_cell(tmp_path, symbol, checked):
    source = tmp_path / "checkbox.hwpx"
    rows = [["항목", "기재 내용", "여백"], ["확인", f" {symbol} ", "○○○"]]
    document = {**SAMPLE_OFFICIAL, "body": [{"type": "table", "rows": rows}]}
    server.build_document(document, "official", out_path=str(source))

    initial = server.read_form(str(source))
    assert initial["remaining_fields"] == []
    checkbox, = initial["fields"]
    assert checkbox["name"] == "확인"
    assert checkbox["value"] is checked

    result = server.fill_form(str(source), {"확인": not checked}, str(tmp_path / "toggled.hwpx"))
    assert result["filled"] == [checkbox["id"]]
    assert result["remaining_fields"] == []
    assert server.read_form(result["path"]) == {
        "fields": [{**checkbox, "value": not checked}], "remaining_fields": [],
    }
    with ZipFile(result["path"]) as saved:
        section = ElementTree.fromstring(saved.read("Contents/section0.xml"))
    cell = section.find(f".//{HP}tc[@name='확인']")
    assert "".join(node.text or "" for node in cell.iter(HP + "t")) == (" □ " if checked else " ■ ")


def test_duplicate_field_is_rejected_before_reinterpreting_its_value(tmp_path):
    template = make_form(tmp_path)
    field, = server.read_form(str(template))["remaining_fields"]
    destination = tmp_path / "duplicate.hwpx"
    values = {field["id"]: "□", field["name"]: "담당자"}
    with pytest.raises(ValueError, match="같은 칸"):
        server.fill_form(str(template), values, str(destination))
    assert not destination.exists()
