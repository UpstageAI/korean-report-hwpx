import json
from pathlib import Path

from korean_report_hwpx.engine.hwpx_doc import Hwpx
from korean_report_hwpx.server import build_document, fill_form, read_form


def test_annex_text_roundtrip(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "annex_text_roundtrip.json"
    case = json.loads(fixture.read_text(encoding="utf-8"))
    template = build_document(
        case["structure"], doc_type="annex4", out_path=str(tmp_path / "annex.hwpx")
    )
    destination = tmp_path / "filled.hwpx"
    filled = fill_form(template["hwpx"], case["values"], out_path=str(destination))
    assert filled["path"] == str(destination)

    fields = read_form(str(destination))["fields"]
    assert [(field["name"], field["value"]) for field in fields] == [
        ("추가 의견", ""),
        ("점검 결과", "접수 & 확인"),
    ]

    document = Hwpx(destination)
    assert [document.text(para, tables=True) for _, _, para in document.paragraphs()] == [
        "합성 점검 별지",
        "추가 의견점검 결과접수 & 확인",
    ]
