"""첫 연결에서 받은 안내만으로 작성·수정 순서와 종류별 상세 안내를 찾을 수 있다."""
import asyncio
import re
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from korean_report_hwpx import server

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def first_call():
    async def connect():
        params = StdioServerParameters(command=sys.executable, args=["-m", "korean_report_hwpx.server"], cwd=ROOT)
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            handshake = await client.initialize()
            listing = await client.list_tools()
            return handshake.instructions, {tool.name: tool for tool in listing.tools}

    return asyncio.run(connect())


def test_writing_order(first_call):
    instructions, _ = first_call
    assert instructions.index("get_writing_guide") < instructions.index("build_document")
    for label, steps in (
        ("보도자료", ("get_writing_guide", "draft_press_structure", "다듬기", "check_structure", "build_document")),
        ("일반", ("get_writing_guide", "구조 JSON", "check_structure", "build_document")),
    ):
        route = next(line for line in instructions.splitlines() if label in line and "→" in line)
        positions = [route.index(step) for step in steps]
        assert positions == sorted(positions), route


def test_received_file_order(first_call):
    instructions, _ = first_call
    assert re.search(r"read_hwpx\s*→\s*edit_hwpx", instructions)
    assert re.search(r"read_form\s*→\s*fill_form", instructions)


def test_file_tools_keep_http_limit_visible(first_call):
    _, tools = first_call   # HTTP에서 받는 파일 위치 제한은 설명만 보고도 알 수 있어야 한다
    for name in ("check_official_format", "read_form", "fill_form", "read_hwpx", "edit_hwpx"):
        assert "HTTP에서는 기본 저장 폴더" in tools[name].description, name


def test_tools_point_to_the_guide_before_their_parameters(first_call):
    _, tools = first_call
    for name in ("build_document", "check_structure"):
        intro, _, _ = tools[name].description.partition("structure:")
        assert "get_writing_guide(doc_type)" in intro


def test_each_input_has_a_one_line_description(first_call):
    _, tools = first_call
    alias = tools["build_from_structure"]   # 별칭은 build_document 설명을 가리키고 입력이 같다
    assert "build_document" in alias.description
    same = ("properties", "required")   # 스키마 제목(…Arguments)은 mcp 판에 따라 도구 이름을 따라가므로 비교하지 않는다
    assert {k: alias.input_schema.get(k) for k in same} == {k: tools["build_document"].input_schema.get(k) for k in same}
    for tool in tools.values():
        if tool is alias:
            continue
        for name in tool.input_schema["properties"]:
            assert re.search(rf"^{re.escape(name)}:[ \t]*\S.+$", tool.description, re.MULTILINE), (tool.name, name)


def test_appeal_route_and_form_keys(first_call):
    instructions, tools = first_call
    routes = (instructions + "\n" + tools["build_document"].description).splitlines()
    assert any(all(term in line for term in ("불복", "get_writing_guide", "doc_type", "서식 키", "세법 MCP"))
               for line in routes)
    expected = {path.stem for path in (ROOT / "korean_report_hwpx" / "rules_appeal").glob("*.json")}
    assert expected
    guide = server.get_writing_guide("auto")["guide"]
    assert expected <= set(re.findall(r"\b[a-z_]+\b", guide))
    for name in ("get_writing_guide", "build_document"):
        assert expected.isdisjoint(re.findall(r"\b[a-z_]+\b", tools[name].description))


@pytest.mark.parametrize("kind, fields", [
    ("report", ("structure.outline_numbering", "report_kind='internal'", "structure.approval", "drafter",
                "reviewers", "approver", "target_pages", "polish", "export_markdown", "logo_path")),
    ("press_release", ("placeholder_contact", "slogan_path", "logo_path", "polish", "export_markdown")),
    ("official", ("structure.outline_numbering", "logo_path", "export_markdown", "approval", "doc_no", "contact")),
])
def test_build_details_in_doc_type_guide(kind, fields):
    guide = server.get_writing_guide(kind)["guide"]
    for field in fields:
        assert field in guide, (kind, field)
