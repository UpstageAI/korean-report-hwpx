"""지시-2026-12-02-095. HWPX에서 렌더러가 사용하는 문단·글자·표 속성을 검증한다."""
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx.server import build_document


def build(tmp_path, kind="civil_reply", **changes):
    doc = {
        "org": "서울특별시 서초구", "to": "민원 신청인 귀하", "sender": "서초구청장",
        "title": "민원 회신", "end_mark": "끝.",
        "body": [
            {"type": "l1", "text": "지원 예산은 기관당 금5,000,000원(금오백만원) 한도입니다.", "role": "conclusion"},
            {"type": "l1", "text": "검토 근거를 안내합니다.", "role": "basis"},
            {"type": "l2", "text": "관계 서류의 열람"},
            {"type": "l3", "text": "관계 서류는 재건축사업과에서 열람하실 수 있습니다."},
            {"type": "l2", "text": "권리구제 안내"},
            {"type": "l3", "text": "온라인으로 신청하실 수 있습니다."},
            {"type": "p", "text": "귀하께서 국민신문고를 통해 제출한 신청입니다."},
        ],
        "approval": {
            "drafter": {"title": "주무관", "name": "김민원"},
            "reviewers": [{"title": "디지털정부국장", "name": "이검토", "opinion": True}],
            "approver": {"title": "차관", "name": "박결재"},
        },
        "doc_no": {"issue": "교통행정과-5821", "issue_date": "2026-12-02"},
        "contact": {"zip": "04000", "phone": "02-000-0000", "fax": "02-000-0001"},
        **changes,
    }
    return parsed_build(tmp_path, doc, kind)


def parsed_build(tmp_path, doc, kind, **kw):
    result = build_document(doc, kind, out_path=str(tmp_path / "재현.hwpx"), **kw)
    with ZipFile(result["hwpx"]) as z:
        header = ET.fromstring(z.read("Contents/header.xml"))
        section = ET.fromstring(z.read("Contents/section0.xml"))
    return result, header, section


def paragraph(section, snippet):
    return next(p for p in section.findall("./{*}p") if snippet in "".join(p.itertext()))


def para_style(header, paragraph):
    return header.find(f'.//{{*}}paraPr[@id="{paragraph.get("paraPrIDRef")}"]')


@pytest.mark.parametrize("kind", ["official", "civil_reply"])
def test_justify_whole_words(tmp_path, kind):
    # A8 번호 항목, A9 번호 없는 문단. 렌더러가 줄을 배치하기 전의 원본 속성을 검사한다.
    _, header, section = build(tmp_path, kind)
    for sample in ("한도입니다.", "국민신문고를 통해", "재건축사업과에서"):
        style = para_style(header, paragraph(section, sample))
        assert style.find("{*}align").get("horizontal") == "JUSTIFY"
        assert style.find("{*}breakSetting").get("breakNonLatinWord") == "BREAK_WORD"


def test_numbered_heading_kept_with_body_and_same_level_alignment(tmp_path):
    # A10·A11·A15 번호 뒤 탭과 같은 계층의 왼쪽 여백, 제목의 keepWithNext.
    _, header, section = build(tmp_path)
    heading = paragraph(section, "관계 서류의 열람")
    next_heading = paragraph(section, "권리구제 안내")
    first = para_style(header, heading)
    second = para_style(header, next_heading)
    assert first.find(".//{*}left").attrib == second.find(".//{*}left").attrib
    assert first.find("{*}breakSetting").get("keepWithNext") == "1"
    assert heading.find(".//{*}tab") is not None
    assert paragraph(section, "재건축사업과에서").find(".//{*}tab") is not None
    assert para_style(header, paragraph(section, "재건축사업과에서")).find("{*}breakSetting").get("keepWithNext") == "0"


def test_closing_table_and_sender_kept_together(tmp_path):
    # A3 결문. 본문 수신자 참조가 있을 때 결문 수신자 줄도 함께 이동한다.
    _, header, section = build(tmp_path, to="수신자 참조", recipients=["감사과"])
    footer = section.findall(".//{*}tbl")[-1]
    first_cell = footer.find("./{*}tr/{*}tc/{*}subList")
    sender, recipient = first_cell.findall("./{*}p")
    assert "서초구청장" in "".join(sender.itertext())
    assert "감사과" in "".join(recipient.itertext())
    for p in (sender, recipient):
        assert para_style(header, p).find("{*}breakSetting").get("keepWithNext") == "1"
    assert footer.get("pageBreak") == "NONE"
    assert footer.find("{*}pos").get("treatAsChar") == "1"
    assert "전화번호 02-000-0000" in "".join(footer.itertext())


