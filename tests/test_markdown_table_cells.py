from pathlib import Path

import pytest

from korean_report_hwpx.server import build_document


@pytest.mark.parametrize(("rows", "expected_lines"), [
    pytest.param(
        [[r"분류|항목\|코드", "상태\r\n상세"],
         [r"가\\|나|다", "착수\r검토\n\n완료\n"]],
        [r"| 분류\|항목\\\|코드 | 상태<br>상세 |", "|---|---|",
         r"| 가\\\\\|나\|다 | 착수<br>검토<br><br>완료<br> |"],
        id="pipes-backslashes-line-breaks",
    ),
    pytest.param(
        [["항목", "수량"], ["접수", 0], ["보류"]],
        ["| 항목 | 수량 |", "|---|---|", "| 접수 | 0 |", "| 보류 |  |"],
        id="plain-and-short-rows",
    ),
    pytest.param(
        [[{"text": "계획|실적\n현황", "merge": {"col": 2}}, ""], ["접수", "완료"]],
        [r"| 계획\|실적<br>현황 | 계획\|실적<br>현황 |", "|---|---|", "| 접수 | 완료 |"],
        id="merged-header",
    ),
])
def test_markdown_table_preserves_cells(tmp_path, rows, expected_lines):
    doc = {"title": "업무 현황", "body": [{"type": "table", "rows": rows}]}
    result = build_document(doc, doc_type="report", export_markdown=True,
                            out_path=str(tmp_path / "table.hwpx"))
    markdown = Path(result["md"]).read_text(encoding="utf-8")
    table = markdown.split("\n\n", 2)[-1]
    assert table.splitlines() == expected_lines
