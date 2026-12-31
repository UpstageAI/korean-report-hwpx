import asyncio
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from mcp import Client, ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from korean_report_hwpx import doctypes, http_security, letter_forms, server
from test_issue_guide_1230 import GUIDE


def take_guide_off(result, kind):
    """'범위 밖' 답 끝에 더해진 이슈 안내를 고정 글자와 대조하고 떼어, 나머지가 안내를 넣기 전 답과 똑같은지 보게 한다."""
    if kind != "범위 밖":
        return result  # 안내가 잘못 붙으면 부른 쪽의 완전 일치 대조에서 걸린다
    *content, guide = result.content
    structured = dict(result.structured_content)
    assert guide == TextContent(type="text", text=GUIDE)
    assert structured.pop("알릴 곳") == GUIDE
    return result.model_copy(update={"content": content, "structured_content": structured})


def test_stdio_error_results(tmp_path, monkeypatch):
    monkeypatch.delenv(letter_forms.LETTERS_DIR_ENV, raising=False)
    choices = "·".join(repr(key) for key in (*doctypes.BUILTINS, *letter_forms.current()))
    old_hwp = tmp_path / "문서.hwp"
    old_hwp.write_bytes(b"HWP Document File V3.00")
    cases = [
        ("get_writing_guide", {"doc_type": "없는종류"}, "입력", f"doc_type은 {choices} 중 하나: 없는종류"),
        ("read_hwpx", {"file": str(tmp_path / "없음.hwpx")}, "입력", "읽을 수 있는 일반 .hwpx 파일을 지정해야 함"),
        ("edit_hwpx", {"file": str(old_hwp), "edits": []}, "범위 밖",
         "이 HWP 파일은 읽기만 됩니다. 고치거나 채우려면 한글에서 HWPX로 저장한 뒤 edit_hwpx·fill_form을 쓰세요."),
        ("read_form", {"file": str(old_hwp)}, "범위 밖", "HWP 3.x 이하 문서는 지원하지 않습니다. HWP 5.x 문서를 지정하세요."),
    ]

    async def check():
        # 인자 검사 글에는 설치된 pydantic 판의 도움말 주소가 들어간다.
        with pytest.raises(ToolError) as validation:
            await MCPServer.call_tool(server.mcp, "read_hwpx", {})
        detail = str(validation.value.__cause__)
        assert detail.startswith("1 validation error for read_hwpxArguments\n")
        cases.append(("read_hwpx", {}, "입력", detail))
        params = StdioServerParameters(command=sys.executable, args=["-m", "korean_report_hwpx.server"],
                                       cwd=Path(__file__).resolve().parents[1])
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            await client.initialize()
            for name, arguments, kind, detail in cases:
                expected = f"Error executing tool {name}: {detail}"
                result = await client.call_tool(name, arguments)
                result = take_guide_off(result, kind)
                assert result.is_error
                assert result.content == [TextContent(type="text", text=expected)]
                assert result.structured_content == {"error": expected, "오류 종류": kind}

    asyncio.run(check())


async def call_in_process(name, arguments):
    async with Client(server.mcp) as client:
        return await client.call_tool(name, arguments)


def test_same_archive_error_text_has_different_causes(tmp_path, monkeypatch):
    path = tmp_path / "서식.hwpx"
    with ZipFile(path, "w"):
        pass
    arguments = {"file": str(path)}
    missing_entry = asyncio.run(call_in_process("read_form", arguments))

    def unsupported_compression(*args):
        raise NotImplementedError

    monkeypatch.setattr(ZipFile, "read", unsupported_compression)
    unsupported = asyncio.run(call_in_process("read_form", arguments))
    text = "Error executing tool read_form: HWPX 파일 또는 본문 XML을 읽을 수 없음"
    for result, kind in [(missing_entry, "입력"), (unsupported, "범위 밖")]:
        result = take_guide_off(result, kind)
        assert result.is_error
        assert result.content == [TextContent(type="text", text=text)]
        assert result.structured_content == {"error": text, "오류 종류": kind}


def test_http_polish_alias_preserves_direct_exception():
    message = "HTTP 모드에서는 polish를 사용할 수 없음"
    token = http_security.current_http.set(object())
    try:
        with pytest.raises(ValueError) as direct:
            server.build_from_structure({}, polish=True)
        assert str(direct.value) == message
        assert isinstance(direct.value, ToolError)
        arguments = {"structure": {}, "polish": True}
        with pytest.raises(ToolError) as sdk_error:
            asyncio.run(server.mcp.call_tool("build_from_structure", arguments, Context(mcp_server=server.mcp)))
        result = asyncio.run(call_in_process("build_from_structure", arguments))
    finally:
        http_security.current_http.reset(token)
    text = f"Error executing tool build_from_structure: {message}"
    assert str(sdk_error.value) == text
    result = take_guide_off(result, "범위 밖")
    assert result.structured_content == {"error": text, "오류 종류": "범위 밖"}


def test_unexpected_exception_stays_with_sdk(monkeypatch):
    def crash(*args, **kwargs):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(server.E, "read", crash)
    result = asyncio.run(call_in_process("read_hwpx", {"file": "문서.hwpx"}))
    assert result.is_error
    assert result.content == [TextContent(type="text", text="Error executing tool read_hwpx")]
    assert result.structured_content is None
