from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document
from test_report_table_merges import cells_by_address, cell_span


def citation_report(line_ending):
    rows = [["조문", "근거 인용", "출처"]]
    for number in range(1, 13):
        article = f"제{number}조제1항"
        quote = (
            f"「자료 대조 지침(가상)」 {article} “담당자는 기록에 적힌 자료 이름과 인용 범위를 함께 확인한다. "
            "여러 자료에서 같은 문구를 사용한 경우에는 어느 자료의 어느 부분을 옮겼는지 구분할 수 있도록 "
            "인용한 문장의 시작부터 마지막 어절까지 대조표에 기록한다.”"
        )
        source = f"출처  합성 자료집 <대조 기록> {number}쪽, 원문 & 부록"
        rows.extend([
            [{"text": article, "merge": {"row": 2}},
             {"text": quote + line_ending + source, "merge": {"col": 2}}, ""],
            ["", "대조 대상", f"합성 자료 {number}"],
        ])
    return {"title": "회신 근거 대조표", "date": "2026. 12. 4.",
            "body": [{"type": "table", "title": "조문별 인용과 출처", "rows": rows}]}


@pytest.mark.parametrize("line_ending", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"])
def test_merged_citations_across_pages(tmp_path, line_ending):
    report = citation_report(line_ending)
    rows = report["body"][0]["rows"]
    result = build_document(report, doc_type="report", out_path=str(tmp_path / "citations.hwpx"))
    with ZipFile(result["hwpx"]) as hwpx:
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
        header = ET.fromstring(hwpx.read("Contents/header.xml"))

    [table] = section.findall(f".//{{*}}tbl[@rowCnt='{len(rows)}']")
    assert result["분량"]["본문_쪽수"] > 1
    assert table.get("pageBreak") == "TABLE"
    assert table.find("{*}pos").get("treatAsChar") == "0"
    assert table.get("repeatHeader") == "1"

    cells = cells_by_address(table)
    for row in range(1, len(rows), 2):
        article, citation, _ = rows[row]
        label = cells[row, 0]
        assert cell_span(label) == (1, 2)
        assert "".join(label.itertext()) == article["text"]

        merged = cells[row, 1]
        assert cell_span(merged) == (2, 1)
        paragraphs = merged.findall("{*}subList/{*}p")
        assert ["".join(p.itertext()) for p in paragraphs] == citation["text"].split(line_ending)
        for p in paragraphs:
            style_id = p.attrib["paraPrIDRef"]
            style = header.find(f".//{{*}}paraPr[@id='{style_id}']")
            assert style.find("{*}breakSetting").get("breakNonLatinWord") == "BREAK_WORD"
