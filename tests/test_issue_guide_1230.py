"""'범위 밖' 오류에만 이슈 쓰는 곳을 고정 글로 알리고, 만든 문서에는 넣지 않는다."""
import asyncio
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from mcp import Client
from mcp.types import TextContent

from korean_report_hwpx import server
from korean_report_hwpx.errors import ClassifiedValueError
from sample_release import SAMPLE
from sample_report import SAMPLE_REPORT

ISSUE_URL = "https://github.com/UpstageAI/korean-report-hwpx/issues/new/choose"
# 제품 상수를 가져오지 않고 글자를 따로 적어, 상수가 바뀌어도 잡는다.
GUIDE = (
    "이 도구가 지원하지 않는 경우입니다. 필요한 기능이면 여기에 알려 주세요: "
    f"{ISSUE_URL} (개인정보·API 키는 넣지 마세요)"
    f" / Not supported by this tool. If you need it, tell us here: {ISSUE_URL} (do not include personal data or API keys)"
)
FAKE = "가짜기관XYZZY https://leak.example.invalid/?key=SECRET-1230"
COMMON_ERROR = f"지원하지 않는 기관: {FAKE} (list_ministries 참고, 비우면 공통 서식)"
PRESS_ERROR = f"지원하지 않는 기관: {FAKE} (list_ministries에서 기관을 하나 골라 주세요)"
FACTS = {"headline": "○○ 서비스 시범 운영", "release": "2026. 11. 3.(화) 조간", "who": "행정안전부(장관 ○○○)",
         "when": "11월 3일(화)", "what": "○○ 서비스를 시범 운영한다", "points": ["대상은 ○○ 20종이다."]}


def call(name, arguments):
    async def run():
        async with Client(server.mcp) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def assert_guided(result, name, detail):
    text = f"Error executing tool {name}: {detail}"
    assert result.is_error
    assert result.structured_content == {"error": text, "오류 종류": "범위 밖", "알릴 곳": GUIDE}
    assert result.content == [TextContent(type="text", text=text), TextContent(type="text", text=GUIDE)]


def assert_not_guided(result, kind):
    assert result.is_error
    [content] = result.content
    assert result.structured_content == {"error": content.text, "오류 종류": kind}
    assert ISSUE_URL not in content.text


@pytest.mark.parametrize("name, arguments, detail", [
    ("build_document", {"structure": SAMPLE_REPORT, "doc_type": "report", "ministry": FAKE}, COMMON_ERROR),
    ("get_rules", {"ministry": FAKE}, COMMON_ERROR),
    ("build_document", {"structure": SAMPLE, "doc_type": "press_release", "ministry": FAKE}, PRESS_ERROR),
    ("build_from_structure", {"structure": SAMPLE, "doc_type": "press_release", "ministry": FAKE}, PRESS_ERROR),
    ("draft_press_structure", {"facts": {**FACTS, "ministry": FAKE}}, PRESS_ERROR),
])
def test_unsupported_ministry_gets_the_fixed_guide(name, arguments, detail):
    assert_guided(call(name, arguments), name, detail)


def test_unsupported_file_gets_the_fixed_guide(tmp_path):
    path = tmp_path / "가짜XYZZY.hwp"
    path.write_bytes(b"HWP Document File V3.00")
    assert_guided(call("read_form", {"file": str(path)}), "read_form",
                  "HWP 3.x 이하 문서는 지원하지 않습니다. HWP 5.x 문서를 지정하세요.")


@pytest.mark.parametrize("name", ["translate_hwpx", FAKE])
def test_unknown_tool_gets_the_fixed_guide(name):
    result = call(name, {"file": FAKE})
    text = f"Unknown tool: {name}"
    assert result.is_error
    assert result.content == [TextContent(type="text", text=text), TextContent(type="text", text=GUIDE)]
    assert result.structured_content == {"error": text, "오류 종류": "범위 밖", "알릴 곳": GUIDE}
    for guide in (result.content[1].text, result.structured_content["알릴 곳"]):
        assert ISSUE_URL in guide
        assert "개인정보·API 키는 넣지 마세요" in guide and "do not include personal data or API keys" in guide
        assert name not in guide


