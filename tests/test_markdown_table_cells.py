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

@pytest.mark.parametrize("style", ["standard", "simplified"])
def test_official_markdown_preserves_zero_values(tmp_path, style):
    doc = {
        "title": "합성 수량 점검",
        "org": "검증 기관",
        "to": "내부결재",
        "sender": "검증 기관",
        "approval": {
            "drafter": {"title": "담당"},
            "approver": {"title": "검토"},
        },
        "body": [{
            "type": "table",
            "rows": [
                ["항목", "수량"],
                ["접수", 0],
                ["평균", 0.0],
                ["완료", 2],
                ["대기", ""],
                ["보류"],
            ],
        }],
    }
    result = build_document(
        doc, doc_type="official", style=style, export_markdown=True,
        out_path=str(tmp_path / "official.hwpx"),
    )
    markdown = Path(result["md"]).read_text(encoding="utf-8")
    table = [line for line in markdown.splitlines() if line.startswith("|")]
    assert table == [
        "| 항목 | 수량 |",
        "|---|---|",
        "| 접수 | 0 |",
        "| 평균 | 0.0 |",
        "| 완료 | 2 |",
        "| 대기 |  |",
        "| 보류 |  |",
    ]
