"""별지 제36호의2의 반복 행. 한 장 분량씩 같은 원문 머리와 안내를 붙인다."""

import re
from copy import deepcopy

from . import fit, xml
from .appeal_reason import records

COLUMNS = {"number": "번호(생략하면 자동)", "name": "명칭", "date": "작성일", "author": "작성자", "purpose": "입증취지"}


def normalize(value):
    if not isinstance(value, list):
        raise ValueError("evidence는 증거 이름 또는 증거 객체의 배열이어야 합니다.")
    result = []
    for item in value:
        if isinstance(item, str):
            name = item.strip()
            if name:
                result.append(name)
        else:
            row, = records([item], "evidence", COLUMNS)
            if not row.get("name", "").strip():
                raise ValueError("evidence.name에 증거의 명칭을 입력하세요.")
            result.append(row)
    return result


def items(doc):
    prefix = doc.get("submitter", "청구인")
    index = 1
    for item in doc.get("evidence", []):
        row = {"name": item} if isinstance(item, str) else dict(item)
        if not row.get("number", "").strip():
            row["number"] = f"{prefix} 제{index}호증"
            index += 1
        else:
            explicit = re.fullmatch(re.escape(prefix) + r"\s*제(\d{1,9})호증", row["number"])
            if explicit:
                index = int(explicit[1]) + 1
        yield row


def pages(doc, form, display_date):
    template, = form["pages"]
    grid = form["evidence_grid"]
    start, end = grid["first_row"], grid["end_row"]
    page = deepcopy(template)
    cursor = start
    for item in items(doc):
        wrapped = []
        for field, cell in zip(grid["columns"], template["rows"][start]["cells"]):
            col = cell["col"]
            width = sum(template["columns"][col:col + cell.get("colspan", 1)])
            inner = round((width - 6) * xml.PT)
            value = item.get(field, "")
            if field == "date" and value:
                value = display_date(value)
            wrapped.append([line for para in value.splitlines()
                            for line in (fit.wrap(para, 9, 0, inner, inner, ratio=80) or [""])])
        # 원문 행 아래선 2pt를 남기고 긴 항목은 필요한 만큼 이어 쓴다.
        for offset in range(max(1, max(map(len, wrapped)))):
            if cursor == end:
                yield page
                page, cursor = deepcopy(template), start
            for col, lines in enumerate(wrapped):
                cell = page["rows"][cursor]["cells"][col]
                if offset and cursor > start:
                    cell["edges"].pop("top", None)
                    page["rows"][cursor - 1]["cells"][col]["edges"].pop("bottom", None)
                if offset < len(lines):
                    cell["lines"] = [{"y": 5, "pt": 9, "runs": [{"x": 3, "text": lines[offset]}]}]
            cursor += 1
    yield page
