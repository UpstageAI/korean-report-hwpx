"""배포 설명의 도구 수와 MCP가 제공하는 목록을 비교한다."""
import asyncio
import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

from korean_report_hwpx.server import mcp


def test_description_matches_registered_tools():
    with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as project:
        description = tomllib.load(project)["project"]["description"]
    counts = re.findall(r"\b(\d+) tools\b", description)
    assert counts == [str(len(asyncio.run(mcp.list_tools())))]
