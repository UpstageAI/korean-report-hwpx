"""받은 서식에서 행과 이름표를 고친 뒤 저장된 HWPX를 다시 연다."""
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import parts
from korean_report_hwpx.engine.form import HEAD_NS, PARAGRAPH_NS, SECTION_NS


def form(tmp_path, content):
    path = tmp_path / "form.hwpx"
    section = f'<s:sec xmlns:s="{SECTION_NS}" xmlns:hp="{PARAGRAPH_NS}">{content}</s:sec>'
    header = (f'<h:head xmlns:h="{HEAD_NS}"><h:borderFills itemCnt="1"><h:borderFill id="1">'
              '<h:topBorder type="SOLID" width="0.1 mm"/><h:bottomBorder type="SOLID" width="0.5 mm"/>'
              '</h:borderFill></h:borderFills></h:head>')
    with ZipFile(path, "w") as package:
        package.writestr("mimetype", "application/hwp+zip")
        package.writestr("Contents/section0.xml", section)
        package.writestr("Contents/header.xml", header)
    return str(path)


def para(text):
    return f'<hp:p><hp:run charPrIDRef="0"><hp:t>{text}</hp:t></hp:run></hp:p>'


def cell(row, col, text, down=1, across=1):
    return (f'<hp:tc borderFillIDRef="1"><hp:subList>{para(text)}</hp:subList>'
            f'<hp:cellAddr rowAddr="{row}" colAddr="{col}"/><hp:cellSpan rowSpan="{down}" colSpan="{across}"/>'
            f'<hp:cellSz height="{10 * down}"/></hp:tc>')


def table(rows, cols):
    body = "".join("<hp:tr>" + row + "</hp:tr>" for row in rows)
    return f'<hp:p><hp:run><hp:tbl rowCnt="{len(rows)}" colCnt="{cols}"><hp:sz height="{10*len(rows)}"/>{body}</hp:tbl></hp:run></hp:p>'


def decoded(path):
    with ZipFile(path) as package:
        return ET.fromstring(package.read("Contents/section0.xml"))


@pytest.mark.parametrize("row", [0, 1, 2])
def test_merge_starts_crosses_or_ends_on_model(tmp_path, row):
    # 왼쪽 두 열은 세 행을 함께 쓴다. 가운데 칸은 둘째 행부터 합쳐진다.
    rows = [cell(0, 0, "구분", 3, 2) + cell(0, 2, "갑") + cell(0, 3, "열0"),
            cell(1, 2, "을", 2) + cell(1, 3, "열1"), cell(2, 3, "열2")]
    path = form(tmp_path, table(rows, 4))
    key = server.read_hwpx(path, query=f"열{row}")["paragraphs"][0]["id"]
    values = ["", "가" if row == 0 else "", "추가"]
    result = server.edit_hwpx(path, [{"row_after": key, "rows": [values, values]}, {"row_after": key, "rows": [values]}],
                              out_path=str(tmp_path / "edited.hwpx"))
    target = decoded(result["path"]).find(".//{*}tbl")
    assert target.get("rowCnt") == "6" and target.find("{*}sz").get("height") == "60"
    grid = {}
    for y, tr in enumerate(target.findall("{*}tr")):
        for tc in tr.findall("{*}tc"):
            address, span = tc.find("{*}cellAddr"), tc.find("{*}cellSpan")
            x, down, across = int(address.get("colAddr")), int(span.get("rowSpan")), int(span.get("colSpan"))
            assert int(address.get("rowAddr")) == y
            assert int(tc.find("{*}cellSz").get("height")) == 10 * down
            for yy in range(y, y + down):
                for xx in range(x, x + across):
                    assert (yy, xx) not in grid
                    grid[yy, xx] = (tc.findtext(".//{*}t"), tc.get("borderFillIDRef"))
    assert set(grid) == {(y, x) for y in range(6) for x in range(4)}
    assert all(grid[y, 0] == grid[y, 1] == ("구분", "1") for y in range(6))
    assert [grid[y, 3][0] for y in range(6)] == [f"열{i}" for i in range(row + 1)] + ["추가"] * 3 + [f"열{i}" for i in range(row + 1, 3)]
    assert [grid[y, 2][0] for y in range(6)] == ["갑"] + (["가"] * 3 + ["을"] * 2 if row == 0 else ["을"] * 5)
    if row == 2:
        assert [grid[y, 3][1] for y in range(2, 6)] == ["2", "2", "2", "1"]


