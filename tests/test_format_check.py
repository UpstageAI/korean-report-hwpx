import asyncio
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.format_check import HP, _text
from sample_official import SAMPLE_OFFICIAL
from sample_report import SAMPLE_REPORT


@pytest.fixture
def generated(tmp_path):
    reply = (Path(__file__).with_name("fixtures") / "civil_reply.json").read_text(encoding="utf-8")
    return {
        kind: Path(server.build_document(data, kind, out_path=str(tmp_path / f"{kind}.hwpx"))["hwpx"])
        for kind, data in (("official", SAMPLE_OFFICIAL), ("civil_reply", reply), ("report", SAMPLE_REPORT))
    }


def test_generated_formats(generated):
    for kind, path in generated.items():
        result = server.check_official_format(str(path))
        rows = result["규칙별 결과"]
        assert [row["번호"] for row in rows] == list(range(1, 10))
        expected = ["맞음"] + ["잴 수 없음"] * 8
        if kind != "report":
            expected[6] = "맞음"
            assert rows[6]["잰 값"]["사이 빈 문단"] == 0
            assert rows[6]["잰 값"]["사이 빈 줄"] == 0
            assert rows[7]["잰 값"] == {"말미 끝 표시": True}
        assert [row["판정"] for row in rows] == expected
        assert result["틀린 규칙 수"] == expected.count("틀림")


def _rewrite_section(source, destination, change):
    section = "Contents/section0.xml"
    with ZipFile(source) as original, ZipFile(destination, "w") as modified:
        for info in original.infolist():
            data = original.read(info)
            if info.filename == section:
                root = ET.fromstring(data)
                change(root)
                data = ET.tostring(root)
            modified.writestr(info, data)


def test_non_a4_paper_fails(generated, tmp_path):
    wrong = tmp_path / "wrong-paper.hwpx"
    _rewrite_section(generated["report"], wrong,
                     lambda root: root.find(f".//{HP}pagePr").set("width", "50000"))
    result = server.check_official_format(str(wrong))
    assert result["규칙별 결과"][0]["판정"] == "틀림"
    assert result["틀린 규칙 수"] == 1


def test_blank_paragraph_before_attachment_fails(generated, tmp_path):
    def insert_blank(root):
        children = list(root)
        index = next(i for i, p in enumerate(children) if p.tag == HP + "p" and _text(p).startswith("붙임"))
        root.insert(index, ET.Element(HP + "p"))

    wrong = tmp_path / "blank-before-attachment.hwpx"
    _rewrite_section(generated["official"], wrong, insert_blank)
    result = server.check_official_format(str(wrong))
    assert result["규칙별 결과"][6]["판정"] == "틀림"
    assert result["규칙별 결과"][6]["잰 값"]["사이 빈 문단"] == 1
    assert result["틀린 규칙 수"] == 1


def test_attachment_number_fails_even_without_blank_paragraph(generated, tmp_path):
    def wrong_number(root):
        paragraphs = root.findall(HP + "p")
        index = next(i for i, p in enumerate(paragraphs) if _text(p).startswith("붙임"))
        marker = next(t for t in paragraphs[index + 1].iter(HP + "t") if t.text == "2.")
        marker.text = "3."

    wrong = tmp_path / "wrong-attachment.hwpx"
    _rewrite_section(generated["official"], wrong, wrong_number)
    result = server.check_official_format(str(wrong))
    assert result["규칙별 결과"][6]["판정"] == "틀림"
    assert result["규칙별 결과"][6]["잰 값"]["사이 빈 문단"] == 0
    assert result["틀린 규칙 수"] == 1


def test_readme_tool_tables_match_registered_tools():
    expected = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    root = Path(__file__).resolve().parents[1]
    for filename in ("README.md", "README-EN.md"):
        lines = (root / filename).read_text(encoding="utf-8").splitlines()
        documented = {line.split("`")[1] for line in lines if line.startswith("| `") and line.split("`")[1] in expected}
        assert documented == expected
