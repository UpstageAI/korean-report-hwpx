"""회의록 입력과 한글 문서 배치."""

from . import blank, report
from ..structure_limits import validate_structure

LABEL = "회의록"
PLACEHOLDER = "○○○"
MEETING_FIELDS = {
    "meeting_name": "회의명", "held_at": "일시", "location": "장소", "author": "작성자",
}
ATTENDEE_FIELDS = {"affiliation": "소속", "position": "직위", "name": "성명"}
AGENDA_FIELDS = {"topic": "안건", "summary": "발언 요지", "resolution": "의결 결과", "remarks": "비고"}
SCHEMA = {
    **{key: f"str ({label})" for key, label in MEETING_FIELDS.items()},
    "attendees": "[{affiliation: str, position: str, name: str}]",
    "agenda": "[{topic: str, summary: str, resolution: str, remarks: str}]",
}
EXAMPLE = {
    "meeting_name": "정기 운영위원회",
    "held_at": "2026. 12. 3. 14:00",
    "location": "본관 회의실",
    "author": "김하늘",
    "attendees": [{"affiliation": "운영위원회", "position": "위원장", "name": "이바다"}],
    "agenda": [{"topic": "다음 회의 일정", "summary": "위원장이 1월 개최를 제안함.",
                "resolution": "원안 가결"}],
}


def _fields(source, keys, path=""):
    result = {}
    for key in keys:
        value = source.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{path}{key}는 문자열이어야 합니다.")
        result[key] = (value or "").strip() or PLACEHOLDER
    return result


def _records(source, key, fields):
    rows = source.get(key)
    if rows is None:
        rows = []
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{key}는 객체 배열이어야 합니다.")
    if len(rows) > 199:
        raise ValueError(f"{key}는 199개까지 입력할 수 있습니다.")
    return [_fields(row, fields, f"{key}[{i}].") for i, row in enumerate(rows or [{}])]


def normalize(source):
    validate_structure(source)
    return {
        **_fields(source, MEETING_FIELDS),
        "attendees": _records(source, "attendees", ATTENDEE_FIELDS),
        "agenda": _records(source, "agenda", AGENDA_FIELDS),
    }


def document(minutes):
    attendees = minutes["attendees"]
    agenda = minutes["agenda"]
    body = [
        {"type": "table", "rows": [
            ["항목", "내용"],
            *[[MEETING_FIELDS[key], minutes[key]] for key in ("meeting_name", "held_at", "location")],
            ["참석자", ", ".join(person["name"] for person in attendees)],
        ]},
        {"type": "h", "text": "발언 요지"},
    ]
    for number, item in enumerate(agenda, 1):
        body.extend([
            {"type": "h", "text": f"{number}. {item['topic']}"},
            {"type": "p", "text": item["summary"]},
        ])
    body.extend([
        {"type": "h", "text": "의결란"},
        {"type": "table", "rows": [
            ["안건", "의결 결과", "비고"],
            *[[item["topic"], item["resolution"], item["remarks"]] for item in agenda],
        ]},
        {"type": "p", "text": f"작성자  {minutes['author']}"},
        {"type": "h", "text": "참석자 서명부"},
        {"type": "table", "rows": [
            [*ATTENDEE_FIELDS.values(), "서명"],
            *[[person[key] for key in ATTENDEE_FIELDS] + [""] for person in attendees],
        ]},
    ])
    return {"title": LABEL, "body": body}


class MinutesComposer(report.ReportComposer):
    def title_box(self, doc):
        return self._simplified_title(doc)

    def table(self, rows, head=None):
        return super().table(rows, head=True)

    def save(self, dst):
        blank.save(dst, self.header, self.section, self.images, self.preview, LABEL)
        return dst



def compose(org, doc, dst, override=None, *, logo_path=None, style="standard"):
    composer = MinutesComposer(org, logo_path=logo_path, style=style)
    composer.override = override or {}
    composer.build(doc, dst)
    return composer
