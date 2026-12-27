"""Read-only checks of the official document format from an HWPX package."""

import re
from dataclasses import dataclass
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .doctypes import OFFICIAL_HWPX_TITLES

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
OPF = "{http://www.idpf.org/2007/opf/}"
SECTION = re.compile(r"Contents/section([0-9]+)\.xml")
ATTACHMENT = re.compile(r"붙임(?=\s|[:：]|$)[:：]?\s*")
ITEM = re.compile(r"([0-9]+)\.\s*")
QUANTITY = re.compile(r".*?[^\s\d]\s*[1-9][0-9]*\s*[^\W\d_]+\.?")
END = re.compile(r"(?:^|\s)끝\.?\s*$")
OPINION = re.compile(r"\(본문\s*내용에 대한 의견 있음\)")  # 본문 끝 표시 다음에 적는 다른 의견의 머리 줄(영 제9조③④)
SPACES = {HP + "tab": "\t", HP + "nbSpace": " ", HP + "fwSpace": "　", HP + "lineBreak": "\n"}


def _text(paragraph):
    parts = []
    for node in paragraph.findall(f"{HP}run/{HP}t"):
        parts.append(node.text or "")
        for child in node:
            parts.extend((SPACES.get(child.tag, ""), child.tail or ""))
    return "".join(parts)


@dataclass
class Paragraph:
    location: str
    element: ET.Element
    text: str
    section: str = ""

    @property
    def tables(self):
        return self.element.findall(f"{HP}run/{HP}tbl")


@dataclass
class Document:
    title: str
    sections: list
    paragraphs: list
    header: ET.Element | None = None


def _load(source, *, with_header=False):
    try:
        with ZipFile(source) as package:
            sections = sorted(
                (info for info in package.infolist() if SECTION.fullmatch(info.filename)),
                key=lambda info: int(SECTION.fullmatch(info.filename)[1]),
            )
            if not sections:
                raise ValueError("HWPX 본문 구역을 찾을 수 없음")
            metadata = [info for info in package.infolist() if info.filename == "Contents/content.hpf"]
            headers = [info for info in package.infolist() if with_header and info.filename == "Contents/header.xml"]
            entries = sections + metadata + headers
            if len(headers) > 1:
                raise ValueError("HWPX 머리말 XML이 중복됨")
            if len({info.filename for info in entries}) != len(entries):
                raise ValueError("HWPX 본문 또는 메타데이터가 중복됨")
            if sum(info.file_size for info in entries) > 32 * 1024 * 1024:
                raise ValueError("검사할 HWPX XML은 합계 32 MiB 이하여야 함")

            def read(info):
                try:
                    data = package.read(info)
                except RuntimeError:  # zipfile raises this for encryption or unavailable compression.
                    raise ValueError("HWPX XML 항목의 압축 또는 암호화를 읽을 수 없음") from None
                return ET.fromstring(data)

            title = (read(metadata[0]).findtext(f"{OPF}metadata/{OPF}title") or "") if metadata else ""
            roots = [(info.filename, read(info)) for info in sections]
            header = read(headers[0]) if headers else None
    except (BadZipFile, ET.ParseError, OSError, NotImplementedError):
        raise ValueError("HWPX 파일 또는 본문 XML을 읽을 수 없음") from None

    paragraphs = [
        Paragraph(f"{name} 문단 {index}", node, _text(node), name)
        for name, root in roots
        for index, node in enumerate(root.findall(HP + "p"), 1)
    ]
    return Document(title.strip(), roots, paragraphs, header)


def _result(number, name, standard, *, measured=None, status="잴 수 없음", location=None, note=None):
    return {
        "번호": number, "규칙": name, "잰 값": measured, "기준값": standard,
        "판정": status, "위치": location, "비고": note,
    }


