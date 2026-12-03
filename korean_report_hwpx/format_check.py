"""Read-only checks of the official document format from an HWPX package."""

import re
from dataclasses import dataclass
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
OPF = "{http://www.idpf.org/2007/opf/}"
SECTION = re.compile(r"Contents/section([0-9]+)\.xml")
ATTACHMENT = re.compile(r"붙임(?=\s|[:：]|$)[:：]?\s*")
ITEM = re.compile(r"([0-9]+)\.\s*")
QUANTITY = re.compile(r".*?[^\s\d]\s*[1-9][0-9]*\s*[^\W\d_]+\.?")
END = re.compile(r"(?:^|\s)끝\.?\s*$")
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

    @property
    def tables(self):
        return self.element.findall(f"{HP}run/{HP}tbl")


@dataclass
class Document:
    title: str
    sections: list
    paragraphs: list


def _load(source):
    try:
        with ZipFile(source) as package:
            sections = sorted(
                (info for info in package.infolist() if SECTION.fullmatch(info.filename)),
                key=lambda info: int(SECTION.fullmatch(info.filename)[1]),
            )
            if not sections:
                raise ValueError("HWPX 본문 구역을 찾을 수 없음")
            metadata = [info for info in package.infolist() if info.filename == "Contents/content.hpf"]
            entries = sections + metadata
            if len({info.filename for info in entries}) != len(entries):
                raise ValueError("HWPX 본문 또는 메타데이터가 중복됨")
            if sum(info.file_size for info in entries) > 32 * 1024 * 1024:
                raise ValueError("검사할 HWPX XML은 합계 32 MiB 이하여야 함")

            def read(info):
                return ET.fromstring(package.read(info))

            title = (read(metadata[0]).findtext(f"{OPF}metadata/{OPF}title") or "") if metadata else ""
            roots = [(info.filename, read(info)) for info in sections]
    except (BadZipFile, ET.ParseError, OSError, RuntimeError, NotImplementedError):
        raise ValueError("HWPX 파일 또는 본문 XML을 읽을 수 없음") from None

    paragraphs = [
        Paragraph(f"{name} 문단 {index}", node, _text(node))
        for name, root in roots
        for index, node in enumerate(root.findall(HP + "p"), 1)
    ]
    return Document(title.strip(), roots, paragraphs)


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


def check_important_page_numbers(document):
    return _result(5, "중요 문서 쪽번호", "전체 쪽수-일련번호. 실제 총 쪽수와 순번에 정확히 일치",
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
        if document.title not in {"기안문", "시행문", "민원 회신문"}:
            if not any(re.match(r"(?:전화번호|공개\s*구분)(?:\s|[:：]|$)", line) for line in lines):
                continue
        if any(re.match(r"시행(?:\s|[:：]|$)", line) for line in lines):
            return paragraphs[title + 1:index]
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


def check_seal(document):
    return _result(9, "관인 위치", "발신명의 마지막 글자와 인영 중심 2㎜ 이내 또는 글자 중심이 인영 안. 민원서류 직인은 오른쪽 허용",
                   note="초안은 해당 없음 / 입력 누락: 발신 단계와 날인 여부 / 측정 자료 없음: 인영·글자 좌표")


def check_format(source):
    """Return the nine rule rows and the number of failed rules."""
    document = _load(source)
    rules = (
        check_paper, check_form_margins, check_form_page_labels,
        check_electronic_page_numbers, check_important_page_numbers, check_certificate_number,
        check_attachments, check_end_marker, check_seal,
    )
    rows = [rule(document) for rule in rules]
    return {"규칙별 결과": rows, "틀린 규칙 수": sum(row["판정"] == "틀림" for row in rows)}
