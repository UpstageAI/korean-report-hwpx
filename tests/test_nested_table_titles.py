from copy import deepcopy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine.report import _convert_table_titles
from korean_report_hwpx.server import build_document


@pytest.fixture
def report():
    return {
        "title": "사업 점검 보고",
        "date": "2026. 12. 4.",
        "outline_numbering": True,
        "body": [
            {"type": "caption", "text": "전체 현황"},
            {"type": "table", "rows": [["대상 사업"]]},
            {"type": "l1", "text": "사업 일정", "body": [
                {"type": "table", "title": "월별 일정",
                 "rows": [[{"text": "착수 시기", "merge": {"col": 2}}, ""], ["상반기", "하반기"]]},
            ]},
        ],
        "appendix": [{"title": "붙임 1", "heading": "점검 자료", "body": [
            {"type": "l1", "text": "점검 항목", "body": [
                {"type": "table", "caption": "점검 결과", "rows": [["검토 의견"]]},
            ]},
        ]}],
    }


def test_convert_table_titles_preserves_input(report):
    original = deepcopy(report)
    first = _convert_table_titles(report)
    assert report == original
    assert _convert_table_titles(report) == first
    assert report == original


def test_build_document_keeps_nested_table_titles_in_order(report, tmp_path):
    result = build_document(report, out_path=str(tmp_path / "report.hwpx"))
    with ZipFile(result["hwpx"]) as archive:
        section = ET.fromstring(archive.read("Contents/section0.xml"))

    expected = ["< 전체 현황 >", "대상 사업", "< 월별 일정 >", "착수 시기", "< 점검 결과 >", "검토 의견"]
    assert [node.text for node in section.iterfind(".//{*}t") if node.text in expected] == expected
    merged_cell = next(cell for cell in section.iterfind(".//{*}tc")
                       if cell.findtext(".//{*}t") == "착수 시기")
    assert merged_cell.find("{*}cellSpan").get("colSpan") == "2"
