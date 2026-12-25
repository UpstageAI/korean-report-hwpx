"""구조 JSON → 마크다운(.md) 내보내기. server.py에서 옮김(동작 그대로)."""
import re
from pathlib import Path

from . import letter_forms
from .doctype import _is_letter, _today, _정규화날짜
from .engine import official as O
from .engine import report as RP
from .engine.blank import OUTLINE_LEVELS
from .engine.report import _add_table_numbers, _simplify_numbers, _strip_existing_number, _unroll_table_merges


def _prepare_simplified_for_md(s, style="standard", doc_type="report"):
    """간소화 문단과 표에 번호를 붙인다. 보고서 표는 GFM 변환 시 병합을 푼다."""
    if style != "simplified":
        return s
    s_md = _simplify_numbers(s, outline=doc_type == "report" and s.get("outline_numbering") is True)
    s_md = _add_table_numbers(s_md)
    if doc_type == "report":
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


def _export_markdown(s, hwpx_path, style="standard", doc_type="report"):
    """구조 JSON을 GFM 마크다운으로 변환하여 HWPX 옆 .md 파일로 저장.
    간소화 모드면 번호 부여·표 번호 적용 후 변환.
    doc_type: 'report' | 'press_release' | 'official'."""
    md_path = Path(hwpx_path).with_suffix(".md")
    # 간소화 모드: 엔진과 동일하게 번호 부여 후 변환
    if style == "simplified" and not _is_letter(doc_type):
        s = _simplify_numbers(s)
        s = _add_table_numbers(s)

    # 붙임/참고 참조 꼬리표 패턴: 문장 끝의 "붙임 N" 또는 "참고 N"을 "(붙임 N)" 또는 "(참고 N)"으로 변환
    _REF_TAG_RE = re.compile(r"^(.*?)(붙임|참고)\s*(\d+)\s*$")

    def _convert_ref_tag(text):
        """문장 끝의 붙임/참고 참조 꼬리표를 (붙임 N) 또는 (참고 N) 형태로 변환."""
        m = _REF_TAG_RE.match(text)
        if m:
            return f"{m.group(1)}({m.group(2)} {m.group(3)})"
        return text

    def _blocks_to_md(bs, level=0):
        """blocks to markdown.
        level: 구조적 깊이 (h=0, l1=1, l2=2, l3=3, l4=4, l5=5, l6=6)
        - h: ## text (항상 ##)
        - l1: text (들여쓰기 없음)
        - l2:   text (들여쓰기 2칸)
        - l3:     text (들여쓰기 4칸)
        - l4:       text (들여쓰기 6칸)
        - l5:         text (들여쓰기 8칸)
        - l6:           text (들여쓰기 10칸)
        """
        lines = []
        for b in bs:
            typ = b.get("type")
            if typ == "h":
                lines.append(f"## {b.get('text', '').strip()}")
                level = 0
            elif typ in ("l1", "l2", "l3", "l4", "l5", "l6"):
                lvl_map = {"l1": 0, "l2": 1, "l3": 2, "l4": 3, "l5": 4, "l6": 5}
                level = lvl_map[typ]
                text = _convert_ref_tag(b.get('text', '').strip())
                lines.append(f"{'  ' * level}{text}")
            elif typ == "note":
                lines.append(f"> * {b.get('text', '').strip()}")
            elif typ == "ref":
                lines.append(f"> ※ {b.get('text', '').strip()}")
            elif typ in ("p", "plain"):
                prefix = b.get("text", "") if typ == "plain" or _is_letter(doc_type) else ""
                lines.append(f"{'  ' * level}{prefix}")
            elif typ == "caption":
                lines.append(f"\n**{b.get('text', '').strip()}**\n")
            elif typ == "table":
                rows = b.get("rows") or []
                if rows:
                    lines.append(_table_to_gfm(RP.expand_table_merges(rows) if doc_type == "report" else rows))
            elif typ == "box":
                for line in b.get("lines", []):
                    lines.append(f"> {line}")
            elif typ == "lines" and _is_letter(doc_type):
                lines.extend(b.get("lines") or [])
            elif typ == "appx_h":
                lines.append(f"\n## {b.get('text', '').strip()}\n")
            elif typ == "image":
                lines.append(f"![{b.get('caption', '')}]({b.get('path', '')})")
            elif typ == "photos":
                lines.extend(f"![{p.get('caption', '')}]({p['path']})" if p.get("path") else f"- (사진) {p.get('caption', '')}" for p in b["items"])
            if "body" in b:
                lines.extend(_blocks_to_md(b["body"], level))
        return lines

    def _table_to_gfm(rows):
        if not rows: return ""
        col_count = max(len(r) for r in rows)

        def cell_text(value):
            text = str(value).replace("\\", "\\\\").replace("|", "\\|")
            return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")

        lines = []
        for row in rows:
            cells = [cell_text(value) for value in row] + [""] * (col_count - len(row))
            lines.append("| " + " | ".join(cells) + " |")
        lines.insert(1, "|" + "|".join("---" for _ in range(col_count)) + "|")
        return "\n".join(lines)

    md_lines = []
    title = s.get("title", "").strip()

    if _is_letter(doc_type):
        # 기안문 마크다운: org, to, title, body, attachments, 결문
        org = s.get("org", "")
        to = s.get("to", "")
        if org:
            md_lines.append(f"# {org}  {title}")
        else:
            md_lines.append(f"# {title}")
        md_lines.append(f"수신  {to}")
        via = s.get("via", "")
        if via or doc_type in letter_forms.current():
            md_lines.append(f"(경유)  {via}")
        md_lines.append("")
        blank_body = O.blank_below_body(s)
        blank_below = blank_body is not None
        md_lines.extend(_blocks_to_md(blank_body if blank_below else s.get("body") or []))
        # 붙임 + 끝 표시 (HWPX와 같은 자리: 붙임 마지막 줄, 없으면 본문 마지막 줄, 표로 끝나면 표 아래)
        atts = s.get("attachments") or []
        body_blocks = s.get("body") or []
        if blank_below:
            pass    # 표 중간까지만 작성: "이하 빈칸"이 끝 표시를 갈음한다(시행규칙 제4조⑤2호)
        elif atts:
            md_lines.append("")
            if len(atts) == 1:
                md_lines.append(f"붙임  {atts[0]}  끝.")
            else:
                md_lines.append(f"붙임  1. {atts[0]}")
                for i, a in enumerate(atts[1:], 2):
                    md_lines.append(f"      {i}. {a}" + ("  끝." if i == len(atts) else ""))
        elif (not body_blocks and doc_type in letter_forms.current()) or (body_blocks and body_blocks[-1].get("type") == "table"):
            md_lines.append("")
            md_lines.append("  끝.")
        else:
            for i in range(len(md_lines) - 1, -1, -1):
                if md_lines[i].strip():
                    md_lines[i] = md_lines[i] + "  끝."
                    break
        opinions = O.opinion_lines(s) if doc_type == "official" else []
        if opinions:
            md_lines.extend(["", *opinions])
        # 결문
        sender = s.get("sender", "")
        if sender:
            md_lines.append("")
            seal = s.get("seal_omission") if doc_type == "official" else ""
            acting = O.sender_acting(s) if doc_type == "official" else {}
            sender = O.acting_sender_line(sender, acting)
            md_lines.append(f"{sender}  [{seal}]" if seal else sender)
            if acting.get("title"):
                md_lines.append(acting["title"])
        to_val = s.get("to", "")
        if to_val == "수신자 참조":
            recps = s.get("recipients") or []
            if recps:
                md_lines.append(f"수신자  {', '.join(recps)}")
        # 결재란
        appr = s.get("approval") or {}
        drafter = appr.get("drafter", {})
        reviewers = appr.get("reviewers", [])
        approver = appr.get("approver", {})
        opinion_text = "(의견 있음)"
        title_line = "  ".join(
            [f"{drafter.get('mark', '')}{drafter.get('title', '')}"]
            + [f"{r.get('title', '')}{opinion_text if r.get('opinion') else ''}" for r in reviewers]
            + ([f"{(appr.get('absent_approver') or {}).get('title', '')}[전결]"] if (appr.get('absent_approver') or {}).get('title') else [])
            + [approver.get('title', '') + (f"[{O.approval_mark(approver)}]" if O.approval_mark(approver) else "")]
        )
        name_line = "  ".join(
            [drafter.get('name', '') or ''] +
            [O.reviewer_sign(r) for r in reviewers] +
            ([''] if (appr.get('absent_approver') or {}).get('title') else []) +
            [approver.get('name', '') or '']
        )
        if title_line.strip():
            md_lines.append(title_line)
        if name_line.strip():
            md_lines.append(name_line)
        # 협조자
        coords = appr.get("coordinators", [])
        if coords:
            md_lines.append("협조자  " + " / ".join(
                f"{c.get('title', '')}{opinion_text if c.get('opinion') and c.get('title') and doc_type == 'official' else ''}" for c in coords))
        # 시행/접수
        dn = s.get("doc_no") or {}
        contact = s.get("contact", {}) or {}
        if doc_type in letter_forms.current():
            issue, receive, address, staff, contacts = O.civil_reply_footer(dn, contact)
            md_lines.extend(line for line in (issue, receive, address, staff, contacts) if line)
        else:
            issue_d = _정규화날짜(dn.get("issue_date", ""))
            receive_d = _정규화날짜(dn.get("receive_date", ""))
            md_lines.append(f"시행  {dn.get('issue', '')} ({issue_d})")
            if dn.get("receive"):
                md_lines.append(f"접수  {dn.get('receive', '')} ({receive_d})")
            md_lines.append(f"우  {contact.get('zip', '')}  {contact.get('address', '')}  /  {contact.get('homepage', '')}")
            md_lines.append(f"전화번호  {contact.get('phone', '')}  팩스번호  {contact.get('fax', '')}  /  {contact.get('email', '')}  /  {contact.get('disclosure', '')}")
    elif doc_type == "minutes":
        md_lines.extend([f"# {title}\n", *_blocks_to_md(s["body"])])
    else:
        # 보고서·보도자료 마크다운 (기존 동작)
        date = s.get("date", "").strip()
        dept = s.get("dept", "").strip()
        if not date:
            date = _today()
        md_lines.append(f"# {title}\n")
        if date or dept:
            md_lines.append(f"- 작성일: {date}")
            if dept: md_lines.append(f"- 작성부서: {dept}")
            md_lines.append("")
        md_lines.extend(_blocks_to_md(s.get("body") or []))
        appendix = s.get("appendix") or []
        if appendix:
            md_lines.append("\n## 붙임·참고\n")
            for a in appendix:
                md_lines.append(f"### {a.get('title', '').strip()}\n")
                md_lines.append(f"{a.get('heading', '').strip()}\n")
                md_lines.extend(_blocks_to_md(a.get("body") or []))

    md_path.write_text("\n".join(md_lines), "utf-8")
    return str(md_path)
