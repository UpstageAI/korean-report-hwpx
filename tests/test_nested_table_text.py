from korean_report_hwpx.engine.hwpx_doc import Hwpx


def run(content, style=0):
    return f'<hp:run charPrIDRef="{style}">{content}</hp:run>'


def paragraph(*runs):
    return '<hp:p paraPrIDRef="4">' + "".join(runs) + "</hp:p>"


def table(*cells):
    row = "".join(f"<hp:tc><hp:subList>{cell}</hp:subList></hp:tc>" for cell in cells)
    return f"<hp:tbl><hp:tr>{row}</hp:tr></hp:tbl>"


def nested_paragraph():
    inner = table(paragraph(run("<hp:t>안쪽</hp:t>")))
    middle = table(paragraph(run("<hp:t>가운데 앞</hp:t>"), run(inner), run("<hp:t>가운데 뒤</hp:t>")))
    outer = table(
        paragraph(run("<hp:t>바깥 앞</hp:t>"), run(middle), run("<hp:t>바깥 뒤</hp:t>")),
        paragraph(run("<hp:t>같은 행의 다음 셀</hp:t>", 7)),
    )
    adjacent = table(paragraph(run("<hp:t>이웃 표</hp:t>")))
    return paragraph(run("<hp:t>앞</hp:t>"), run(outer), run(adjacent), run("<hp:t>본문 끝</hp:t>", 3))


def test_nested_and_adjacent_tables_excluded_from_body():
    assert Hwpx.text(nested_paragraph(), tables=False) == "앞본문 끝"


def test_nested_and_adjacent_table_contents_in_document_order():
    assert Hwpx.text(nested_paragraph(), tables=True) == (
        "앞바깥 앞가운데 앞안쪽가운데 뒤바깥 뒤같은 행의 다음 셀이웃 표본문 끝"
    )


def test_representative_paragraph_style_uses_body_text():
    assert Hwpx.ids(nested_paragraph()) == ("4", "3")


def test_plain_paragraph_preserves_spaces_and_decodes_entities_once():
    p = paragraph(run('<hp:t>가<hp:tab width="800"/>나<hp:nbSpace/>다</hp:t>'),
                  run("<hp:t>&amp;&lt;표&gt;&#33;&amp;amp;</hp:t>"))
    expected = "가 나 다&<표>!&amp;"
    assert Hwpx.text(p) == expected
    assert Hwpx.text(p, tables=True) == expected