@pytest.mark.parametrize(("rows", "values", "reason"), [
    ([cell(0, 0, "기준", 2) + cell(0, 1, "옆"), cell(1, 1, "")], ["덮어씀", ""], "세로로 합친 칸"),
    ([cell(0, 0, "기준", 2, 2), ""], [""], "모든 칸"),
    ([cell(0, 0, "기준", 2) + cell(0, 1, ""), cell(1, 0, "")], ["", ""], "격자"),
    ([cell(0, 0, "기준")], ["기록"], "격자"),
    ([cell(0, 0, "기준", 2) + cell(0, 1, "")], ["", ""], "격자"),
])
def test_row_refuses_ambiguous_or_invalid_grid(tmp_path, rows, values, reason):
    path = form(tmp_path, table(rows, 2))
    key = server.read_hwpx(path, query="기준")["paragraphs"][0]["id"]
    dest = tmp_path / "edited.hwpx"
    with pytest.raises(ValueError, match=reason):
        server.edit_hwpx(path, [{"row_after": key, "rows": [values]}], out_path=str(dest))
    assert not dest.exists()


def fields(path):
    seen = server.read_hwpx(path, blanks=True)
    return {slot["id"]: slot for slot in [*seen["slots"], *seen.get("part_slots", [])] if "parts" in slot}


def test_fill_preserves_runs_tab_and_unselected_text(tmp_path):
    content = ('<hp:p><hp:run charPrIDRef="0"><hp:t>성 명：</hp:t></hp:run>'
               '<hp:run charPrIDRef="1"><hp:t>      <hp:tab/>전화:  (서명)</hp:t></hp:run></hp:p>')
    path = form(tmp_path, content + para("생년월일   년   월   일   (서명)") + para("안내:    근거: 제3조"))
    labels = fields(path)
    assert {k: [p["name"] for p in v["parts"]] for k, v in labels.items()} == {"s0.p1": ["성명", "전화"], "s0.p2": ["년", "월", "일"]}
    done = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": "가상"}}, {"id": "s0.p2", "fill": {"일": "7", "년": "2026"}}],
                            out_path=str(tmp_path / "first.hwpx"), list_blanks=True)
    assert [p["text"] for p in server.read_hwpx(done["path"])["paragraphs"]] == [
        "성 명：가상  \t전화:  (서명)", "생년월일2026년   월  7일   (서명)", "안내:    근거: 제3조"]
    node = decoded(done["path"]).find("{*}p")
    assert node.findall("{*}run")[1].find("{*}t").text == "가상  "
    assert node.find(".//{*}tab") is not None
    remaining = fields(done["path"])
    assert [p["name"] for p in remaining["s0.p1"]["parts"]] == ["전화"]
    assert [p["name"] for p in remaining["s0.p2"]["parts"]] == ["월"]
    again = server.edit_hwpx(done["path"], [{"id": "s0.p1", "fill": {"전화": "000-1234"}}], out_path=str(tmp_path / "second.hwpx"))
    assert server.read_hwpx(again["path"], query="전화")["paragraphs"][0]["text"] == "성 명：가상  \t전화: 000-1234(서명)"


@pytest.mark.parametrize(("edit", "message"), [
    ({"fill": {"주소": "가상"}}, "빈 이름표"),
    ({"fill": {"성명": "가\n상"}}, "줄바꿈"),
    ({"fill": {"성명": "가\u2028상"}}, "줄바꿈"),
    ({"fill": {}, "text": "전체"}, "이름표를 채우려면"),
    ({"fill": {"성명": 10}}, "문자열"),
])
def test_fill_rejects_invalid_request(tmp_path, edit, message):
    path = form(tmp_path, para("성명:    전화:  "))
    with pytest.raises(ValueError, match=message):
        server.edit_hwpx(path, [{"id": "s0.p1", **edit}], out_path=str(tmp_path / "edited.hwpx"))


def test_discovery_handles_date_range_and_plain_labels(tmp_path):
    path = form(tmp_path, para("   년   월   일 ~   년   월   일") + para("직급    성명    (인)") +
                para("전화:    전화:    ") + para("이 서식은 법 제1조(근거:    적용:    )를 따른다."))
    labels = fields(path)
    assert [[p["name"] for p in slot["parts"]] for slot in labels.values()] == [
        ["시작 년", "시작 월", "시작 일", "종료 년", "종료 월", "종료 일"], ["직급", "성명"]]


