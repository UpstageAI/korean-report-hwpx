"""사실 메모 → 보도자료 구조 초안. server.py의 draft_press_structure에서 옮김(동작 그대로)."""
import json
import re

from .doctype import _josa
from .engine import compose as C
from .structure_check import _document_blanks, check

_KIND_SET = {"보도자료", "보도참고자료", "설명자료", "해명자료"}


def _strip_end_punctuation(s):
    """text 끝의 '.'를 하나까지만 떼고, 연속 공백은 하나로."""
    s = re.sub(r"\s+", " ", s).strip()
    if s.endswith("."):
        s = s[:-1].rstrip()
    return s


def _clean_subtitle(s):
    """부제 앞뒤 공백과 앞뒤 '-'·'–'·'—'를 뗀다."""
    s = s.strip()
    s = re.sub(r"^[-–—]+", "", s)
    s = re.sub(r"[-–—]+$", "", s)
    return s.strip()


def _build_lead(who, when, what, josa):
    """리드 문장 생성. what 끝 '.'는 떼고 하나만 붙임."""
    what = _strip_end_punctuation(what)
    what = re.sub(r"\s+", " ", what).strip()
    if when:
        return f"{who}{josa(who)} {when} {what}."
    return f"{who}{josa(who)} {what}."


def _normalize_quote_text(t):
    """인용 문장 정리: strip 후 앞뒤 따옴표 떼고, 끝이 .·?·!가 아니면 '.' 붙인다."""
    t = t.strip()
    t = re.sub(r"^[“\"'‘]+|[”\"'‘]+$", "", t)
    if t and t[-1] not in ".?!":
        t = t + "."
    return t


def _make_quote_block(speaker, texts, verb, josa):
    """인용 블록 text 생성. 1개면 '~라고', 2개 이상이면 '~라며, ~라고'."""
    if not verb:
        verb = "말했다"
    verb = verb.rstrip(".").strip()
    cleaned = [_normalize_quote_text(t) for t in texts]
    if len(cleaned) == 1:
        return f"{speaker}{josa(speaker)} “{cleaned[0]}”라고 {verb}."
    parts = []
    for i, t in enumerate(cleaned):
        if i == 0:
            parts.append(f"“{t}”라며")
        elif i == len(cleaned) - 1:
            parts.append(f"“{t}”라고")
        else:
            parts.append(f"“{t}”라며")
    return f"{speaker}{josa(speaker)} {', '.join(parts)} {verb}."


def _is_para_style(ministry):
    """기관이 문단식(body type "p")인지 확인."""
    return C.load_rules(ministry).get("style") == "para"


def _body_type_for(ministry):
    """기관 본문 방식에 맞는 블록 type 반환."""
    return "p" if _is_para_style(ministry) else "l1"


def _contact_to_struct(contact):
    """contact dict → {"dept": str, "people": list[사자]}."""
    if not isinstance(contact, dict):
        return {"dept": "", "people": []}
    dept = contact.get("dept") or ""
    people = contact.get("people") or []
    out_people = []
    for p in people:
        if isinstance(p, list):
            out_people.append([str(x) for x in p])
        elif isinstance(p, dict):
            phone = str(p.get("phone") or "")
            if phone and not phone.startswith("("):
                phone = f"({phone})"
            out_people.append([str(p.get("role") or ""), str(p.get("title") or ""),
                               str(p.get("name") or ""), phone])
    return {"dept": dept, "people": out_people}


_FACTS_HINT = ("facts는 산문이 아니라 사실 메모 JSON 객체(또는 그 문자열)여야 함 — 필드는 get_writing_guide(doc_type='press_release')의 "
               "press_writing.facts_template(headline·release·who·when·what·background·points·numbers·plan·quote·appendix·contact 등). "
               "예: {\"headline\": \"○○ 시행\", \"release\": \"2026. 11. 3.(화) 조간\", \"who\": \"○○부(장관 ○○○)\", \"when\": \"11월 3일(화)\", "
               "\"what\": \"○○를 시행한다\", \"points\": [\"...\"], \"contact\": {\"dept\": \"○○과\", \"people\": [[\"담당자\", \"사무관\", \"김○○\", \"044-000-0000\"]]}}")