@pytest.mark.parametrize("name, arguments", [
    ("build_document", {"structure": SAMPLE, "doc_type": "press_release"}),   # 기관을 비운 보도자료
    ("draft_press_structure", {"facts": FACTS}),
    ("get_writing_guide", {"doc_type": f"범위 밖 {FAKE}"}),
    ("read_hwpx", {"file": f"/{FAKE}.hwpx"}),
    ("read_hwpx", {}),
])
def test_input_errors_have_no_guide(name, arguments):
    assert_not_guided(call(name, arguments), "입력")


@pytest.mark.parametrize("kind", ["입력", "조회 실패", "시간 초과", "범위 밖", "조회 상한"])
def test_only_out_of_scope_kind_has_the_guide(kind, monkeypatch):
    def fail(*args, **kwargs):
        raise ClassifiedValueError(FAKE, kind=kind)

    monkeypatch.setattr(server.E, "read", fail)
    result = call("read_hwpx", {"file": "문서.hwpx"})
    if kind == "범위 밖":
        assert_guided(result, "read_hwpx", FAKE)
    else:
        assert_not_guided(result, kind)


def test_press_check_warning_text_is_unchanged():
    checked = server.check_structure(SAMPLE, "press_release", ministry=FAKE)
    assert PRESS_ERROR in checked["warnings"]
    assert ISSUE_URL not in json.dumps(checked, ensure_ascii=False)


@pytest.mark.parametrize("structure, doc_type, ministry", [
    (SAMPLE_REPORT, "report", ""),
    (SAMPLE, "press_release", "행정안전부"),
])
def test_guide_never_enters_built_files(structure, doc_type, ministry, tmp_path):
    arguments = {"structure": structure, "doc_type": doc_type, "export_markdown": True, "out_path": str(tmp_path / "문서.hwpx")}
    # 같은 서버에서 안내가 한 번 나간 뒤에 만든 문서를 본다.
    rejected = call("build_document", {**arguments, "ministry": FAKE})
    assert rejected.structured_content.get("알릴 곳") == GUIDE
    assert not any(tmp_path.iterdir())

    built = server.build_document(**arguments, ministry=ministry)
    assert ISSUE_URL not in json.dumps(built, ensure_ascii=False)
    for path in (Path(built["md"]), Path(built["hwpx"]).with_suffix(".json")):
        assert ISSUE_URL not in path.read_text("utf-8")
    with ZipFile(built["hwpx"]) as archive:
        for part in archive.namelist():
            data = archive.read(part)
            assert ISSUE_URL.encode() not in data and ISSUE_URL.encode("utf-16-le") not in data, part


def test_guide_never_enters_press_draft():
    rejected = call("draft_press_structure", {"facts": FACTS, "ministry": FAKE})
    assert rejected.structured_content.get("알릴 곳") == GUIDE
    drafted = server.draft_press_structure(FACTS, "행정안전부")
    assert ISSUE_URL not in json.dumps(drafted, ensure_ascii=False)


def test_instructions_tell_the_model_to_pass_the_guide_on():
    [line] = [line for line in server.mcp.instructions.splitlines() if "범위 밖" in line]
    after = line.partition("'범위 밖'")[2]
    assert "알릴 곳" in after and "사용자에게" in after


@pytest.mark.parametrize("filename, heading", [("README.md", "## 설치"), ("README-EN.md", "## Install")])
def test_readme_links_to_issues_before_install(filename, heading):
    text = (Path(__file__).resolve().parents[1] / filename).read_text("utf-8")
    before, found, _ = text.partition(f"\n{heading}\n")
    assert found
    assert f"]({ISSUE_URL})" in before