def test_partial_fill_after_a_long_value_and_full_width_spaces(tmp_path):
    path = form(tmp_path, para("성명:　　전화:  "))
    long_value = "가나다" * 200
    first = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": long_value}}], str(tmp_path / "long.hwpx"))
    assert [f["name"] for f in fields(first["path"])["s0.p1"]["parts"]] == ["전화"]
    assert first["changes"][0]["after"] == "성명: " + long_value + "  전화:  "   # 전각 공백 빈칸도 반각 한 칸 띄움
    result = server.edit_hwpx(first["path"], [{"id": "s0.p1", "fill": {"전화": "1"}}], str(tmp_path / "last.hwpx"))
    assert not fields(result["path"])


def test_protected_cell_and_fields_with_controls(tmp_path):
    content = table([cell(0, 0, "성명:  전화:  ")], 1).replace("<hp:tc ", '<hp:tc protect="1" ')
    content += '<hp:p><hp:run><hp:ctrl><hp:fieldBegin/></hp:ctrl><hp:t>직위:  성명:  </hp:t></hp:run></hp:p>'
    path = form(tmp_path, content)
    assert not fields(path)
    for par in server.read_hwpx(path, query="성명")["paragraphs"]:
        with pytest.raises(ValueError, match="빈자리"):
            server.edit_hwpx(path, [{"id": par["id"], "fill": {"성명": "신청인"}}], str(tmp_path / "unused.hwpx"))


def test_two_original_rows_extend_one_merge_and_shift_cell_zone(tmp_path):
    content = table([cell(0, 0, "유형", 2) + cell(0, 1, "첫째"), cell(1, 1, "둘째"), cell(2, 0, "끝", across=2)], 2)
    zones = ('<hp:cellzoneList><hp:cellzone startRowAddr="0" endRowAddr="1"/>'
             '<hp:cellzone startRowAddr="2" endRowAddr="2"/></hp:cellzoneList>')
    path = form(tmp_path, content.replace("<hp:tr>", zones + "<hp:tr>", 1))
    ids = {p["text"]: p["id"] for p in server.read_hwpx(path)["paragraphs"]}
    edits = [{"row_after": ids[name], "rows": [["", name + " 뒤"]]} for name in ("둘째", "첫째")]
    root = decoded(server.edit_hwpx(path, edits, str(tmp_path / "zones.hwpx"))["path"])
    assert [p.text for p in root.findall(".//{*}tc/{*}subList/{*}p/{*}run/{*}t")] == ["유형", "첫째", "첫째 뒤", "둘째", "둘째 뒤", "끝"]
    assert root.find(".//{*}cellSpan").get("rowSpan") == "4"
    assert [(z.get("startRowAddr"), z.get("endRowAddr")) for z in root.findall(".//{*}cellzone")] == [("0", "3"), ("4", "4")]


@pytest.mark.parametrize("text", [
    "구분: 대표 성명:     ",                      # 한 칸 띄운 '구분:'은 빈자리가 아니다
    "작성방법: 날짜:   과 성명:  을 적습니다",       # 작성 안내 문장
])
def test_single_space_or_instruction_is_not_a_blank(text):
    names = [part.name for part in parts.locate(text)]
    assert "구분" not in names and "작성방법" not in names and "날짜" not in names


@pytest.mark.parametrize(("template", "names"), [
    ("금액:~원", ["금액"]),
    ("기간：~일", ["기간"]),
    ("금액:~원 기간:~일", ["금액", "기간"]),
    ("기간:~일, 금액:~원", ["기간", "금액"]),
    ("제 출 일 :~년~월~일(제출기한~년~월~일)",
     ["제출일 년", "제출일 월", "제출일 일", "제출기한 년", "제출기한 월", "제출기한 일"]),
    ("다음과 같이 서기~년~월~일~시~분부터", ["년", "월", "일", "시", "분"]),
    ("~년 제~회", ["년", "회"]),
    ("금~원정 (￦~원정)", ["한글 금액", "숫자 금액"]),
    ("｢조세범 처벌법｣ 제~조 제~항 제~호", ["조", "항", "호"]),
    ("조세범 처벌법 제~조 제~항 제~호 위반", ["조", "항", "호"]),
    ("【접수번호】조사 국(조사  과) 제~호", ["접수번호"]),
    ("※~연도~기분~세~원 부과처분", ["연도", "기분", "세목", "금액"]),
    ("팀장~급  성명~(인)", ["직급", "성명"]),
    ("검토자~급~(인 또는 서명)", ["직급", "성명"]),
    ("위 신청인 ○○세무서(국, 실)  과  팀  담당~급  성명~(인)", ["직급", "성명"]),
    ("○ 성명(대표자) :  000 귀하(대리인 :~귀하)", ["대리인"]),
    ("전화(~)~, 전송(~)~/공무원의 공식 전자우편주소    /공개구분",
     ["전화 지역번호", "전화 번호", "전송 지역번호", "전송 번호"]),
])
def test_printed_anchors_remain_through_partial_fills(tmp_path, template, names):
    # 서로 다른 사본을 차례로 열어 나머지 이름과 그 범위를 다시 확인한다.
    text = template.replace("~", "    ")
    path = form(tmp_path, para(text))
    for i, name in enumerate(names):
        remaining = fields(path)["s0.p1"]["parts"]
        assert [p["name"] for p in remaining] == names[i:]
        offset = 0
        for field in remaining:
            offset = text.index("    ", offset)
            assert (field["start"], field["end"]) == (offset, offset + 4)
            offset += 4
        result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {name: "1234"}}],
                                  str(tmp_path / f"part-{i}.hwpx"))
        start, end = remaining[0]["start"], remaining[0]["end"]
        padding = "  " if name == "대리인" else ""
        lead = " " if text[start - 1] == ":" else ""   # 쌍점 뒤 빈칸은 한 칸 남긴다
        text = text[:start] + lead + "1234" + padding + text[end:]
        path = result["path"]
        assert server.read_hwpx(path)["paragraphs"][0]["text"] == text
    assert not fields(path)