def test_official_sender_table_reserves_its_height(tmp_path):
    _, header, section = build(tmp_path, "official", to="수신자 참조", recipients=["감사과"])
    paragraphs = section.findall("./{*}p")
    closing = paragraphs[-1]
    assert "끝." in "".join(paragraphs[-3].itertext())
    footer = closing.find("./{*}run/{*}tbl")
    rows = footer.findall("./{*}tr")
    sender = rows[0].find("./{*}tc/{*}subList/{*}p")
    assert "서초구청장" in "".join(sender.itertext())
    assert para_style(header, sender).find("{*}align").get("horizontal") == "CENTER"
    assert "주무관" in "".join(rows[2].itertext())
    assert footer.get("pageBreak") == "NONE"
    position = footer.find("{*}pos")
    assert position.get("treatAsChar") == "1"
    assert position.get("allowOverlap") == "0"
    assert position.get("vertOffset") == "0"

    # 글자보다 큰 결문 표의 높이를 본문 흐름에서 줄 높이에 반영해야 한다.
    run = closing.find("./{*}run")
    font = header.find(f'.//{{*}}charPr[@id="{run.get("charPrIDRef")}"]')
    spacing = para_style(header, closing).find(".//{*}lineSpacing")
    assert spacing.get("type") == "PERCENT"
    text_height = int(font.get("height")) * int(spacing.get("value")) // 100
    table_height = int(footer.find("{*}sz").get("height"))
    assert table_height > text_height
    assert position.get("affectLSpacing") == "1", (table_height, text_height)


def test_first_and_second_attachment_share_columns(tmp_path):
    # A6 후속 문단은 왼쪽 여백으로 번호를 맞추고 번호 뒤에는 탭 하나만 둔다.
    _, header, section = build(tmp_path, attachments=["신청서 1부.", "안내문 1부."])
    first = paragraph(section, "신청서 1부.")
    second = paragraph(section, "안내문 1부.")
    a, b = (para_style(header, p) for p in (first, second))
    margin = lambda p, key: int(p.find(f".//{{*}}{key}").get("value"))
    assert margin(a, "left") == 0
    assert margin(b, "left") == 4500
    assert -margin(a, "intent") == -margin(b, "intent") + margin(b, "left")
    assert second.find(".//{*}t").text == "2."
    assert first.find(".//{*}tab").get("width") == second.find(".//{*}tab").get("width")
    assert "".join(second.itertext()).endswith("  끝.")


def test_issue_only_and_approval_widths(tmp_path):
    # A7·A17 실제 칸을 검사한다. 별도 접수 값이 있으면 두 칸을 유지한다.
    _, _, section = build(tmp_path)
    table = section.findall(".//{*}tbl")[-1]
    issue = next(c for c in table.findall(".//{*}tc") if "교통행정과-5821" in "".join(c.itertext()))
    assert "시행  교통행정과-5821 (2026. 12. 2.)" in "".join(issue.itertext())
    assert issue.find("{*}cellSpan").get("colSpan") == table.get("colCnt")
    assert "접수" not in "".join(table.itertext())
    approval_widths = [int(c.find("{*}cellSz").get("width")) for c in table.findall("./{*}tr")[2].findall("{*}tc")]
    assert approval_widths[1] > max(approval_widths[0], approval_widths[2])
    _, _, other = build(tmp_path, doc_no={"issue":"과-1", "receive_date":"2026-12-02"})
    assert "접수  (2026. 12. 2.)" in "".join(other.itertext())


def test_blank_closing_labels_and_blanks(tmp_path):
    # A4 빈 결문에서 구분자는 생략한다. A5 담당자가 채울 항목의 위치를 표시한다.
    result, _, section = build(tmp_path, approval={}, doc_no={}, contact={})
    closing = section.findall(".//{*}tbl")[-1]
    closing_text = "".join(closing.itertext())
    assert "()" not in closing_text and "/" not in closing_text
    expected = {"approval.drafter.name", "approval.reviewers[0].name", "approval.approver.name",
                "doc_no.issue", "contact.zip", "contact.phone", "contact.fax"}
    assert {blank["위치"] for blank in result["blanks"] if blank["자리표시"] == ""} == expected
    assert result["warnings"] == []
    complete, _, _ = build(tmp_path)
    assert all(blank["자리표시"] for blank in complete["blanks"])