def check_paper(document):
    standard = "짧은 변 210㎜, 긴 변 297㎜ (각 ±0.5㎜); 가로 방향은 경고"
    readings, invalid, landscape, missing = [], [], [], []
    for name, root in document.sections:
        for index, section in enumerate(root.findall(f"{HP}p/{HP}run/{HP}secPr"), 1):
            location = f"{name} 용지 설정 {index}"
            page = section.find(HP + "pagePr")
            try:
                width, height = (int(page.attrib[key]) * 25.4 / 7200 for key in ("width", "height"))
                if min(width, height) <= 0:
                    raise ValueError
            except (AttributeError, KeyError, ValueError, OverflowError):
                missing.append(location)
                continue
            direction = "가로" if width > height else "세로" if width < height else "정사각형"
            readings.append({"가로㎜": round(width, 2), "세로㎜": round(height, 2), "방향": direction, "위치": location})
            short, long = sorted((width, height))
            if abs(short - 210) > 0.5 or abs(long - 297) > 0.5:
                invalid.append(location)
            elif direction == "가로":
                landscape.append(location)
    status = "틀림" if invalid else "잴 수 없음" if missing or not readings else "맞음"
    notes = []
    if invalid:
        notes.append("A4 치수 허용 오차 초과. 특별한 사유 여부는 입력 누락")
    if landscape:
        notes.append("경고: A4 가로 방향")
    if missing or not readings:
        notes.append("측정 자료 없음: 용지 치수")
    return _result(1, "용지 규격", standard, measured=readings or None, status=status,
                   location=invalid + landscape + missing or [reading["위치"] for reading in readings] or None,
                   note=" / ".join(notes) or None)


def check_form_margins(document):
    return _result(2, "법정 서식 여백", "별표 4 서식 상·좌·우 20㎜, 하 10㎜ (각 ±1㎜, 초과 시 경고)",
                   note="측정 자료 없음: 출력된 서식 경계와 쪽 가장자리 거리")


def check_form_page_labels(document):
    return _result(3, "법정 서식 쪽 구분", "별표 4 복수 쪽 서식의 첫 표 위, 우측 경계에서 5㎜ 이내. 실제 총 쪽수·순번 또는 앞·뒤와 일치",
                   note="측정 자료 없음: 서식의 실제 쪽수와 쪽 구분 표시 좌표")


def check_electronic_page_numbers(document):
    return _result(4, "전자문서 쪽번호", "영 제19조 대상 전자문서의 본문 아래 꼬리말 영역, 쪽 중앙 ±3㎜",
                   note="입력 누락: 영 제19조 적용 여부 / 측정 자료 없음: 출력된 번호 좌표")


def _footer_number_forms(root):
    """한 구역의 꼬리말 문단별 쪽번호 꼴: ("전체-일련", 구분 글자) | ("글자", 적힌 글) | ("그 밖의 자동 번호", 종류)."""
    forms = []
    for footer in root.iter(HP + "footer"):
        if footer.get("applyPageType") not in (None, "BOTH"):
            forms.append(("홀짝 쪽 전용 꼬리말", footer.get("applyPageType")))      # 한쪽에만 있을 수 있어 한 가지로 판정하지 않는다
            continue
        for paragraph in footer.iter(HP + "p"):
            tokens = []                      # 자동 번호 칸과 글자를 적힌 순서대로
            for run in paragraph.findall(HP + "run"):
                for node in run:
                    if node.tag == HP + "ctrl":
                        tokens += [("번호", auto.get("numType") or "") for auto in node.findall(HP + "autoNum")]
                    elif node.tag == HP + "t":
                        tokens.append(("글자", "".join(node.itertext())))
            numbers = [i for i, (kind, _) in enumerate(tokens) if kind == "번호"]
            text = lambda part: "".join(value for kind, value in part if kind == "글자").strip()
            if not numbers:
                if text(tokens):
                    forms.append(("글자", text(tokens)))
            elif [tokens[i][1] for i in numbers] == ["TOTAL_PAGE", "PAGE"] and not text(tokens[:numbers[0]]) and not text(tokens[numbers[1]:]):
                forms.append(("전체-일련", text(tokens[numbers[0]:numbers[1]])))
            else:
                forms.append(("그 밖의 자동 번호", "·".join(tokens[i][1] for i in numbers)))
    return forms


