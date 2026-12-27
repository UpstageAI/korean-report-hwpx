"""등록된 안내 조각과 예시를 도구 응답으로 조립한다."""
from copy import deepcopy

from . import doctypes, letter_forms
from .doctypes import SCHEMA as SCHEMA
from .engine import compose as C
from .guide_content import (  # noqa: F401 — 기존 안내 원문의 import 경로
    ANNEX4_EXAMPLE, ANNEX4_GUIDE, ANNEX4_SCHEMA, BLANKS_GUIDANCE, BUILD_FILES, CHOOSE, COMMON_RULES, EXAMPLE_REPORT,
    FILE_TOOLS, MARKDOWN_OUTPUT, POLISH_OPTION,
    OFFICIAL_COMMON, OFFICIAL_EXAMPLE, OFFICIAL_RULES, OFFICIAL_SCHEMA, ONE_PAGE_RULES, PRESS_GUIDE,
    PRESS_RULES, REPORT_RULES, SIMPLIFIED_RULES, _style,
)


@letter_forms.snapshot
def guide_text(doc_type="report", ministry=None, style="standard"):
    spec = doctypes.get(doc_type)
    guide = spec.guide
    parts = [*guide.intro, *guide.sections]
    if guide.aggregate:
        members = sorted(doctypes.BUILTINS.values(), key=lambda spec: spec.guide.auto_text)
        for member in members:
            if member.guide.auto_text:
                parts.extend(member.guide.sections)
        parts.append(doctypes.auto_form_list())
        parts.append(FILE_TOOLS)
    if guide.common_ending:
        if ministry and ministry in C.ministries(): parts.append(f"[기관] {ministry} — 보도자료 본문 방식: {_style(ministry)}")
        parts.append(BUILD_FILES)
        if spec.family == "blocks":
            parts.append(POLISH_OPTION)
        if style == "simplified":
            parts.append(SIMPLIFIED_RULES)
        else:
            parts.append(MARKDOWN_OUTPUT)
        parts.append("[순서] 원고 → 위 규칙으로 구조 JSON 작성 → check_structure(선택) → build_document → warnings가 있으면 고쳐 다시 build_document")
        parts.append(BLANKS_GUIDANCE)
    return "\n\n".join(parts)


def guide_response(spec, ministry, style, include_examples):
    guide = spec.guide
    if guide.aggregate:
        schema = dict(guide.schema)
        examples = sorted((item for item in doctypes.BUILTINS.values() if item.guide.auto_example),
                          key=lambda item: item.guide.auto_example)
        for member in examples:
            fields = member.guide.auto_schema or member.guide.schema
            schema.setdefault(member.key, fields.copy() if member.guide.copy_schema else fields)
    else:
        fields = guide.schema.copy() if guide.copy_schema else guide.schema
        schema = fields if guide.bare_schema else {spec.document_key: fields}
        if guide.blocks is not None:
            schema["블록"] = guide.blocks
        examples = [spec]

    out = {"guide": guide_text(spec.key, ministry or None, style), "schema": schema, "style": style}
    for member in examples:
        manuscript = member.guide.auto_manuscript if guide.aggregate else None
        out[f"example_{member.key}"] = deepcopy(manuscript) if manuscript is not None else member.guide.example(ministry)
        if member.guide.press_facts:
            if include_examples and not guide.aggregate:
                out["examples_press_release"] = PRESS_GUIDE["examples"]
            out["press_writing"] = {k: PRESS_GUIDE[k] for k in ("steps", "facts_template", "facts_fields", "kinds", "types_order")}
    if ministry and ministry in C.ministries():
        out["ministry_style"] = _style(ministry)
    return out
