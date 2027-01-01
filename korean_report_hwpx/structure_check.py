"""구조 JSON 점검·정규화(파일을 만들기 전에 보는 것). server.py에서 옮김(동작 그대로)."""
import json
import re
from pathlib import Path

from . import doctypes, http_security, letter_forms
from .document_checks import (  # noqa: F401 — 점검 함수의 기존 import 경로
    _APPROVAL_SHAPE, _CIVIL_AMOUNT, _CIVIL_END, _LETTER_MARKDOWN, _TEXT_TYPES_PRESS, _block_text,
    _check_number_units, _civil_draft_warnings, _civil_inline_end, _contact_warnings, _is_unit_ok,
    _letter_markdown_warnings, _press_lead_checks, _press_release_checks, _press_title_checks, _press_wording_checks,
    _valid_disclosure, _validate_approval, _validate_decision, _validate_official, _validate_review_marks,
    _validate_sender_acting, _walk, letter_form_checks,
)
from .structure_limits import MAX_BYTES, validate_structure

# ── 점검·정규화 ──
TEXT_TYPES = ("h", "l1", "l2", "l3", "note", "ref", "p", "plain", "caption")
ALL_TYPES = TEXT_TYPES + ("table", "box", "image", "photos")
LEAD = re.compile(r"^[\s\u3000]*(?:(?![○〇]{2})[○〇ㅇ◦∘•●·‧*]+[\s\u3000]+|[\-‐–—―]+[\s\u3000]*|[□■◆◇❍▪▶►☞※]+[\s\u3000]*)+")   # ○○부 같은 가림 표기(○ 2개 이상)는 남김
LETTER_LEAD = re.compile(LEAD.pattern.replace("●·‧*", "●·‧"))
DASH = re.compile(r"[‐–—―]")
VERB_END = re.compile(r"(니다|했다|한다|이다|된다|있다|없다|였다|밝혔다)\.?\s*(붙임\s?\d+|참고\s?\d+)?\s*$")


def _block_shape_error(where, b, t):
    """body 항목이 문자열 등 객체가 아닐 때 — 기대 형태를 적은 한국어 오류 문구(스택 추적 대신)."""
    spec = doctypes.get(t)
    kinds = spec.checks.block_hint
    shown = json.dumps(b, ensure_ascii=False)[:40]
    return (f"{where}: body 항목은 {{\"type\": ..., \"text\": ...}} 객체여야 함(받은 값: {type(b).__name__} {shown}). "
            f"type은 {kinds}. 예: [{{\"type\": \"l1\", \"text\": \"...\"}}, {{\"type\": \"l2\", \"text\": \"...\"}}] — get_writing_guide(doc_type='{spec.document_key}')의 schema·example 참고")


