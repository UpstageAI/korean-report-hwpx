"""Check tracked public Markdown for local paths and internal work IDs."""

import os
import re
import subprocess
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_PATH = re.compile(r"/(?:Users|home)/|~/work\b|/(?:private/tmp)\b|file:/{3}")
WORK_ID = re.compile(r"[가-힣]+-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]+")


@pytest.fixture(scope="module")
def tracked_paths():
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT)
    return [PurePosixPath(os.fsdecode(path)) for path in output.split(b"\0") if path]


@pytest.mark.parametrize("pattern", [LOCAL_PATH, WORK_ID], ids=["local-path", "work-id"])
def test_public_markdown_content(tracked_paths, pattern):
    unexpected = []
    for path in tracked_paths:
        if path.suffix.lower() != ".md":
            continue
        if len(path.parts) > 1 and path.parts[0] != "docs":
            continue
        lines = (REPO_ROOT / path).read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            if pattern.search(line):
                unexpected.append(f"{path}:{number}")
    assert not unexpected, "Public Markdown contains internal references:\n" + "\n".join(unexpected)


def test_no_tracked_pytest_output(tracked_paths):
    assert not [
        path for path in tracked_paths if any(part.startswith(".pytest-") for part in path.parts)
    ]