def check_important_page_numbers(document):
    name = "중요 문서 쪽번호"
    standard = "전체 쪽수-일련번호. 실제 총 쪽수와 순번에 정확히 일치"
    by_section = [(where, _footer_number_forms(root),
                   any(control.get("pos") not in (None, "", "NONE") for control in root.iter(HP + "pageNum")))
                  for where, root in document.sections]
    forms = [form for _, section_forms, _ in by_section for form in section_forms]
    total = [form for form in forms if form[0] == "전체-일련"]
    serial = any(positioned for _, _, positioned in by_section)
    if total:
        separators = sorted({separator for _, separator in total})
        locations = [where for where, section_forms, _ in by_section if section_forms]
        if separators != ["-"]:
            return _result(5, name, standard, measured={"꼴": "전체 쪽수-일련번호", "구분 글자": separators, "자동 번호": True},
                           status="틀림", location=locations, note="전체 쪽수와 일련번호는 붙임표(-)로 잇는다(시행규칙 제18조제1호)")
        # 모든 구역이 같은 꼴이고 다른 쪽번호가 섞이지 않았을 때만 맞음.
        if len(total) == len(forms) and not serial and all(section_forms for _, section_forms, _ in by_section):
            return _result(5, name, standard, measured={"꼴": "전체 쪽수-일련번호", "구분 글자": separators, "자동 번호": True},
                           status="맞음", location=locations, note="전체 쪽수와 쪽 번호가 자동 번호 칸이라 실제 쪽수·순번과 일치")
        return _result(5, name, standard, measured={"꼴": "전체 쪽수-일련번호와 다른 쪽번호가 섞임"}, location=locations,
                       note="측정 자료 없음: 구역·꼬리말마다 쪽번호 꼴이 달라 한 가지로 판정할 수 없음")
    typed = [text for kind, text in forms if kind == "글자" and re.fullmatch(r"\d+\s*-\s*\d+", text)]
    if typed:
        return _result(5, name, standard, measured={"꼴": "글자로 적은 번호", "적힌 값": typed},
                       note="측정 자료 없음: 자동 번호가 아니라 실제 총 쪽수·순번과 대조할 수 없음")
    if serial and not forms:
        return _result(5, name, standard, measured={"꼴": "일련번호"},
                       note="입력 누락: 중요 문서 해당 여부 — 중요 문서라면 전체 쪽수-일련번호로 표시(시행규칙 제18조제1호)")
    return _result(5, name, standard,
                   note="입력 누락: 중요 문서 해당 여부와 붙임 산입 기준 / 측정 자료 없음: 실제 쪽수와 하단 번호")


def check_certificate_number(document):
    return _result(6, "증명발급 번호", "본문 아래 왼쪽 기준선에서 10㎜ 이내. 하이픈으로 구분된 네 부분, 둘째 부분에 /",
                   note="초안은 해당 없음 / 입력 누락: 증명발급 단계 / 측정 자료 없음: 발급번호 좌표")


def _official_body(document):
    # The generator identifies its forms in content.hpf. For other files,
    # require a recognizable recipient, title and closing block.
    paragraphs = document.paragraphs
    recipient = title = None
    for index, paragraph in enumerate(paragraphs):
        if recipient is None and re.match(r"수\s*신(?:\s|[:：]|$)", paragraph.text.strip()):
            recipient = index
        elif recipient is not None and re.match(r"제\s*목(?:\s|[:：]|$)", paragraph.text.strip()):
            title = index
            break
    if title is None:
        return None
    for index in range(len(paragraphs) - 1, title, -1):
        paragraph = paragraphs[index]
        lines = [_text(node).strip() for table in paragraph.tables for node in table.iter(HP + "p")]
        if document.title not in OFFICIAL_HWPX_TITLES:
            if not any(re.match(r"(?:전화번호|공개\s*구분)(?:\s|[:：]|$)", line) for line in lines):
                continue
        if any(re.match(r"시행(?:\s|[:：]|$)", line) for line in lines):
            body = paragraphs[title + 1:index]
            # "끝" 표시 뒤에 오는 다른 의견은 본문·붙임·끝 표시 점검에서 뺀다(끝 표시 앞의 같은 글은 본문이다).
            for i, paragraph in enumerate(body):
                if i and OPINION.fullmatch(paragraph.text.strip()) and any(
                        END.search(line) or "이하 빈칸" in line for p in body[:i] for line in p.text.split("\n")):
                    return body[:i]
            return body
    return None


