"""불복 이유서의 실무 관행 구조를 기존 기안문 본문 블록으로 옮긴다."""

import re
from copy import deepcopy

from .report import UnnumberedText

PRECEDENT_TYPES = ("판례", "예규", "심판례", "심사례")

SCHEMA = {
    "grounds": [{"law": "법령명", "article": "조문", "summary": "요지"}],
    "arguments": ["청구인 주장 문단"],
    "precedents": [{"type": " | ".join(PRECEDENT_TYPES), "number": "사건·문서 번호", "date": "날짜",
                    "summary": "사례 요지", "relation": "우리 사건과의 관계"}],
    "rebuttal": "처분청 의견에 대한 반론(선택)",
    "issues": "쟁점", "conclusion": "결론",
}


def records(value, key, columns):
    if not isinstance(value, list):
        raise ValueError(f"{key}는 객체 배열이어야 합니다.")
    for i, item in enumerate(value):
        if key == "precedents" and isinstance(item, dict) and item.get("type", "") not in ("", *PRECEDENT_TYPES):
            raise ValueError(f"precedents[{i}].type은 {', '.join(PRECEDENT_TYPES)} 중에서 선택하세요.")
        if (not isinstance(item, dict) or not item or item.keys() - columns.keys()
                or not all(isinstance(v, str) for v in item.values())):
            raise ValueError(f"{key} 항목은 {', '.join(columns)} 칸에 문자열을 입력하세요.")
    return deepcopy(value)


def normalize(key, value):
    if key in ("grounds", "precedents"):
        return records(value, key, SCHEMA[key][0])
    if key == "arguments":
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError("arguments는 주장 문단의 문자열 배열이어야 합니다.")
        return list(value)
    if not isinstance(value, str):
        raise ValueError(f"{key}는 문자열로 입력하세요.")
    return value


def _has_text(value):
    if isinstance(value, list):
        return any(_has_text(item) for item in value)
    if isinstance(value, dict):
        return any(text.strip() for text in value.values())
    return bool(value and value.strip())


def structured(doc):
    return any(_has_text(doc.get(key)) for key in SCHEMA)


def warnings(doc):
    if SCHEMA.keys().isdisjoint(doc):
        return []
    messages = {
        "grounds": "근거 법령(grounds)을 입력해 주세요.",
        "arguments": "청구인 주장(arguments)을 입력해 주세요.",
    }
    return [message for key, message in messages.items() if not _has_text(doc.get(key))]


def with_unit(value, unit):
    """숫자만 주어진 칸에 단위를 붙이고, 뒤따르는 '(예시)' 등 원고의 주석은 보존한다."""
    return re.sub(r"^([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)(?=\s*(?:\(|$))", r"\g<1>" + unit, value)


def _disposition_lines(doc, fields):
    disposition = doc.get("disposition", {})
    pre_assessment = "claim_amount" in fields
    separate_notified = "notified_amount" in fields
    authority_label = "처분청"
    if pre_assessment:
        authority_label = "통지기관" if separate_notified else "통지관서"
    lines = []

    def add(label, value):
        if value:
            lines.append(f"{label}: {value}")

    add(authority_label, doc.get("authority"))
    add("통지를 받은 날" if pre_assessment else "처분통지를 받은 날", doc.get("notice_date"))
    period = disposition.get("period", "")
    amount = with_unit(disposition.get("amount", ""), "원")
    # 국세 과세전적부심사의 세액 칸 자체가 통지세액이다. 지방세 서식에는 두 칸이 따로 있다.
    amount_is_notice = pre_assessment and not separate_notified
    parts = [with_unit(disposition.get("year", ""), "년도"), disposition.get("month"),
             "" if pre_assessment else with_unit(period, "기분"), disposition.get("tax"),
             "" if amount_is_notice else amount]
    details = " ".join(filter(None, parts))
    add("통지 내용" if pre_assessment else "처분 내용",
        " — ".join(filter(None, (details, disposition.get("text")))))
    if pre_assessment:
        add("과세기간", period)
        add("통지세액", amount if amount_is_notice else with_unit(doc.get("notified_amount", ""), "원"))
        add("청구세액", with_unit(doc.get("claim_amount", ""), "원"))
    return lines


def _precedent_blocks(precedents, display_date):
    for item in precedents:
        citation = " ".join(filter(None, (item.get("type"), item.get("number", "").strip())))
        date = item.get("date", "")
        if date.strip():
            citation += f"({display_date(date)})"
        text = " — ".join(filter(None, (citation, item.get("summary", "").strip())))
        if text:
            yield {"type": "l3", "text": UnnumberedText(text)}
        relation = item.get("relation", "").strip()
        if relation:
            yield {"type": "l4" if text else "l3", "text": f"우리 사건과의 관계: {relation}"}


def blocks(doc, fields, display_date):
    def section(level, heading, children):
        return [{"type": level, "text": heading}, *children] if children else []

    def paragraphs(lines):
        return [{"type": "p", "text": line} for line in lines if line and line.strip()]

    def items(lines):
        return [{"type": "l3", "text": UnnumberedText(line)} for line in lines if line and line.strip()]

    grounds = []
    for ground in doc.get("grounds", []):
        citation = " ".join(filter(None, (ground.get("law", "").strip(), ground.get("article", "").strip())))
        grounds.append(" — ".join(filter(None, (citation, ground.get("summary", "").strip()))))
    reasons = [
        *section("l2", "관련 법령", items(grounds)),
        *section("l2", "청구인 주장", items(doc.get("arguments", []))),
        *section("l2", "관련 사례", list(_precedent_blocks(doc.get("precedents", []), display_date))),
        *section("l2", "처분청 의견에 대한 반론", items([doc.get("rebuttal")])),
    ]
    return [
        *section("l1", "청구 취지", paragraphs([doc.get("reason")])),
        *section("l1", "처분 개요", paragraphs(_disposition_lines(doc, fields))),
        *section("l1", "쟁점", paragraphs([doc.get("issues")])),
        *section("l1", "청구 이유", reasons),
        *section("l1", "결론", paragraphs([doc.get("conclusion")])),
        *doc.get("body", []),
    ]
