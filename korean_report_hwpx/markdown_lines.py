"""마크다운 본문·결문을 작성하는 함수. 호출자가 고른 항목의 표기 규칙을 쓴다."""
import re

from .document_dates import _today, _정규화날짜
from .engine import official as O

# 붙임/참고 참조 꼬리표 패턴: 문장 끝의 "붙임 N" 또는 "참고 N"을 "(붙임 N)" 또는 "(참고 N)"으로 변환
_REF_TAG_RE = re.compile(r"^(.*?)(붙임|참고)\s*(\d+)\s*$")


def _convert_ref_tag(text):
    """문장 끝의 붙임/참고 참조 꼬리표를 (붙임 N) 또는 (참고 N) 형태로 변환."""
    m = _REF_TAG_RE.match(text)
    if m:
        return f"{m.group(1)}({m.group(2)} {m.group(3)})"
    return text


def block_lines(bs, spec, level=0):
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
            if typ == "p" and spec.family != "letter":
                # 보도자료·회의록의 기사체 문단: 들여쓰지 않고, 앞 줄과 붙지 않게 빈 줄로 나눈다
                if lines and lines[-1].strip():
                    lines.append("")
                lines.append(b.get("text", "").strip())
                level = 0
            else:
                lines.append(f"{'  ' * level}{b.get('text', '')}")
        elif typ == "caption":
            lines.append(f"\n**{b.get('text', '').strip()}**\n")
        elif typ == "table":
            rows = b.get("rows") or []
            if rows:
                lines.append(_table_to_gfm(spec.markdown.table_rows(rows) if spec.markdown.table_rows else rows))
        elif typ == "box":
            for line in b.get("lines", []):
                lines.append(f"> {line}")
        elif typ == "lines" and spec.family == "letter":
            lines.extend(b.get("lines") or [])
        elif typ == "appx_h":
            lines.append(f"\n## {b.get('text', '').strip()}\n")
        elif typ == "image":
            lines.append(f"![{b.get('caption', '')}]({b.get('path', '')})")
        elif typ == "photos":
            lines.extend(f"![{p.get('caption', '')}]({p['path']})" if p.get("path") else f"- (사진) {p.get('caption', '')}" for p in b["items"])
        if "body" in b:
            lines.extend(block_lines(b["body"], spec, level))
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


def letter_lines(s, spec, title):
    """기안문·공문형 서식의 마크다운 줄: 기관, 수신, 제목, 본문, 붙임과 끝 표시, 결문."""
    md_lines = []
    # 기안문 마크다운: org, to, title, body, attachments, 결문
    org = s.get("org", "")
    to = s.get("to", "")
    if org:
        md_lines.append(f"# {org}  {title}")
    else:
        md_lines.append(f"# {title}")
    md_lines.append(f"수신  {to}")
    via = s.get("via", "")
    if via or spec.markdown.form_footer:
        md_lines.append(f"(경유)  {via}")
    md_lines.append("")
    blank_body = O.blank_below_body(s)
    blank_below = blank_body is not None
    md_lines.extend(block_lines(blank_body if blank_below else s.get("body") or [], spec))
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
    elif (not body_blocks and spec.markdown.form_footer) or (body_blocks and body_blocks[-1].get("type") == "table"):
        md_lines.append("")
        md_lines.append("  끝.")
    else:
        for i in range(len(md_lines) - 1, -1, -1):
            if md_lines[i].strip():
                md_lines[i] = md_lines[i] + "  끝."
                break
    opinions = O.opinion_lines(s) if spec.markdown.dispatch_details else []
    if opinions:
        md_lines.extend(["", *opinions])
    # 결문
    sender = s.get("sender", "")
    if sender:
        md_lines.append("")
        seal = s.get("seal_omission") if spec.markdown.dispatch_details else ""
        acting = O.sender_acting(s) if spec.markdown.dispatch_details else {}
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
            f"{c.get('title', '')}{opinion_text if c.get('opinion') and c.get('title') and spec.markdown.dispatch_details else ''}" for c in coords))
    # 시행/접수
    dn = s.get("doc_no") or {}
    contact = s.get("contact", {}) or {}
    if spec.markdown.form_footer:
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
    return md_lines


def report_lines(s, spec, title):
    """보고서·보도자료의 마크다운 줄: 제목, 작성일·부서, 본문, 붙임·참고."""
    md_lines = []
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
    md_lines.extend(block_lines(s.get("body") or [], spec))
    appendix = s.get("appendix") or []
    if appendix:
        md_lines.append("\n## 붙임·참고\n")
        for a in appendix:
            md_lines.append(f"### {a.get('title', '').strip()}\n")
            md_lines.append(f"{a.get('heading', '').strip()}\n")
            md_lines.extend(block_lines(a.get("body") or [], spec))
    return md_lines


def minutes_lines(s, spec, title):
    return [f"# {title}\n", *block_lines(s["body"], spec)]