def _attachment_start(body):
    return next(
        ((index, line_index) for index, p in enumerate(body)
         for line_index, line in enumerate(p.text.split("\n")) if ATTACHMENT.match(line.lstrip())),
        None,
    )


def _has_content(paragraph):
    return bool(paragraph.text.strip() or any(
        paragraph.element.find(f"{HP}run/{HP}{tag}") is not None
        for tag in ("tbl", "pic", "rect", "container", "ole")
    ))


def _attachment_rows(body, start, start_line):
    rows = []
    for index, paragraph in enumerate(body[start:], start):
        lines = paragraph.text.split("\n")
        if index == start:
            lines = lines[start_line:]
            lines[0] = ATTACHMENT.sub("", lines[0].lstrip(), count=1)
        rows.extend((paragraph.location, text) for text in lines)
    while rows and not rows[-1][1].strip():
        rows.pop()
    if rows and END.fullmatch(rows[-1][1].strip()):
        rows.pop()
    return rows


def check_attachments(document):
    name = "붙임 표기"
    standard = "본문 바로 다음 줄에 붙임·명칭·수량. 두 개 이상은 1.·2. 순서. 빈 줄 0개"
    body = _official_body(document)
    if body is None:
        return _result(7, name, standard, note="입력 누락: 별지 제1호 적용 또는 본문 경계 확인 불가")
    attachment = _attachment_start(body)
    if attachment is None:
        return _result(7, name, standard, note="입력 누락: 붙임 유무를 확인할 수 없음")
    start, start_line = attachment
    location = body[start].location
    previous = start - 1
    if start_line:
        preceding_text = "\n".join(body[start].text.split("\n")[:start_line])
        if preceding_text.strip():
            previous = start
    if previous != start:
        while previous >= 0 and not _has_content(body[previous]):
            previous -= 1
        preceding_text = body[previous].text if previous >= 0 else ""
        if start_line:
            preceding_text += "\n" * start_line
    rows = _attachment_rows(body, start, start_line)
    measurements = {"사이 빈 문단": max(0, start - previous - 1), "붙임 줄 수": len(rows), "번호": []}
    errors = []
    if previous < 0:
        errors.append("붙임 앞 본문 누락")
    else:
        measurements["사이 빈 줄"] = re.search(r"(?:\n[^\S\n]*)*\Z", preceding_text)[0].count("\n")
    if measurements["사이 빈 문단"] or measurements.get("사이 빈 줄"):
        errors.append("본문과 붙임 사이에 빈 문단 또는 빈 줄")
    if not rows:
        errors.append("붙임 명칭·수량 누락")
    for number, (row_location, text) in enumerate(rows, 1):
        text = END.sub("", text).strip()
        marker = ITEM.match(text)
        if marker:
            measurements["번호"].append(marker[1])
            text = text[marker.end():]
        if (len(rows) > 1 or marker) and (not marker or marker[1] != str(number)):
            errors.append(f"{row_location}: 붙임 번호 순서 불일치")
        if not QUANTITY.fullmatch(text):
            errors.append(f"{row_location}: 붙임 명칭·수량 표기 확인 필요")
    if not errors and any("\n" in p.text for p in body[max(previous, 0):]):
        return _result(7, name, standard, measured=measurements, location=location,
                       note="측정 자료 없음: 문단 안 줄바꿈이 포함된 출력 줄 순서")
    return _result(7, name, standard, measured=measurements, location=location,
                   status="틀림" if errors else "맞음", note=" / ".join(errors) or None)


