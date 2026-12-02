"""직접 만든 별지 스타일 시험 서식. 지정된 폴더에 HWPX 두 종을 생성한다."""
from korean_report_hwpx.engine import blank as B, xml as X


def _paragraph(text):
    return X.para_xml(0, X.run_xml(0, "<hp:t>" + X.escape(text) + "</hp:t>"))


def _cell(text, row, col, width=12000, span=1, header=0):
    return X.tc_xml(2, _paragraph(text), col, row, width, 2000, colspan=span, header=header)


def _save(path, title, rows, cols, width, extra):
    table_rows = "".join("<hp:tr>" + "".join(row) + "</hp:tr>" for row in rows)
    table = X.tbl_xml(1, 2, len(rows), cols, width, len(rows) * 2000, table_rows)
    section = B.sec_pr(B.page_settings())
    title_paragraph = X.para_xml(0, X.run_xml(0, section + "<hp:t>" + X.escape(title) + "</hp:t>"))
    paragraphs = [title_paragraph, X.para_xml(0, X.run_xml(0, table)), *extra]
    B.save(path, B.header_xml(), B.section_xml(paragraphs), title=title)


def make_forms(directory):
    application = directory / "form_application.hwpx"
    declaration = directory / "form_declaration.hwpx"
    split_placeholder = X.para_xml(0, X.run_xml(0, "<hp:t>신청인 __</hp:t>")
                                    + X.run_xml(0, "<hp:t>__ (서명)</hp:t>"))
    _save(application, "별지 제1호서식 · 가상 시설 이용 신청서", [
        [_cell("성명 (필수)", 0, 0, 6000), _cell("", 0, 1),
         _cell("연락처 (선택)", 0, 2, 6000), _cell(" ", 0, 3)],
        [_cell("신청 내용*", 1, 0, 6000), _cell("", 1, 1, 30000, span=3)],
        [_cell("수령 방법", 2, 0, 6000), _cell("□ 방문   □ 우편", 2, 1, 30000, span=3)],
    ], 4, 36000, [_paragraph("신청일 (    )"), split_placeholder])
    _save(declaration, "별지 제2호서식 · 가상 변경 신고서", [
        [_cell("변경 전", 0, 0, 16000, header=1), _cell("변경 후 (필수)", 0, 1, 16000, header=1)],
        [_cell("", 1, 0, 16000), _cell("", 1, 1, 16000)],
    ], 2, 32000, [_paragraph("신고 사유 ____"), _paragraph("작성자 （）"), _paragraph("위와 같이 신고합니다.")])
    return application, declaration