def _normalize(structure, t):
    """기호·대시·앞 공백 제거, 블록 형식 검증. (정리된 구조, 고칠 점) 반환. 원본은 바꾸지 않는다."""
    spec = doctypes.get(t)
    remote = http_security.current_http.get() is not None
    validate_structure(structure or {}, check_image=http_security.asset_path if remote else None)
    s = json.loads(json.dumps(structure or {})); w = []
    if not isinstance(s.get("body", []), list):
        raise ValueError(f"body는 블록 배열이어야 함(받은 값: {type(s['body']).__name__}) — get_writing_guide(doc_type='{spec.document_key}')의 schema 참고")
    if not (s.get("title") or "").strip(): w.append("title(제목)이 비어 있음")
    elif len(s["title"]) > 40: w.append(f"제목이 깁니다({len(s['title'])}자) — 40자 안쪽 권장(긴 제목은 두 줄·축소됨)")
    s.setdefault("body", [])
    if not s["body"]: w.append("body가 비어 있음")
    if "heading_style" in s or "heading_space_before" in s:   # 장 제목 모양 선택지: 만들기 전에 값과 쓰이는 문서 종류를 알린다
        from .engine import report as report_engine
        if spec.document_key != "report":   # 계획서·결과보고는 보고서의 갈래(variant_of="report"). 그 밖의 문서는 값을 읽지 않으므로 검사 없이 알리기만
            w.append("heading_style·heading_space_before는 보고서·계획서·결과보고에서만 적용됨 — 이 문서 종류에서는 무시됨")
        else:
            report_engine.heading_options(s)   # 잘못된 값은 만들기 전에 막는다(ValueError — 생성 단계와 같은 문구)
    checks = spec.checks
    letter = spec.family == "letter"
    deep_items = checks.outline_levels if s.get("outline_numbering") is True else checks.deep_levels
    text_types = TEXT_TYPES + deep_items
    all_types = text_types + ("table", "lines") if letter else ALL_TYPES + deep_items
    lead_pattern = LETTER_LEAD if letter else LEAD
    for where, b in _walk(s):
        if not isinstance(b, dict):
            raise ValueError(_block_shape_error(where, b, spec))
        typ = b.get("type")
        if typ not in all_types: w.append(f"{where}: 알 수 없는 type '{typ}' (가능: {', '.join(all_types)})"); continue
        if typ in text_types:
            txt = b.get("text")
            if not isinstance(txt, str) or not txt.strip(): w.append(f"{where}: text가 비어 있음"); continue
            new = DASH.sub("-", txt)
            if typ not in ("caption",):
                stripped = lead_pattern.sub("", new) if typ != "h" else new.strip()
                if stripped != new.strip(): w.append(f"{where}: 앞 기호·공백 제거함('{txt[:8]}…') — text에 기호를 넣지 말 것")
                new = stripped
            b["text"] = new.strip()
        elif typ == "table":
            if not b.get("rows") or not all(isinstance(r, list) for r in b["rows"]):
                w.append(f"{where}: table.rows는 2차원 배열이어야 함")
            elif checks.table_grid:
                try:
                    checks.table_grid(b["rows"])
                except ValueError as exc:
                    raise ValueError(f"{where}.{exc}") from exc
        elif typ == "box":
            if not b.get("lines"): w.append(f"{where}: box.lines가 비어 있음")
        elif typ == "photos":
            for i, photo in enumerate(b.get("items") or []):
                if not remote and photo.get("path") and not Path(str(photo["path"])).expanduser().exists():
                    w.append(f"{where}.items[{i}]: path 파일이 없음")
        elif typ == "image":
            if not remote and (not b.get("path") or not Path(str(b["path"])).expanduser().exists()):
                w.append(f"{where}: image.path 파일이 없음")
    apps = s.get("appendix") or []
    for a, ap in enumerate(apps):
        if not ap.get("heading"): w.append(f"appendix[{a}]: heading(참고·붙임 제목)이 비어 있음")
    titles = [str(ap.get("title") or "") for ap in apps]
    if len(set(titles)) < len(titles):  # 붙임·참고 번호가 겹치면 순서대로 다시 매김
        word = checks.appendix_word
        for a, ap in enumerate(apps): ap["title"] = f"{word} {a + 1}"
        w.append(f"appendix: {word} 번호가 겹쳐 {word} 1~{len(apps)}로 다시 매김 — 같은 내용을 두 번 넣지 않았는지 확인")
    for a, ap in enumerate(apps):  # 표 제목 없이 표부터 나오면 경고
        body = ap.get("body") or []
        for k, b in enumerate(body):
            if k == 0 and ap.get("heading"):   # 붙임 제목 바로 아래 첫 표는 붙임 제목이 표 제목을 겸한다
                continue
            if b.get("type") == "table" and not (k > 0 and body[k - 1].get("type") == "caption"):
                w.append(f"appendix[{a}].body[{k}]: 표 앞에 caption(표 제목)이 없음 — 표 제목 블록을 앞에 넣을 것")
    heads = [str(ap.get("heading") or "") for ap in apps]
    if len(set(heads)) < len(heads): w.append("appendix: heading이 같은 붙임이 둘 이상 — 중복 여부 확인")
    if checks.fields:
        w.extend(checks.fields(s))
    return s, w


# 문장 수를 셀 때 마침표로 치지 않는 것: 공문서 날짜 '2026. 11. 3.(화)'·'11. 2.'·''26. 10. 8.'·'2026. 11.', 소수 '3.5', 약어 'p.'·'No.'·'etc.', 줄임표
_NOT_SENTENCE_DOT = re.compile(
    r"(?:\d{4}|'\d{2})\.\s?\d{1,2}\.\s?\d{1,2}\.(?:\([월화수목금토일]\))?"     # 2026. 11. 3.(화), '26. 10. 8.
    r"|(?<![\d.])\d{1,2}\.\s?\d{1,2}\.(?:\([월화수목금토일]\))?"            # 11. 3.(화), 11. 2.
    r"|(?:\d{4}|'\d{2})\.\s?\d{1,2}\.(?=[\s)~〜]|$)"                      # 2026. 11. (연·월)
    r"|\d+\.\d+"                                                          # 소수
    r"|(?<![A-Za-z])(?:[Pp]{1,2}|[Nn]o|[Vv]s|etc|e\.g|i\.e|cf|Dr|Mr|Ms|Jr|St)\."  # 약어
    r"|…|\.{2,}")                                                           # 줄임표