def _table_end(table):
    cells = {}
    for cell in table.findall(f"{HP}tr/{HP}tc"):
        address = cell.find(HP + "cellAddr")
        if address is None:
            return None
        try:
            position = int(address.attrib["rowAddr"]), int(address.attrib["colAddr"])
        except (KeyError, ValueError):
            return None
        if position in cells or min(position) < 0:
            return None
        paragraphs = cell.findall(f"{HP}subList/{HP}p")
        if any(Paragraph("", p, "").tables or p.find(f"{HP}run/{HP}pic") is not None for p in paragraphs):
            return None
        cells[position] = "\n".join(_text(p) for p in paragraphs).strip()
    positions = sorted(cells)
    written = [i for i, pos in enumerate(positions) if cells[pos] and cells[pos] != "이하 빈칸"]
    if not written or written[-1] == len(positions) - 1:
        return None
    next_position = positions[written[-1] + 1]
    return next_position, cells[next_position] == "이하 빈칸"


def check_end_marker(document):
    name = "끝과 이하 빈칸"
    standard = "본문 또는 마지막 붙임 뒤 한 글자 폭(±0.3자) 띄워 끝. 일부 작성한 마지막 표는 다음 칸에 이하 빈칸"
    body = _official_body(document)
    if body is None:
        return _result(8, name, standard, note="입력 누락: 별지 제1호 적용 또는 본문 경계 확인 불가")
    content = [p for p in body if _has_content(p)]
    if not content:
        return _result(8, name, standard, note="측정 자료 없음: 본문")
    last = content[-1]
    has_end = bool(END.search(last.text))
    before_end = content[:-1] if END.fullmatch(last.text.strip()) else content
    if before_end and len(before_end[-1].tables) == 1 and not before_end[-1].text.strip() and _attachment_start(body) is None:
        table = before_end[-1]
        result = _table_end(table.tables[0])
        if result is not None:
            (row, col), valid = result
            return _result(8, name, standard, measured={"다음 칸에 이하 빈칸": valid},
                           status="맞음" if valid else "틀림", location=f"{table.location} 표 {row + 1}행 {col + 1}열")
    if last.text.strip() and not has_end and not last.tables:
        return _result(8, name, standard, measured={"말미 끝 표시": False}, status="틀림", location=last.location)
    return _result(8, name, standard, measured={"말미 끝 표시": has_end}, location=last.location,
                   note="측정 자료 없음: 출력된 글자 폭·간격·줄 위치와 기준선")


SEAL_OMISSION = ("관인생략", "서명생략")


def _deep_text(cell):
    return "".join(_text(p) for p in cell.iter(HP + "p")).strip()


def _cell_place(cell):
    """칸의 (열, 첫 행, 끝 행 다음) — 주소가 없으면 None."""
    address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
    column, row = (_integer(address.get(key)) for key in ("colAddr", "rowAddr")) if address is not None else (None, None)
    if column is None or row is None:
        return None
    return column, row, row + max(1, (_integer(span.get("rowSpan")) if span is not None else None) or 1)


def _seal_omission_marks(document):
    """관인생략·서명생략 표시 칸: (표시, 가로㎜, 세로㎜, 왼쪽에 발신 명의 글이 있는지, 위치). 본문 안의 표는 보지 않는다."""
    to_mm = lambda value: None if value is None else round(value * 25.4 / 7200, 2)
    body = {id(paragraph) for paragraph in _official_body(document) or []}
    marks = {}
    for paragraph in document.paragraphs:
        if id(paragraph) in body:
            continue
        for table in paragraph.element.iter(HP + "tbl"):
            rows = [row.findall(HP + "tc") for row in table.findall(HP + "tr")]
            for cells in rows:
                for index, cell in enumerate(cells):
                    text = _deep_text(cell)
                    if text not in SEAL_OMISSION:
                        continue
                    # 상자는 표시 글자만 든 가장 안쪽 칸이다(바깥 칸 안에 작은 표로 든 경우 포함).
                    box = [c for c in cell.iter(HP + "tc") if _deep_text(c) == text][-1]
                    size = box.find(HP + "cellSz")
                    width, height = (_integer(size.get(key)) if size is not None else None for key in ("width", "height"))
                    place = _cell_place(cell)
                    # 같은 줄의 앞 칸, 또는 세로로 합쳐져 이 칸과 같은 줄에 걸친 왼쪽 칸에 글이 있어야 발신 명의의 오른쪽이다.
                    left = any(_deep_text(c) for c in cells[:index]) or (place is not None and any(
                        _deep_text(c) and (other := _cell_place(c)) is not None
                        and other[0] < place[0] and other[1] < place[2] and place[1] < other[2]
                        for row in rows if row is not cells for c in row))
                    previous = marks.get(id(box))
                    marks[id(box)] = (text, to_mm(width), to_mm(height), left or bool(previous and previous[3]), paragraph.location)
    return list(marks.values())