def test_markdown_bold_and_body_placeholders(tmp_path):
    # A1·A2 본문·표·줄 목록에서 자리표시를 유지한다.
    result, header, section = build(tmp_path, body=[
        {"type": "p", "text": "**90일** 이내"},
        {"type": "p", "text": "(원고의 위반 사실)"},
        {"type": "table", "rows": [["내용"], ["○○구"]]},
        {"type": "lines", "lines": ["(원고의 법령·조문)"]},
    ])
    bold_run = next(run for run in paragraph(section, "90일").findall("{*}run") if "".join(run.itertext()) == "90일")
    assert header.find(f'.//{{*}}charPr[@id="{bold_run.get("charPrIDRef")}"]/{{*}}bold') is not None
    assert "**" not in "".join(section.itertext()) and "＊＊" not in "".join(section.itertext())
    for path, token in (("body[1].text", "(원고의 위반 사실)"), ("body[2].rows[1][0]", "○○"),
                        ("body[3].lines[0]", "(원고의 법령·조문)")):
        assert {"위치": path, "자리표시": token} in result["blanks"]
        assert token in "".join(section.itertext())
    assert all("자리표시" not in warning for warning in result["warnings"])


def test_draft_warnings_preserve_the_manuscript(tmp_path):
    # A16 확인이 필요한 원고 표현은 발송 전에 경고한다.
    result, _, section = build(tmp_path, org="서초구", to="가상 민원인 A (조합원)",
                              via="서울특별시 → 서울특별시 서초구",
                              body=[{"type":"p", "text":"[가상 · 검토용 초안]"}])
    assert all(any(token in warning for warning in result["warnings"])
               for token in ("귀하", "이송 이력", "상위 지방자치단체", "검토용 초안"))
    assert "[가상 · 검토용 초안]" in "".join(section.itertext())


@pytest.mark.parametrize("kind", ["standard", "internal"])
def test_report_page_number_and_bold_typography(tmp_path, kind):
    # A12·A13·A14. 문서 첫 문단의 쪽 번호 조판 부호, 인라인 굵기 전후 서체·높이·자간·장평 일치.
    text = "민원 담당 인력은 2023년 이후 동결(창구 14명), 초과근무 월평균 21시간"
    doc = {
        "title": "시범 운영 결과", "body": [{"type":"l1", "text":text} for _ in range(25)]
        + [{"type":"l1", "text":"재방문율 **18% → 11%**로 감소"}],
    }
    _, header, section = parsed_build(tmp_path, doc, "report", report_kind=kind)
    assert header.find(".//{*}footer") is None
    assert section.find(".//{*}footerRef") is None
    number = section.find("./{*}p/{*}run/{*}ctrl/{*}pageNum")
    if kind == "internal":
        assert number.attrib == {"pos":"BOTTOM_CENTER", "formatType":"DIGIT", "sideChar":"-"}
    else:
        assert number is None
    runs = paragraph(section, "18% → 11%").findall("{*}run")
    styles = [header.find(f'.//{{*}}charPr[@id="{run.get("charPrIDRef")}"]') for run in runs]
    normal, bold, trailing = styles[-3:]
    assert normal.find("{*}bold") is None and bold.find("{*}bold") is not None
    assert trailing.find("{*}bold") is None
    for other in (bold, trailing):
        assert normal.get("height") == other.get("height")
        for tag in ("fontRef", "spacing", "ratio"):
            assert normal.find(f"{{*}}{tag}").attrib == other.find(f"{{*}}{tag}").attrib


def test_report_no_forced_compression_when_over_target(tmp_path):
    doc = {"title": "장문 보고서", "body": [
        {"type": "l1", "text": "민원실 운영 현황과 주민센터 업무 흐름을 검토한 내용을 설명합니다."}
        for _ in range(32)
    ]}
    result, _, _ = parsed_build(tmp_path, doc, "report", target_pages=1)
    assert any("본문이 1쪽을 넘음" in warning for warning in result["warnings"])
