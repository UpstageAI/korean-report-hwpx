"""구조 JSON → 마크다운(.md) 내보내기. server.py에서 옮김(동작 그대로)."""
from pathlib import Path

from . import doctypes
from .markdown_lines import block_lines
from .engine.blank import OUTLINE_LEVELS
from .engine.report import _add_table_numbers, _simplify_numbers, _strip_existing_number, _unroll_table_merges


def _prepare_simplified_for_md(s, style="standard", doc_type="report"):
    """간소화 문단과 표에 번호를 붙인다. 보고서 표는 GFM 변환 시 병합을 푼다."""
    if style != "simplified":
        return s
    md = doctypes.get(doc_type).markdown
    s_md = _simplify_numbers(s, outline=md.outline and s.get("outline_numbering") is True)
    s_md = _add_table_numbers(s_md)
    if md.table_rows:
        return s_md
    s_md = dict(s_md)
    s_md["body"] = [dict(b) for b in s_md.get("body", [])]
    for b in s_md["body"]:
        if b.get("type") == "table":
            b["rows"] = _unroll_table_merges(b.get("rows", []))
    for a in s_md.get("appendix", []):
        a = dict(a)
        a["body"] = [dict(b) for b in a.get("body", [])]
        for b in a["body"]:
            if b.get("type") == "table":
                b["rows"] = _unroll_table_merges(b.get("rows", []))
    return s_md


def _number_official_body_for_md(s, *, omit_single_top=False, include_appendix=False):
    """기안문 body에 항목 번호(1. 가. 1) …)를 부여한 구조 복사본을 반환 (마크다운 export용).
    보고서 개요 번호는 본문에서 붙임까지 이어서 부여한다."""
    numbering = ["1.", "가.", "1)", "가)", "(1)", "(가)", "①", "㉮"]
    counters = [0] * len(numbering)
    single_top = omit_single_top and sum(b.get("type") == "l1" for b in s.get("body") or []) == 1

    def _process(blocks):
        result = []
        for b in blocks:
            typ = b.get("type")
            new_b = dict(b)
            if typ in OUTLINE_LEVELS:
                lvl = OUTLINE_LEVELS[typ]
                for i in range(lvl + 1, len(counters)):
                    counters[i] = 0
                counters[lvl] += 1
                from .engine.official import item_label
                prefix = "" if lvl == 0 and single_top else item_label(numbering[lvl], counters[lvl])
                new_b["text"] = prefix + _strip_existing_number(b.get("text", ""))
            if "body" in b:
                new_b["body"] = _process(b.get("body", []))
            result.append(new_b)
        return result

    s_md = dict(s)
    s_md["body"] = _process(s.get("body") or [])
    if include_appendix:
        s_md["appendix"] = [dict(a, body=_process(a.get("body") or [])) for a in s.get("appendix") or []]
    return s_md


def _blocks_to_md(bs, doc_type, level=0):
    return block_lines(bs, doctypes.get(doc_type), level)


def _export_markdown(s, hwpx_path, style="standard", doc_type="report"):
    """구조 JSON을 GFM 마크다운으로 변환하여 HWPX 옆 .md 파일로 저장.
    간소화 모드면 번호 부여·표 번호 적용 후 변환.
    doc_type: 'report' | 'press_release' | 'official'."""
    md_path = Path(hwpx_path).with_suffix(".md")
    # 간소화 모드: 엔진과 동일하게 번호 부여 후 변환
    spec = doctypes.get(doc_type)
    if style == "simplified" and spec.family != "letter":
        s = _simplify_numbers(s)
        s = _add_table_numbers(s)
    title = s.get("title", "").strip()
    md_lines = spec.markdown.lines(s, spec, title)
    md_path.write_text("\n".join(md_lines), "utf-8")
    return str(md_path)