def check_seal(document):
    name = "관인 위치"
    marks = _seal_omission_marks(document)
    if marks:
        # 관인생략·서명생략 표시(시행규칙 제11조④·별표 1): 관인을 찍지 않으므로 표시의 크기와 자리를 잰다.
        standard = "관인생략·서명생략 표시는 발신 명의 오른쪽, 가로 30㎜·세로 10㎜(각 ±0.5㎜), 한 곳"
        readings = [{"표시": text, "가로㎜": width, "세로㎜": height, "발신 명의 오른쪽": right, "위치": where}
                    for text, width, height, right, where in marks]
        checks = [len(marks) == 1]
        for _, width, height, right, _ in marks:
            checks += [None if width is None else abs(width - 30) <= 0.5, None if height is None else abs(height - 10) <= 0.5, right]
        return _result(9, name, standard, measured=readings, status=_verdict(checks), location=[r["위치"] for r in readings],
                       note=None if _verdict(checks) == "맞음" else "표시의 수·크기·자리 확인 필요(시행규칙 제11조④·별표 1)")
    return _result(9, name, "발신명의 마지막 글자와 인영 중심 2㎜ 이내 또는 글자 중심이 인영 안. 민원서류 직인은 오른쪽 허용",
                   note="초안은 해당 없음 / 입력 누락: 발신 단계와 날인 여부 / 측정 자료 없음: 인영·글자 좌표")


# 연구관리규정 별지 제5호, 나.(1)(라)·(아). 판본은 국가법령정보센터 첨부 식별자.
# https://www.law.go.kr/LSW/flDownload.do?bylClsCd=200203&flSeq=140076265
RESEARCH_REPORT = ("화학물질안전원", "연구과제 보고서", "140076265")
# 표준 의결서 작성 매뉴얼, 인쇄면 64~65쪽. 판본은 표지의 발간등록번호.
# https://www.acrc.go.kr/boardDownload.es?bid=23&list_no=11245&seq=1#page=65
STANDARD_DECISION = ("국민권익위원회", "표준 의결서", "11-1140100-000055-01")


def _integer(value):
    if value is not None and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    return None


def _verdict(checks):
    if False in checks:
        return "틀림"
    return "맞음" if checks and None not in checks else "잴 수 없음"


def _measured_row(number, name, standard, readings, fallback, note=None):
    # Keep each measurement tied to its paragraph even when a rule has several failures.
    problems = [r["위치"] for r in readings if r["판정"] != "맞음"]
    statuses = {r["판정"] for r in readings}
    status = "틀림" if "틀림" in statuses else "맞음" if statuses == {"맞음"} else "잴 수 없음"
    return _result(number, name, standard, measured=readings or None, status=status,
                   location=problems or [r["위치"] for r in readings] or fallback, note=note)


class _TextProperties:
    def __init__(self, header):
        def properties(group, tag):
            if header is None:
                return
            for element in header.iterfind(f"{HH}refList/{HH}{group}/{HH}{tag}"):
                if "id" in element.attrib:
                    yield element

        self.heights = {e.attrib["id"]: _integer(e.get("height")) for e in properties("charProperties", "charPr")}
        self.spacings = {}
        for para in properties("paraProperties", "paraPr"):
            # Producers can write both a compatibility case and a fallback.
            settings = {(e.get("type"), _integer(e.get("value"))) for e in para.iter(HH + "lineSpacing")}
            if len(settings) == 1:
                self.spacings[para.attrib["id"]] = settings.pop()

    def sizes(self, paragraph):
        sizes = {}
        for run in paragraph.element.findall(HP + "run"):
            if not any("".join(t.itertext()).strip() for t in run.findall(HP + "t")):
                continue
            height = self.heights.get(run.get("charPrIDRef"))
            size = height / 100 if height else None
            sizes[size] = None
        return list(sizes)

    def spacing(self, paragraph):
        return self.spacings.get(paragraph.element.get("paraPrIDRef"), (None, None))