@pytest.mark.parametrize("text", [
    "금액:    원을 기입합니다", "기간: 10일 이내", "제출일 :   년   월   일(접수 확인)",
    "참고: 다음과 같이 서기    년    월    일    시    분부터", "2026년 제1회",
    "금    원정 (참고 금액)", "｢조세범 처벌법｣ 제3조 제1항 제2호",
    "법  제   조    법  제   조", "접수번호 부여 방법은 제    호와 같다",
    "※ 연도 및 기분에 따라 부과처분", "검토자    직    성명",
    "기안자(직위/직급)    서명 검토자(직위/직급)   서명", "우   주소    /홈페이지 주소",
    "○ 성명(대표자) :  000 귀하(대리인 : 선임 필요)", "전화(지역번호) , 전송(옵션) /공개구분",
])
def test_printed_text_refuses_fill(tmp_path, text):
    path = form(tmp_path, para(text))
    assert not fields(path)
    with pytest.raises(ValueError, match="빈자리"):
        server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"금액": "1"}}], str(tmp_path / "unused.hwpx"))


@pytest.mark.parametrize(("value", "widths", "warned"), [
    ("1", ["700", "4000", "4000"], False),       # 첫 탭 앞 (12pt 숫자 한 자)
    ("가상", ["2900", "4000"], False),           # 첫 탭을 넘어감
    ("가나다라마", ["3300"], False),             # 두 탭을 넘어감
    ("가상" * 10, ["1300", "4000", "4000"], True),
])
def test_tab_only_fill_retains_original_stops_and_style(tmp_path, value, widths, warned):
    tabs = "".join(f'<hp:tab width="{n}"/>' for n in (1300, 4000, 4000))
    content = ('<hp:p><hp:run charPrIDRef="3"><hp:t>성명:</hp:t></hp:run>'
               f'<hp:run charPrIDRef="4"><hp:t>{tabs}전화:  </hp:t></hp:run></hp:p>')
    path = form(tmp_path, content)
    replace_header(path, '<h:charProperties><h:charPr id="3" height="1200"/>'
                   '<h:charPr id="4" height="800"/></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value}}], str(tmp_path / "filled.hwpx"))
    node = decoded(result["path"])
    assert node.find(".//{*}run[@charPrIDRef='3']/{*}t").text == "성명:" + value
    assert [tab.get("width") for tab in node.findall(".//{*}tab")] == widths
    assert [f["name"] for f in fields(result["path"])["s0.p1"]["parts"]] == ["전화"]
    assert bool(result.get("warnings")) == warned
    if warned:
        assert "s0.p1: 성명" in result["warnings"][0]


@pytest.mark.parametrize(("value", "tabs", "widths", "edge"), [
    ("가나다라", (800, 4000, 4000), ["800", "4000", "4000"], True),    # 값 끝(4800)이 둘째 탭 위치(4800)와 꼭 같음(0)
    ("가나다라", (804, 4000, 4000), ["4", "4000"], True),               # 탭 위치 4 앞에서 끝남 → 남은 폭 4로 같은 자리
    ("가나다", (800, 4000, 4000), ["1200", "4000"], False),            # 값 끝 3600, 가까운 탭 위치와 1200 떨어짐
    # 한글(맥)에서 본 두 서식을 같은 거리로 옮긴 것.
    # 별지27 법인명: 값 끝이 탭 위치를 0.04pt 넘음 → 한글은 다음 탭으로 넘기지 않으므로 탭을 그대로 둔다.
    ("가나다라", (796, 4000, 4000), ["796", "4000", "4000"], True),
    # 별지13 생년월일: 6.84pt 넘음 → 한글도 다음 탭으로 넘기므로 넘은 탭을 빼고 남은 거리로 맞춘다.
    ("가나다라", (116, 4000, 4000, 4000), ["3316", "4000"], False),
])
def test_warns_when_value_ends_at_a_tab_stop(tmp_path, value, tabs, widths, edge):
    tabs = "".join(f'<hp:tab width="{n}"/>' for n in tabs)
    path = form(tmp_path, '<hp:p><hp:run charPrIDRef="3"><hp:t>성명:</hp:t></hp:run>'
                f'<hp:run charPrIDRef="3"><hp:t>{tabs}전화:  </hp:t></hp:run></hp:p>')
    replace_header(path, '<h:charProperties><h:charPr id="3" height="1200"/></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value}}], str(tmp_path / "edge.hwpx"))
    assert [tab.get("width") for tab in decoded(result["path"]).findall(".//{*}tab")] == widths
    assert any("거의 같아" in w for w in result.get("warnings", [])) == edge


def replace_header(path, styles):
    with ZipFile(path) as package:
        files = {name: package.read(name) for name in package.namelist()}
    header = f'<h:head xmlns:h="{HEAD_NS}" xmlns:hp="{PARAGRAPH_NS}"><h:refList>{styles}</h:refList></h:head>'
    with ZipFile(path, "w") as package:
        files["Contents/header.xml"] = header.encode()
        for name, content in files.items():
            package.writestr(name, content)


@pytest.mark.parametrize(("stops", "value", "remaining", "warning"), [
    ("", "1", 2, False),            # 구역의 3000 간격. '성명:'은 2300.
    ("", "12", 1, False),
    ('<h:tabItem pos="2450" type="LEFT"/><h:tabItem pos="6000" type="LEFT"/>', "1", 1, False),
    ('<hp:switch><hp:case><h:tabItem pos="2450" type="LEFT" unit="HWPUNIT"/>'
     '<h:tabItem pos="6200" type="LEFT" unit="HWPUNIT"/></hp:case>'
     '<hp:default><h:tabItem pos="4900" type="LEFT"/><h:tabItem pos="12400" type="LEFT"/></hp:default></hp:switch>', "123456", 1, False),
    ('<h:tabItem pos="2450" type="RIGHT"/>', "1", 2, True),
])
def test_uses_custom_or_section_tab_stops_without_saved_width(tmp_path, stops, value, remaining, warning):
    path = form(tmp_path, '<hp:p paraPrIDRef="1"><hp:run><hp:secPr tabStopVal="3000"/>'
                '<hp:t>성명:<hp:tab/><hp:tab/>전화:  </hp:t></hp:run></hp:p>')
    replace_header(path, f'<h:paraProperties><h:paraPr id="1" tabPrIDRef="2"/></h:paraProperties>'
                   f'<h:tabProperties><h:tabPr id="2">{stops}</h:tabPr></h:tabProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value}}], str(tmp_path / "tabs.hwpx"))
    assert len(decoded(result["path"]).findall(".//{*}tab")) == remaining
    assert bool(result.get("warnings")) == warning


def test_partial_amount_with_internal_spaces(tmp_path):
    path = form(tmp_path, para("금    원정 (￦    원정)"))
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"한글 금액": "일백 이십만"}}],
                              str(tmp_path / "money.hwpx"))
    assert [p["name"] for p in fields(result["path"])["s0.p1"]["parts"]] == ["숫자 금액"]


