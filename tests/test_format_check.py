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
        index = next(i for i, p in enumerate(root) if p.tag == HP + "p" and _text(p).startswith("붙임"))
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


# ── 5번(중요 문서 쪽번호)·9번(관인생략·서명생략 표시): 생성기가 넣은 표시를 읽어 판정 ──

def _rule(path, number):
    return server.check_official_format(str(path))["규칙별 결과"][number - 1]


def _official(tmp_path, name="doc.hwpx", **extra):
    return Path(server.build_document({**SAMPLE_OFFICIAL, **extra}, "official", out_path=str(tmp_path / name))["hwpx"])


def test_total_page_number_form_is_read(tmp_path):
    row = _rule(_official(tmp_path, page_number_format="total"), 5)
    assert row["판정"] == "맞음"
    assert row["잰 값"] == {"꼴": "전체 쪽수-일련번호", "구분 글자": ["-"], "자동 번호": True}


def test_serial_page_number_stays_unmeasured_but_reports_form(tmp_path):
    row = _rule(_official(tmp_path), 5)
    assert row["판정"] == "잴 수 없음" and row["잰 값"] == {"꼴": "일련번호"}
    assert "중요 문서" in row["비고"]


def test_total_page_number_with_wrong_separator_fails(tmp_path):
    source = _official(tmp_path, page_number_format="total")
    wrong = tmp_path / "wrong-separator.hwpx"

    def change(root):
        footer = root.find(f".//{HP}footer")
        footer.find(f".//{HP}t").text = "/"

    _rewrite_section(source, wrong, change)
    row = _rule(wrong, 5)
    assert row["판정"] == "틀림" and row["잰 값"]["구분 글자"] == ["/"]


def test_typed_page_number_cannot_be_measured(tmp_path):
    source = _official(tmp_path, page_number_format="total")
    typed = tmp_path / "typed.hwpx"

    def change(root):
        run = root.find(f".//{HP}footer//{HP}run")
        for ctrl in run.findall(f"{HP}ctrl"):
            run.remove(ctrl)
        run.find(f"{HP}t").text = "4-1"

    _rewrite_section(source, typed, change)
    row = _rule(typed, 5)
    assert row["판정"] == "잴 수 없음" and row["잰 값"] == {"꼴": "글자로 적은 번호", "적힌 값": ["4-1"]}


@pytest.mark.parametrize("extra", [
    {"seal_omission": "관인생략"},
    {"seal_omission": "서명생략"},
    {"seal_omission": "관인생략", "sender_acting": {"type": "직무대리", "title": "차관", "name": "김가상"}},
])
def test_seal_omission_mark_is_measured(tmp_path, extra):
    row = _rule(_official(tmp_path, **extra), 9)
    assert row["판정"] == "맞음", row
    (reading,) = row["잰 값"]
    assert reading["표시"] == extra["seal_omission"] and reading["발신 명의 오른쪽"] is True
    assert abs(reading["가로㎜"] - 30) <= 0.5 and abs(reading["세로㎜"] - 10) <= 0.5


def test_seal_omission_mark_with_wrong_size_fails(tmp_path):
    source = _official(tmp_path, seal_omission="관인생략")
    wrong = tmp_path / "wrong-box.hwpx"

    def change(root):
        for cell in root.iter(f"{HP}tc"):
            if "".join(_text(p) for p in cell.iter(f"{HP}p")).strip() == "관인생략":
                cell.find(f"{HP}cellSz").set("height", "5000")

    _rewrite_section(source, wrong, change)
    row = _rule(wrong, 9)
    assert row["판정"] == "틀림" and row["잰 값"][0]["세로㎜"] > 10.5


def test_seal_rule_unchanged_without_mark(tmp_path):
    row = _rule(_official(tmp_path), 9)
    assert row["판정"] == "잴 수 없음" and row["잰 값"] is None
    assert row["기준값"].startswith("발신명의 마지막 글자와 인영 중심")


def test_total_page_number_without_separator_fails(tmp_path):
    source = _official(tmp_path, page_number_format="total")
    wrong = tmp_path / "no-separator.hwpx"
    _rewrite_section(source, wrong, lambda root: setattr(root.find(f".//{HP}footer//{HP}t"), "text", ""))
    row = _rule(wrong, 5)
    assert row["판정"] == "틀림" and row["잰 값"]["구분 글자"] == [""]


def test_total_page_number_mixed_with_serial_is_not_judged_correct(tmp_path):
    source = _official(tmp_path, page_number_format="total")
    mixed = tmp_path / "mixed.hwpx"

    def change(root):
        run = root.find(f".//{HP}run")
        ctrl = ET.SubElement(run, f"{HP}ctrl")
        ET.SubElement(ctrl, f"{HP}pageNum", {"pos": "BOTTOM_CENTER", "formatType": "DIGIT", "sideChar": ""})

    _rewrite_section(source, mixed, change)
    assert _rule(mixed, 5)["판정"] == "잴 수 없음"


def test_hidden_page_number_is_not_reported_as_serial(tmp_path):
    source = _official(tmp_path)
    hidden = tmp_path / "hidden.hwpx"

    def change(root):
        for control in root.iter(f"{HP}pageNum"):
            control.set("pos", "NONE")

    _rewrite_section(source, hidden, change)
    row = _rule(hidden, 5)
    assert row["판정"] == "잴 수 없음" and row["잰 값"] is None


def test_seal_words_inside_body_table_are_ignored(tmp_path):
    body = [*SAMPLE_OFFICIAL["body"][:-1],
            {"type": "table", "rows": [["구분", "표시"], ["단순 업무연락", "관인생략"]]}]
    plain = _rule(_official(tmp_path, "plain.hwpx", body=body), 9)
    assert plain["판정"] == "잴 수 없음" and plain["잰 값"] is None
    marked = _rule(_official(tmp_path, "marked.hwpx", body=body, seal_omission="관인생략"), 9)
    assert marked["판정"] == "맞음" and len(marked["잰 값"]) == 1


def test_odd_only_total_footer_is_not_judged_correct(tmp_path):
    source = _official(tmp_path, page_number_format="total")
    odd = tmp_path / "odd.hwpx"
    _rewrite_section(source, odd, lambda root: root.find(f".//{HP}footer").set("applyPageType", "ODD"))
    assert _rule(odd, 5)["판정"] == "잴 수 없음"


def test_seal_mark_below_text_is_not_right_of_sender(tmp_path):
    """다른 줄의 왼쪽 칸에만 글이 있으면(세로로 합쳐지지 않았으면) 발신 명의 오른쪽이 아니다."""
    source = _official(tmp_path, seal_omission="관인생략")
    moved = tmp_path / "moved.hwpx"

    def change(root):
        for table in root.iter(f"{HP}tbl"):
            for row in table.findall(f"{HP}tr"):
                cells = row.findall(f"{HP}tc")
                texts = ["".join(_text(p) for p in c.iter(f"{HP}p")).strip() for c in cells]
                if "관인생략" in texts and any(t and t != "관인생략" for t in texts):
                    extra = ET.SubElement(table, f"{HP}tr")
                    for cell in cells:
                        if "".join(_text(p) for p in cell.iter(f"{HP}p")).strip() == "관인생략":
                            row.remove(cell)
                            cell.find(f"{HP}cellAddr").set("rowAddr", "1")
                            extra.append(cell)
                    return

    _rewrite_section(source, moved, change)
    row = _rule(moved, 9)
    assert row["판정"] == "틀림" and row["잰 값"][0]["발신 명의 오른쪽"] is False