def _text_rules(props, paragraphs, label, size, line, number, fallback):
    sizes, spacings = [], []
    for p in paragraphs:
        values = props.sizes(p)
        sizes.append({"위치": p.location, "글자 크기(pt)": values,
                      "판정": _verdict([None if v is None else v == size for v in values])})
        if line is not None:
            kind, value = props.spacing(p)
            valid = None if kind is None or value is None else (kind, value) == ("PERCENT", line)
            spacings.append({"위치": p.location, "행간 종류": kind, "값": value, "판정": _verdict([valid])})
    note = "대상 단락 또는 참조한 글자·문단 설정을 확인할 수 없음"
    rows = [_measured_row(number, label + " 글자 크기", f"{size}pt", sizes, fallback)]
    if line is not None:
        rows.append(_measured_row(number + 1, label + " 행간", f"{line}%", spacings, fallback))
    for row in rows:
        if row["판정"] == "잴 수 없음":
            row["비고"] = note
    return rows


def _compact(text):
    return "".join(text.split())


def _unique_heading(paragraphs, pattern):
    matches = [i for i, p in enumerate(paragraphs) if re.fullmatch(pattern, _compact(p.text))]
    return matches[0] if len(matches) == 1 else None


def _boundary_start(paragraphs, index, *, lower_bound=0):
    """Include control-only paragraphs opening the same section/page as the heading."""
    while index > lower_bound:
        current, previous = paragraphs[index], paragraphs[index - 1]
        if (current.section != previous.section or current.element.get("pageBreak", "").strip() in {"1", "true"}
                or _has_content(previous)):
            break
        index -= 1
    return index


def _numbering_row(document, number, label, heading, next_heading, formats):
    paragraphs = document.paragraphs
    numerals = "아라비아 숫자" if "DIGIT" in formats else "로마자"
    standard = f"{numerals}, 구간 시작에서 새 번호, 하단 중앙"
    note = "XML 설정값. 실제 쪽 경계·번호·배치는 렌더 확인 필요"
    if heading is None or next_heading is None or heading >= next_heading:
        return _result(number, label + " 쪽번호", standard, location=label,
                       note="요약문·서론 경계를 특정할 수 없음 / " + note)

    start = _boundary_start(paragraphs, heading)
    end = next_heading
    if next_heading < len(paragraphs):
        # Controls for the next heading can never take the current heading out of its range.
        end = _boundary_start(paragraphs, next_heading, lower_bound=heading + 1)
    fmt = position = number_location = None
    restart = 0  # zero continues the numbering, None means the XML value is unreadable
    start_location = None
    hidden = False
    readings = []
    for i in range(end):
        p = paragraphs[i]
        if i == start == 0:
            begin = document.header.find(HH + "beginNum") if document.header is not None else None
            restart = _integer(begin.get("page")) if begin is not None else None
            start_location = "Contents/header.xml" if begin is not None else None
        if (i == start and i > 0) or i > heading:
            restart = 0
            start_location = None
            hidden = False
        changed = False
        for run in p.element.findall(HP + "run"):
            for s in run.findall(f"{HP}secPr/{HP}startNum"):
                value = _integer(s.get("page"))
                if value == 0 and start_location is None:
                    start_location = p.location
                if value != 0:
                    restart = value
                    start_location = p.location
                    changed = True
            for visibility in run.findall(f"{HP}secPr/{HP}visibility"):
                hidden = visibility.get("hideFirstPageNum", "").strip(" \t\r\n") in {"1", "true"}
                changed |= hidden
            for control in run.findall(f"{HP}ctrl/*"):
                if control.tag == HP + "pageNum":
                    fmt, position = control.get("formatType"), control.get("pos")
                    number_location = p.location
                    changed = True
                elif control.tag == HP + "newNum" and control.get("numType") == "PAGE":
                    restart = _integer(control.get("num"))
                    start_location = p.location
                    changed = True
                elif control.tag == HP + "pageHiding" and control.get("hidePageNum", "").strip(" \t\r\n") in {"1", "true"}:
                    hidden = changed = True

        if i == heading or (i > heading and changed):
            checks = [fmt in formats if fmt else None,
                      position == "BOTTOM_CENTER" if position else None, not hidden]
            if i == heading:
                checks.append(restart > 0 if restart is not None else None)
            else:
                checks.append(restart == 0 if restart is not None else None)
            readings.append({"위치": p.location, "종류": fmt, "배치": position, "새 번호": restart,
                             "번호 설정 위치": number_location, "시작값 설정 위치": start_location,
                             "번호 숨김": hidden, "판정": _verdict(checks)})
    return _measured_row(number, label + " 쪽번호", standard, readings, label, note)