def test_fill_two_tab_fields_in_reverse_order(tmp_path):
    tabs = '<hp:tab width="400"/><hp:tab width="4000"/>'
    path = form(tmp_path, para("성명:" + tabs + "전화:" + tabs + "주소:  "))
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"전화": "123", "성명": "가"}}],
                              str(tmp_path / "three.hwpx"))
    node = decoded(result["path"])
    assert result["changes"][0]["after"] == "성명:가\t전화:123\t주소:  "
    assert [t.get("width") for t in node.findall(".//{*}tab")] == ["3400", "2900"]
    assert [p["name"] for p in fields(result["path"])["s0.p1"]["parts"]] == ["주소"]


def test_fill_at_last_stop_keeps_adjacent_label_readable(tmp_path):
    path = form(tmp_path, para('성명:<hp:tab width="1000"/>전화:   '))
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": "가"}}], str(tmp_path / "edge.hwpx"))
    assert result["changes"][0]["after"] == "성명:가\t전화:   "
    assert "성명" in result["warnings"][0]
    assert fields(result["path"])["s0.p1"]["parts"][0]["name"] == "전화"


def test_later_label_keeps_tabs_after_earlier_label_overflows(tmp_path):
    # 앞 이름표 값이 탭을 모두 넘으면 뒤 글자 위치를 알 수 없으므로 뒤 이름표의 탭도 건드리지 않는다.
    tabs = '<hp:tab width="900"/><hp:tab width="9000"/>'
    wide = '<hp:tab width="900"/><hp:tab width="30000"/>'
    path = form(tmp_path, para("성명:" + tabs + "전화:" + wide + "주소:  "))
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": "홍길동" * 7, "전화": "010"}}],
                              str(tmp_path / "overflow.hwpx"))
    assert [t.get("width") for t in decoded(result["path"]).findall(".//{*}tab")] == ["900", "9000", "900", "30000"]
    assert [w.split(" — ")[0] for w in result["warnings"]] == ["s0.p1: 성명", "s0.p1: 전화"]


