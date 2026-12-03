import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

import pytest

from korean_report_hwpx.server import build_document, check_structure, get_writing_guide


def test_civil_reply_generation(tmp_path):
    fixture = Path(__file__).with_name("fixtures") / "civil_reply.json"
    manuscript = fixture.read_text(encoding="utf-8")
    checked = check_structure(manuscript)
    assert checked["ok"] and checked["doc_type"] == "civil_reply" and checked["warnings"] == []
    assert {"위치": "sender", "자리표시": "○○"} in checked["blanks"]
    assert {"위치": "approval.drafter.name", "자리표시": ""} in checked["blanks"]
    result = build_document(manuscript, "civil_reply", out_path=str(tmp_path), export_markdown=True)
    assert result["warnings"] == []
    assert result["blanks"] == checked["blanks"]
    assert Path(result["hwpx"]).name.startswith("○○구_민원 회신문_")
    with ZipFile(result["hwpx"]) as hwpx:
        assert hwpx.testzip() is None
        assert hwpx.infolist()[0].filename == "mimetype"
        assert hwpx.getinfo("mimetype").compress_type == ZIP_STORED
        assert hwpx.read("mimetype") == b"application/hwp+zip"
        for name in hwpx.namelist():
            if name.endswith((".xml", ".hpf")):
                ET.fromstring(hwpx.read(name))
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
        texts = [" ".join(t.itertext()) for t in section.findall(".//{*}t")]
        contents = "\n".join(texts)
        expected_in_order = [
            "○○구", "수신  민원 신청인", "(경유)  ○○동장", "제목  질의민원 처리기한 안내",
            "처리기한을 문의해 주셔서 감사합니다.", "1. 법령 해석을 요청하는",
            "2. 「민원 처리에 관한 법률 시행령」", "가. 법령 설명·해석 질의",
            "1) 14일 이내", "나. 제도·절차 질의", "1) 7일 이내",
            "붙임  질의민원 처리기간 안내 1부  끝.", "○○구청장",
            "기안자", "검토자", "결재권자",
            "시행  ○○과-○○ (2026. 12. 1.)", "담당 부서  ○○과", "담당자", "전화번호", "공개",
        ]
        cursor = 0
        for expected in expected_in_order:
            cursor = contents.index(expected, cursor) + len(expected)
        assert contents.count("끝.") == 1
    assert "처리기한을 문의해 주셔서 감사합니다." in Path(result["md"]).read_text(encoding="utf-8")


def test_civil_reply_warnings_and_inline_end(tmp_path):
    guide = get_writing_guide("civil_reply")
    assert "is_disposition" in guide["schema"]["civil_reply"]
    assert "180일" in guide["guide"]
    draft = {"is_disposition": True, "body": [{"type": "l1", "text": "금1,000원(금일천원)과 200원"}]}
    warnings = check_structure(draft, "civil_reply")["warnings"]
    for label in ("제목", "결론", "근거", "불복 고지", "끝 표시", "금액 한글 병기"):
        assert any(label in warning for warning in warnings), warnings

    draft["is_disposition"] = False
    draft["body"][-1]["text"] += "입니다. 끝."
    result = build_document(draft, "civil_reply", out_path=str(tmp_path))
    assert all("끝 표시" not in w and "불복 고지" not in w for w in result["warnings"])
    with ZipFile(result["hwpx"]) as hwpx:
        contents = hwpx.read("Preview/PrvText.txt").decode("utf-8")
    assert contents.count("끝.") == 1
    assert "200원입니다.  끝." in contents
    assert "수신" in contents and "(경유)" in contents


@pytest.mark.parametrize(("doc_no", "contact", "expected"), [
    ({}, {"address": "  ", "homepage": None}, ("시행", "접수", "우", "전화번호  팩스번호")),
    ({"issue": "민원-1", "receive_date": "2026-12-01"}, {"address": "중앙로 1", "disclosure": "공개"},
     ("시행  민원-1", "접수  (2026. 12. 1.)", "우  중앙로 1", "전화번호  팩스번호  /  공개")),
])
def test_civil_reply_footer_omits_empty_separators(tmp_path, doc_no, contact, expected):
    result = build_document({"title": "회신", "doc_no": doc_no, "contact": contact},
                            "civil_reply", out_path=str(tmp_path), export_markdown=True)
    with ZipFile(result["hwpx"]) as hwpx:
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
    hwpx_lines = [node.text for node in section.findall(".//{*}t")]
    md_lines = Path(result["md"]).read_text(encoding="utf-8").splitlines()
    for line in expected:
        assert line in hwpx_lines
        assert line in md_lines


def test_civil_reply_filename_sanitizes_org(tmp_path):
    result = build_document({"org": '○○구/민원:실?*', "title": "회신"}, "civil_reply",
                            out_path=str(tmp_path))
    path = Path(result["hwpx"])
    assert path.parent == tmp_path
    assert path.name == "○○구_민원_실__민원 회신문_회신.hwpx"
    with ZipFile(path) as hwpx:
        assert '○○구/민원:실?*' in hwpx.read("Preview/PrvText.txt").decode("utf-8")


def test_markdown_footer_order_matches_hwpx(tmp_path):
    # CodeSolar #22: 마크다운 결문 줄 순서가 HWPX(시행 → 주소 → 담당 → 연락처)와 같아야 한다
    contact = {"address": "중앙로 1", "dept": "민원과", "name": "홍길동", "phone": "02-1", "disclosure": "공개"}
    result = build_document({"title": "회신", "doc_no": {"issue": "민원-1"}, "contact": contact},
                            "civil_reply", out_path=str(tmp_path), export_markdown=True)
    with ZipFile(result["hwpx"]) as hwpx:
        section = ET.fromstring(hwpx.read("Contents/section0.xml"))
    hwpx_lines = [node.text for node in section.findall(".//{*}t") if node.text]
    md_lines = Path(result["md"]).read_text(encoding="utf-8").splitlines()
    keys = ("시행  민원-1", "우  중앙로 1", "담당 부서  민원과  담당자  홍길동", "전화번호 02-1")

    def order(lines):
        return [next(i for i, line in enumerate(lines) if line.startswith(k)) for k in keys]

    assert order(hwpx_lines) == sorted(order(hwpx_lines))
    assert order(md_lines) == sorted(order(md_lines))