def _research_rules(document):
    paragraphs = document.paragraphs
    summary = _unique_heading(paragraphs, r"요약(?:문)?")
    intro = _unique_heading(paragraphs, r"(?:[ⅠI]\.?)?서론")
    body = []
    if intro is not None:
        for p in paragraphs[intro + 1:]:
            title = _compact(p.text)
            if re.fullmatch(r"(?:[ⅤVⅠI]+\.?)?부록(?:\d+)?", title):
                break
            if title and not re.fullmatch(r"(?:[Ⅰ-ⅤIV]+\.?)?(?:연구내용및방법|연구결과(?:및고찰)?|고찰|결론|참고문헌)", title):
                body.append(p)
    rows = _text_rules(_TextProperties(document.header), body, "연구과제 본문", 10.5, 180, 10,
                       paragraphs[intro].location if intro is not None else "서론")
    rows.append(_numbering_row(document, 12, "요약문부터 서론 전", summary, intro, {"ROMAN_SMALL", "ROMAN_CAPITAL"}))
    intro_end = None if summary is not None and intro is not None and summary > intro else len(paragraphs)
    rows.append(_numbering_row(document, 13, "서론부터 끝", intro, intro_end, {"DIGIT"}))
    return rows


def _decision_rules(document):
    titles, body = [], []
    section = None
    for p in document.paragraphs:
        text = p.text.strip()
        if "\n" not in text and re.search(r"(?:^|\s)관\s*련\s*법\s*령$", text):
            titles.append(p)
            section = p.section
        elif (re.match(r"^[\[(]?(?:별지|붙임|별첨|부록|첨부)(?:$|[\s\d.)\]])", text)
              or re.fullmatch(r"(?:\d+\.)?(?:주문|이유|결론|신청취지|신청원인|피신청인의주장|사실관계|판단|참고사항)",
                              _compact(text))):
            section = None
        elif section is not None and text:
            if section != p.section:
                # Continue into another HWPX section only with a recognizable legal provision.
                section = p.section if re.match(r"(?:제\s*\d+\s*조|[①-⑳]|[〈<「])", text) else None
            if section is not None:
                body.append(p)
    props = _TextProperties(document.header)
    fallback = [p.location for p in titles] or "관련법령란"
    return (_text_rules(props, titles, "관련법령 제목", 16, None, 10, fallback)
            + _text_rules(props, body, "관련법령 본문", 12, 160, 11, fallback))


def check_format(source, *, agency=None, doc_type=None, edition=None):
    """Check the common rules, adding XML checks for an explicitly selected edition.

    (agency, doc_type, edition) must match RESEARCH_REPORT or STANDARD_DECISION.
    """
    profile = (agency, doc_type, edition)
    document = _load(source, with_header=profile in (RESEARCH_REPORT, STANDARD_DECISION))
    rules = (
        check_paper, check_form_margins, check_form_page_labels,
        check_electronic_page_numbers, check_important_page_numbers, check_certificate_number,
        check_attachments, check_end_marker, check_seal,
    )
    rows = [rule(document) for rule in rules]
    if profile == RESEARCH_REPORT:
        rows.extend(_research_rules(document))
    elif profile == STANDARD_DECISION:
        rows.extend(_decision_rules(document))
    return {"규칙별 결과": rows, "틀린 규칙 수": sum(row["판정"] == "틀림" for row in rows)}