def test_refusal_points_to_text_or_find_replace(tmp_path):
    path = form(tmp_path, para("우    주소                    /홈페이지 주소"))
    with pytest.raises(ValueError, match=r"\{find, replace\}"):
        server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"주소": "세종"}}], str(tmp_path / "unused.hwpx"))


LINE = '<hp:linesegarray><hp:lineseg textpos="0" horzpos="0" horzsize="{size}"/>{more}</hp:linesegarray>'


@pytest.mark.parametrize(("blank", "tabs", "value", "size", "more", "kept"), [
    # 뒤 이름표가 원래 자리에 남는 채움은 한글이 저장된 탭 폭을 쓰도록 줄 배치를 둔다(별지13 위임장).
    ("    ", (900, 4000), "가나", 40000, "", True),          # 빈칸과 같은 폭의 값(마지막 탭 뒤 전화번호는 숫자여도 됨)
    ("", (1800, 4000), "가", 40000, "", True),               # 남은 탭 폭을 고친 값
    ("", (4116, 4000, 4000, 4000), "가나다라", 40000, "", True),  # 넘은 탭을 빼고 남은 폭을 고친 값(별지13 생년월일)
    # 아래는 한글이 탭 위치를 다시 계산해야 하므로 줄 배치를 지운다.
    # 글꼴 폭을 모르는 탭 앞 숫자·영문 값은 오차가 1.5pt에 이를 수 있어 줄 배치를 지운다(글꼴 없는 시험 서식).
    # 바탕·바탕체는 아래 test_digit_width_by_font에서 본다.
    ("", (4116, 4000, 4000, 4000), "1990-03-15", 40000, "", False),
    ("    ", (900, 4000), "A123", 40000, "", False),
    ("", (4796, 4000, 4000), "가나다라", 40000, "", False),  # 추정으로만 0.04pt 넘어 탭을 그대로 둔 값(별지27 법인명)
    ("", (1800, 4000), "가", 40000, '<hp:lineseg textpos="9"/>', False),   # 두 줄 이상
    ("", (1800, 4000), "가", 9000, "", False),               # 줄 끝 값이 저장된 줄 너비를 넘음
])
def test_keeps_stored_line_layout_only_when_later_labels_stay(tmp_path, blank, tabs, value, size, more, kept):
    tab = "".join(f'<hp:tab width="{n}"/>' for n in tabs)
    path = form(tmp_path, '<hp:p><hp:run charPrIDRef="3"><hp:t>성명：</hp:t></hp:run>'
                f'<hp:run charPrIDRef="3"><hp:t>{blank}{tab}전화：  </hp:t></hp:run>{LINE.format(size=size, more=more)}</hp:p>')
    replace_header(path, '<h:charProperties><h:charPr id="3" height="1200"/></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value, "전화": "010-0000-0000"}}],
                              str(tmp_path / "line.hwpx"))
    assert (decoded(result["path"]).find(".//{*}linesegarray") is not None) == kept


