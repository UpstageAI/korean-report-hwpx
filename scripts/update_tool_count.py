"""개발용, 패키지에 들어가지 않음. 등록 도구 수로 pyproject.toml의 설명을 갱신한다."""
import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from korean_report_hwpx.server import mcp  # noqa: E402


def main():
    file = ROOT / "pyproject.toml"
    count = len(asyncio.run(mcp.list_tools()))
    source = file.read_text(encoding="utf-8")
    updated, matches = re.subn(r'(?m)^(description = "[^"\n]*?)\b\d+ tools\b', rf'\g<1>{count} tools', source)
    if matches != 1:
        raise ValueError("pyproject.toml 설명에서 도구 수를 찾을 수 없습니다.")
    if updated != source:
        file.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    main()