_SENTENCE_END = re.compile(r"(?:다|함|임|됨|음)\.(?:\s|$)|[.?!](?=\s+\S)")


def _count_sentences(txt):
    """□(l1) 두괄식 점검용 문장 수: 날짜·소수·약어·줄임표의 온점은 문장 끝으로 세지 않는다.
    '…했다. 그리고 …'처럼 문장 끝 뒤에 마침표 없는 절이 이어지면 그 절도 한 문장으로 센다(끝의 '붙임 N'·'참고 N' 꼬리표는 제외)."""
    t = re.sub(r"\s*(붙임|참고)\s?\d+\s*$", "", txt.strip())
    t = _NOT_SENTENCE_DOT.sub("x", t)
    n = len(_SENTENCE_END.findall(t))
    if n and not re.search(r"[.?!][)\]」』”\"']*\**$", t): n += 1
    return n


def _style_warnings(s, t, style="standard", numbered_skips=()):
    w = []; prev = None
    rank = {"l1": 0, "l2": 1, "l3": 2}
    checks = doctypes.get(t).checks
    rank.update((level, i) for i, level in enumerate(checks.style_levels, len(rank)))
    for where, b in _walk(s):
        typ, txt = b.get("type"), (b.get("text") or "")
        if where.endswith("[0]") and where.startswith("appendix"): prev = None
        if typ in rank:
            if where not in numbered_skips:
                if prev is not None and rank[typ] - rank[prev] > 1: w.append(f"{where}: 계층 건너뜀({prev} 다음 {typ})")
                if prev is None and typ == "l3": w.append(f"{where}: 첫 계층 항목이 '-'(l3)임")
            if prev is None and typ == "l4": w.append(f"{where}: 상위 소항목(l3) 없이 세항목(l4)이 시작됨")
            prev = typ
        elif typ == "h": prev = None
        if typ == "l1" and style != "simplified":
            n = _count_sentences(txt)
            if n >= 2: w.append(f"{where}: □(l1)는 두괄식 한 문장 — 문장이 {n}개")
        if checks.nominal_endings and style != "simplified" and typ in rank and VERB_END.search(txt):
            w.append(f"{where}: 명사형 종결(~함·~임·~ 예정)이 아님: '…{txt.strip()[-12:]}'")
    return w   # 간소화 모드의 표 병합은 _check_simplified_structure가 본다


def _check_simplified_structure(s, t, numbered_skips=None):
    """간소화 모드 전용 점검: 번호 수준 건너뜀, 표 제목 누락, 5단계 초과, 병합 사용."""
    w = []
    rank = {"h": 0, "l1": 1, "l2": 2, "l3": 3}
    rank.update((level, i) for i, level in enumerate(doctypes.get(t).checks.style_levels, len(rank)))
    max_level = 0
    prev_level = None
    for where, b in _walk(s):
        typ = b.get("type")
        if typ in rank:
            level = rank[typ]
            max_level = max(max_level, level)
            if prev_level is not None and level > prev_level + 1:
                if numbered_skips is not None:
                    numbered_skips.add(where)
                w.append(f"{where}: 번호 수준 건너뜀({prev_level}단계 다음 {level}단계) — 간소화 모드는 Ⅰ.→1.→가.→1)→가) 순서 준수")
            prev_level = level
        elif typ == "h":
            prev_level = 0
        elif typ == "table":
            if any(isinstance(cell, dict) and cell.get("merge") for r in b.get("rows") or [] for cell in r):   # 표 하나에 한 번
                w.append(f"{where}: 표 셀 병합 사용 — 간소화 모드는 병합 금지, 같은 값을 행마다 반복할 것")
    if max_level > 4:
        w.append(f"간소화 모드: 5단계({max_level}단계) 초과 — 간소화 모드는 Ⅰ.→1.→가.→1)→가) 4단계까지만 지원")
    return w   # 표 제목은 _normalize가 본다