@pytest.mark.parametrize(("text", "values", "after"), [
    # 반각 쌍점 뒤 값은 한 칸 띄운다. 빈칸이 있으면 첫 칸을 남기고, 줄 끝에 붙은 자리면 한 칸을 넣는다.
    ("◦ 성   명 :          ◦ 전화번호 :  ", {"성명": "신청인", "전화번호": "000"}, "◦ 성   명 : 신청인   ◦ 전화번호 : 000"),
    ("◦ 자  격 :          ◦ 관  계 :", {"자격": "대리", "관계": "부"}, "◦ 자  격 : 대리     ◦ 관  계 : 부"),
    # 줄 끝 빈칸이 한 칸뿐이면 그 칸이 띄움이다. 값은 그 뒤에 붙고 글이 한 칸 길어진다.
    # (줄 가운데의 한 칸은 이름표 빈자리로 나누지 않는다.)
    ("◦ 성명 :      ◦ 사업자등록번호 : ", {"성명": "홍", "사업자등록번호": "000"}, "◦ 성명 : 홍   ◦ 사업자등록번호 : 000"),
    # 전각 공백 빈칸은 반각 한 칸으로 띄우고 전각 공백부터 바꾼다. 줄바꿈 없는 공백(U+00A0)은 공백처럼 남긴다.
    ("성명:\u3000\u3000\u3000 전화:  ", {"성명": "홍"}, "성명: 홍\u3000 전화:  "),
    ("성명:\u00a0    전화:  ", {"성명": "홍"}, "성명:\u00a0홍  전화:  "),
    # 전각 쌍점은 글자에 여백이 있어 띄우지 않는다(원본 '성 명：' 그대로).
    ("◦ 성   명：          ◦ 전화번호：  ", {"성명": "신청인", "전화번호": "000"}, "◦ 성   명：신청인    ◦ 전화번호：000"),
])
def test_value_after_halfwidth_colon_keeps_one_space(tmp_path, text, values, after):
    path = form(tmp_path, para(text))
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": values}], str(tmp_path / "colon.hwpx"))
    assert result["changes"][0]["after"] == after