def draft(facts, ministry=""):
    if isinstance(facts, str):
        try:
            facts = json.loads(facts)
        except json.JSONDecodeError as e:
            raise ValueError(f"{_FACTS_HINT} (받은 값은 JSON이 아님: '{facts.strip()[:40]}…')") from e
        if not isinstance(facts, dict):
            raise ValueError(f"{_FACTS_HINT} (파싱 결과가 객체가 아니라 {type(facts).__name__})")
    if not isinstance(facts, dict):
        raise ValueError(f"{_FACTS_HINT} (받은 형식: {type(facts).__name__})")

    # 기관
    m = ministry or facts.get("ministry", "")
    if m not in C.ministries():
        raise ValueError(f"보도자료는 기관 지정이 필요합니다(52개 중 하나, list_ministries 참고): {m or '(없음)'}")

    # kind
    kind = facts.get("kind") or "보도자료"
    if kind not in _KIND_SET:
        raise ValueError(f"kind는 {'·'.join(_KIND_SET)} 중 하나여야 함: {kind}")
    is_press = kind == "보도자료"

    # 기본 필드
    release = facts.get("release") or ""
    distribute = facts.get("distribute") or ""

    # title / subtitles
    headline = facts.get("headline", "")
    title = _strip_end_punctuation(headline.rstrip())
    subtitles_raw = facts.get("subtitles") or []
    subtitles = []
    for st in subtitles_raw:
        cleaned = _clean_subtitle(st)
        if cleaned:
            subtitles.append(cleaned)
    if len(subtitles) > 2:
        subtitles = subtitles[:2]

    # 블록 type
    bt = _body_type_for(m)

    body = []
    missing = []
    warnings = []

    # 본문 구성 (보도자료·보도참고자료)
    if is_press or kind == "보도참고자료":
        lead_text = facts.get("lead", "")
        who = facts.get("who", "")
        when = facts.get("when", "")
        what = facts.get("what", "")

        if lead_text and lead_text.strip():
            body.append({"type": bt, "text": lead_text.strip()})
        elif who and what:
            if not what.rstrip().endswith("다"):
                missing.append("what은 '~한다/~했다'로 끝나는 서술어 절로")
            lead = _build_lead(who, when, what, _josa)
            body.append({"type": bt, "text": lead})
        elif not lead_text:
            if not who or not what:
                missing.append("lead 또는 who·what")

        # background
        bg = facts.get("background", [])
        if isinstance(bg, str):
            bg = [bg]
        bg = [b.strip() for b in bg if b and b.strip()]
        if bt == "p" and bg:   # 기사형(문단) 기관: 배경 문장들은 한 문단으로 이어 쓴다(실물 보도자료 문단은 2~3문장)
            body.append({"type": bt, "text": " ".join(bg)})
        else:
            for b in bg:
                body.append({"type": bt, "text": b})

        # points
        for pt in facts.get("points", []):
            if isinstance(pt, str):
                if pt and pt.strip():
                    body.append({"type": bt, "text": pt.strip()})
            elif isinstance(pt, dict):
                txt = (pt.get("text", "") or "").strip()
                det = [d.strip() for d in (pt.get("details", []) or []) if d and d.strip()]
                if bt == "p" and txt:   # 기사형 기관: 세부 문장은 ○ 줄로 쪼개지 않고 같은 문단에 이어 쓴다
                    body.append({"type": bt, "text": " ".join([txt] + det)})
                else:
                    if txt:
                        body.append({"type": bt, "text": txt})
                    for d in det:
                        body.append({"type": "l2", "text": d})
                if pt.get("note"):
                    body.append({"type": "note", "text": pt["note"].strip()})

        # plan
        plan = facts.get("plan", [])
        if isinstance(plan, str):
            plan = [plan]
        for p in plan:
            if p and p.strip():
                body.append({"type": bt, "text": p.strip()})

        # quote (본문 맨 끝)
        quote = facts.get("quote")
        if isinstance(quote, dict) and quote.get("speaker") and quote.get("text"):
            speaker = quote.get("speaker", "")
            texts = quote.get("text", [])
            if isinstance(texts, str):
                texts = [texts]
            verb = quote.get("verb", "말했다")
            if texts:
                body.append({"type": bt, "text": _make_quote_block(speaker, texts, verb, _josa)})
    else:
        # 설명자료·해명자료: issue → position → grounds
        issue = facts.get("issue", "")
        position = facts.get("position", "")
        grounds = facts.get("grounds", [])

        if issue:
            body.append({"type": bt, "text": issue.strip()})
        else:
            missing.append("issue(문제 사안 — 보도 내용 요약)")
        if position:
            body.append({"type": bt, "text": position.strip()})
        else:
            missing.append("position(입장)")
        for g in grounds or []:
            if g and g.strip():
                body.append({"type": bt, "text": g.strip()})

        # quote (설명·해명도 본문 맨 끝)
        quote = facts.get("quote")
        if isinstance(quote, dict) and quote.get("speaker") and quote.get("text"):
            speaker = quote.get("speaker", "")
            texts = quote.get("text", [])
            if isinstance(texts, str):
                texts = [texts]
            verb = quote.get("verb", "말했다")
            if texts:
                body.append({"type": bt, "text": _make_quote_block(speaker, texts, verb, _josa)})

    # appendix
    appendix = []
    appx_items = facts.get("appendix", [])
    appx_idx = 0
    for ap in appx_items or []:
        ap = dict(ap) if isinstance(ap, dict) else {}
        heading = ap.get("heading", "")
        items = ap.get("items", [])
        rows = ap.get("rows")
        body_blocks = ap.get("body")
        appx_title = f"참고 {appx_idx + 1}"
        appx_idx += 1
        if body_blocks is not None:
            # body가 이미 있으면 그대로
            appendix.append({"title": appx_title, "heading": heading, "body": body_blocks})
        elif items:
            appendix.append({"title": appx_title, "heading": heading,
                             "body": [{"type": "l1", "text": str(it)} for it in items]})
        elif rows is not None:
            appendix.append({"title": appx_title, "heading": heading,
                             "body": [{"type": "caption", "text": heading},
                                      {"type": "table", "rows": [list(r) for r in rows]}]})
        else:
            # heading만 있는 경우 빈 body
            appendix.append({"title": appx_title, "heading": heading, "body": []})

    # numbers → appendix 맨 뒤
    numbers = facts.get("numbers", [])
    body_text = " ".join(b.get("text", "") for b in body)
    if numbers and all(str(n.get("value") or "") in body_text for n in numbers) and not facts.get("numbers_heading"):
        numbers = []   # 본문에 이미 다 나온 숫자는 '주요 수치' 참고 표로 되풀이하지 않는다
    if numbers:
        nheading = facts.get("numbers_heading") or "주요 수치"
        # basis가 모두 비었는지 확인 → 2열 또는 3열
        all_blank_basis = all(not n.get("basis") for n in numbers)
        header = ["구분", "수치"] if all_blank_basis else ["구분", "수치", "기준·비교"]
        rows = [header]
        for i, n in enumerate(numbers):
            item = str(n.get("item") or "")
            value = str(n.get("value") or "")
            unit = str(n.get("unit") or "")
            basis = str(n.get("basis") or "")
            row = [item, f"{value}{unit}"]
            if not all_blank_basis:
                row.append(basis)
            rows.append(row)
            if not unit:
                warnings.append(f"numbers[{i}] '{item}' 단위 없음 — 건·명·원·% 등")
        appendix.append({"title": f"참고 {appx_idx + 1}", "heading": nheading,
                         "body": [{"type": "caption", "text": nheading},
                                  {"type": "table", "rows": rows}]})

    # contact
    contact = facts.get("contact")
    contact_struct = _contact_to_struct(contact) if isinstance(contact, dict) else {"dept": "", "people": []}
    if not contact or not contact.get("people"):
        missing.append("contact(담당 부서·책임자·담당자·전화)")

    # missing 체크
    if not title:
        missing.append("headline(제목)")
    if not release:
        missing.append("release(보도시점)")

    # 부제 경고
    if len(subtitles_raw) > 2:
        raw_count = len([s for s in subtitles_raw if _clean_subtitle(s)])
        if raw_count > 2:
            warnings.append("부제는 2개까지 — 앞 2개만 넣음")

    # 구조 조립
    structure = {
        "release": release,
        "distribute": distribute,
        "title": title,
        "subtitles": subtitles,
        "body": body,
        "appendix": appendix,
        "contact": contact_struct,
    }
    if not is_press:
        structure["kind"] = kind

    # 점검 추가
    ck_warnings = check(structure, "press_release", "standard", m)[2]
    warnings = warnings + ck_warnings

    next_msg = (f"메모에 없는 사실을 더하지 말고 문장을 다듬은 뒤 "
                f"check_structure(structure, 'press_release', ministry='{m}') → "
                f"build_document(structure, 'press_release', ministry='{m}')")
    return {
        "structure": structure,
        "doc_type": "press_release",
        "ministry": m,
        "missing": missing,
        "warnings": warnings,
        "blanks": _document_blanks(structure, "press_release"),
        "next": next_msg,
    }