def _as_structure(structure):
    """structure가 dict면 그대로, JSON 문자열이면 파싱한 dict를 반환. 그 외는 ValueError."""
    if isinstance(structure, dict):
        return structure
    if isinstance(structure, str):
        if len(structure) > MAX_BYTES or len(structure.encode("utf-8", "surrogatepass")) > MAX_BYTES:
            raise ValueError("structure 2 MiB 상한 초과")
        try:
            s = json.loads(structure)
        except (json.JSONDecodeError, RecursionError) as e:
            raise ValueError(f"structure는 JSON 객체(또는 그 문자열)여야 함: {e}") from e
        if not isinstance(s, dict):
            raise ValueError(f"structure는 JSON 객체(또는 그 문자열)여야 함: 파싱 결과가 dict가 아님 ({type(s).__name__})")
        return s
    raise ValueError(f"structure는 JSON 객체(또는 그 문자열)여야 함: {type(structure).__name__}")


_PLACEHOLDER = re.compile(r"\(\s*원고의\s+[^()\n]+\)|[○〇]{2,}")


def _placeholder_blanks(value, path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _placeholder_blanks(child, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _placeholder_blanks(child, f"{path}[{i}]")
    elif isinstance(value, str):
        for token in dict.fromkeys(_PLACEHOLDER.findall(value)):
            yield {"위치": path, "자리표시": token}


def _document_blanks(s, doc_type):
    blanks = list(_placeholder_blanks(s))
    spec = doctypes.get(doc_type)
    if spec.checks.blanks:
        blanks = spec.checks.blanks(s, blanks)
    if spec.disposition:
        approval = s.get("approval") or {}
        contact = s.get("contact") or {}
        fields = {
            "sender": s.get("sender"),
            "approval.drafter.name": (approval.get("drafter") or {}).get("name"),
            "approval.approver.name": (approval.get("approver") or {}).get("name"),
            "doc_no.issue": (s.get("doc_no") or {}).get("issue"),
            **{f"contact.{key}": contact.get(key) for key in ("zip", "phone", "fax")},
        }
        for i, reviewer in enumerate(approval.get("reviewers") or [{}]):
            fields[f"approval.reviewers[{i}].name"] = reviewer.get("name")
        blanks.extend({"위치": path, "자리표시": ""} for path, value in fields.items()
                      if not str(value or "").strip())
    return blanks


@letter_forms.snapshot
def check(structure, doc_type="report", style="standard", ministry="", report_kind="standard"):
    spec, doc, warnings = checked_document(structure, doc_type, style, ministry, report_kind)
    return spec.document_key, doc, warnings


def checked_document(structure, doc_type, style, ministry, report_kind):
    spec = doctypes.get(doc_type)
    if spec.infer:
        spec = spec.infer(structure or {})
    checks = spec.checks
    if checks.normalize_document:
        doc = checks.normalize_document(structure)
        return spec, doc, checks.fields(doc) if checks.fields else []
    used, extra = set(), []
    if checks.expand_blocks:
        structure, extra, used = checks.expand_blocks(structure)
    s, w = _normalize(structure, spec)
    w = extra + w
    if checks.after_expand:
        w.extend(checks.after_expand(s, used))
    if checks.approval:
        w.extend(checks.approval(s, structure, report_kind))
    if checks.style_checks:
        numbered_skips = set()
        simplified = _check_simplified_structure(s, spec, numbered_skips) if style == "simplified" else []
        w.extend(_style_warnings(s, spec, style, numbered_skips))
        w.extend(simplified)
    if checks.writing:
        w.extend(checks.writing(s, ministry))
    return spec, s, w


def _infer_doc_type(structure, doc_type):
    return doc_type or doctypes.infer_from_fields(structure)


def _size_warnings(s, w, target_pages, result):
    """분량 예측 결과로부터 size 관련 경고를 warnings 목록에 추가한다 (check_structure·build_document 공용)."""
    q = result["분량"]
    body_pages = q["본문_쪽수"]
    fill = q["마지막쪽_채움"]
    if body_pages > target_pages:
        w.append(f"본문이 {target_pages}쪽을 넘음(예상 {body_pages}쪽) — 세부는 붙임으로 옮기고 다시 만드세요")
    if body_pages == target_pages and fill < 0.8:
        pct = round(fill * 100)
        w.append(f"본문 {target_pages}쪽이 덜 참(약 {pct}%) — 보고받는 사람이 되묻지 않게 주요 내용 세부(무엇·왜·누가·언제·숫자)를 보강하세요")
    if not s.get("appendix") and sum(1 for b in s.get("body", []) if b.get("type") == "l1") >= 2:
        w.append("주요 내용을 받칠 붙임이 없음 — 주요 내용마다 붙임(세부·표)을 두고 마지막 붙임은 출처로 하세요")
    result["ok"] = not w