@pytest.mark.parametrize(("face", "value", "widths", "kept"), [
    # 바탕: 한글이 그리는 한컴 바탕 폭. 숫자 0.583em → '12'는 1399 → 첫 탭 2000−1399.
    ("바탕", "12", ["601", "4000", "4000"], True),
    ("바탕", "모름", ["3600", "4000"], True),                 # 별지13 한글값: 한글은 고치지 않는다
    # 바탕체(고정폭): 반각 글자가 꼭 0.5em이라 고치지 않고 줄 배치를 둔다(별지13-1 위임해지).
    ("바탕체", "12", ["800", "4000", "4000"], True),
    ("굴림체", "12", ["800", "4000", "4000"], True),
    # 바탕의 소문자·문장부호도 글자마다 한컴 바탕 폭이다. 'a-1/2.'는 0.5·0.833·0.583·0.333·0.583·0.291em
    # = 3.123em(12pt에서 3748) → 첫 탭을 넘어 2000+4000−3748.
    ("바탕", "a-1/2.", ["2252", "4000"], True),
    # 별지20에서 한글로 확인한 괄호 0.5em: '(i)'는 0.5·0.291·0.5em = 1.291em(1549) → 첫 탭 2000−1549.
    ("바탕", "(i)", ["451", "4000", "4000"], True),
    # '(A)'는 1.75em(2100)이라 첫 탭을 1pt 넘는다. 1.5pt 안에서 넘은 탭은 원래대로 두고 줄 배치를 지운다.
    ("바탕", "(A)", ["2000", "4000", "4000"], False),
    # 이름이 '체'로 끝나도 고정폭이 아닌 글꼴은 모르는 글꼴로 다룬다(공개 서식의 '휴먼편지체').
    ("휴먼편지체", "12", ["800", "4000", "4000"], False),
    # 폭을 모르는 글꼴: 숫자 두 자의 오차가 1.5pt에 이를 수 있어 줄 배치를 지운다(0.13.4와 같음).
    ("신명 태명조", "12", ["800", "4000", "4000"], False),
    # HCI Poppy·한양신명조·돋움: 한글에서 '(주)가상 A-12'로 확인한 배율. 줄 배치를 남긴다.
    # 'A-12' 돋움: 대문자 0.62×1.09, '-'는 배율 없음(0.5em, 오차 어림 108 < 150), 숫자 0.5×1.19×2
    # → 2.3658em(2839) → 첫 탭(2000)을 넘어 2000+4000−2839.
    ("돋움", "A-12", ["3161", "4000"], True),               # 국세심사22 분류기호 'A-1234'
    ("HCI Poppy", "12", ["788", "4000", "4000"], True),     # 별지17: 숫자 1.01
    ("한양신명조", "12", ["788", "4000", "4000"], True),     # 별지27: 숫자 1.01
])
def test_digit_width_by_font(tmp_path, face, value, widths, kept):
    tabs = "".join(f'<hp:tab width="{n}"/>' for n in (2000, 4000, 4000))
    path = form(tmp_path, '<hp:p><hp:run charPrIDRef="3"><hp:t>성명：</hp:t></hp:run>'
                f'<hp:run charPrIDRef="3"><hp:t>{tabs}전화：  </hp:t></hp:run>{LINE.format(size=40000, more="")}</hp:p>')
    replace_header(path, f'<h:fontfaces><h:fontface lang="LATIN"><h:font id="0" face="{face}"/></h:fontface></h:fontfaces>'
                   '<h:charProperties><h:charPr id="3" height="1200"><h:fontRef hangul="0" latin="0"/></h:charPr></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value}}], str(tmp_path / "face.hwpx"))
    node = decoded(result["path"])
    if widths is not None:
        assert [t.get("width") for t in node.findall(".//{*}tab")] == widths
    assert (node.find(".//{*}linesegarray") is not None) == kept


@pytest.mark.parametrize(("value", "widths", "spaces", "kept", "warned"), [
    # 별지20 대표자(성명): 탭 두 개(424+4000) 뒤에 공백이 열 칸 있다. 값(7200)이 탭 칸보다 2776 길어도
    # 공백 다섯 칸(3000)을 지우면 1.5pt 여유를 두고 들어가므로, 마지막 탭만 남겨 224로 메운다.
    ("가나다라마바", ["224"], 5, True, False),
    # 공백 열 칸으로도 모자라면 0.13.5처럼 원래 탭을 두고 알린다.
    ("가나다라마바사아자차", ["424", "4000"], 10, False, True),
])
def test_value_longer_than_tabs_uses_spaces_after(tmp_path, value, widths, spaces, kept, warned):
    tabs = '<hp:tab width="424"/><hp:tab width="4000"/>'
    path = form(tmp_path, '<hp:p><hp:run charPrIDRef="3"><hp:t>성명：</hp:t></hp:run>'
                f'<hp:run charPrIDRef="3"><hp:t>{tabs}{" " * 10}◦ 전화：  </hp:t></hp:run>{LINE.format(size=40000, more="")}</hp:p>')
    replace_header(path, '<h:fontfaces><h:fontface lang="LATIN"><h:font id="0" face="바탕"/></h:fontface></h:fontfaces>'
                   '<h:charProperties><h:charPr id="3" height="1200"><h:fontRef hangul="0" latin="0"/></h:charPr></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": value}}], str(tmp_path / "long.hwpx"))
    node = decoded(result["path"])
    assert [t.get("width") for t in node.findall(".//{*}tab")] == widths
    assert result["changes"][0]["after"] == "성명：" + value + "\t" * len(widths) + " " * spaces + "◦ 전화：  "
    assert (node.find(".//{*}linesegarray") is not None) == kept
    assert bool(result.get("warnings")) == warned


def test_value_uses_all_spaces_when_fullwidth_space_follows(tmp_path):
    # 별지21-2: 탭 뒤 보통 공백 다섯 칸(3000) 다음에 전각 공백이 있다. 값(7200)이 탭 칸(4424)보다 2776 길어
    # 1.5pt 여유(2926)는 안 되지만 넘친 폭은 받으므로, 공백을 모두 지우고 탭 224로 메운다. 전각 공백이 둘을 띄운다.
    path = form(tmp_path, '<hp:p><hp:run charPrIDRef="3"><hp:t>성명：</hp:t></hp:run>'
                '<hp:run charPrIDRef="3"><hp:t><hp:tab width="424"/><hp:tab width="4000"/>     <hp:fwSpace/>◦ 전화：  </hp:t></hp:run>'
                f'{LINE.format(size=40000, more="")}</hp:p>')
    replace_header(path, '<h:fontfaces><h:fontface lang="LATIN"><h:font id="0" face="바탕"/></h:fontface></h:fontfaces>'
                   '<h:charProperties><h:charPr id="3" height="1200"><h:fontRef hangul="0" latin="0"/></h:charPr></h:charProperties>')
    result = server.edit_hwpx(path, [{"id": "s0.p1", "fill": {"성명": "가나다라마바"}}], str(tmp_path / "fw.hwpx"))
    node = decoded(result["path"])
    assert [t.get("width") for t in node.findall(".//{*}tab")] == ["224"]
    assert len(node.findall(".//{*}fwSpace")) == 1
    assert result["changes"][0]["after"] == "성명：가나다라마바\t ◦ 전화：  "
    assert node.find(".//{*}linesegarray") is not None and not result.get("warnings")
