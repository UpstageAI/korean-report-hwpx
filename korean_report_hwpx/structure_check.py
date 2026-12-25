"""구조 JSON 점검·정규화(파일을 만들기 전에 보는 것). server.py에서 옮김(동작 그대로)."""
from copy import deepcopy
import json
import re
from pathlib import Path

from . import http_security, letter_forms
from .doctype import PRESS_GUIDE, _is_letter, _norm_type
from .engine import annex4 as A4
from .engine import minutes as M
from .engine import official as O
from .engine import plans as PL
from .engine import report as RP
from .structure_limits import MAX_BYTES, validate_structure

_TEXT_TYPES_PRESS = ("p", "l1", "l2", "l3")  # 본문 문장 블록 유형


def _contact_warnings(contact):
    """보도자료 담당 표에 들어가지 않는 입력을 알린다(모르는 키는 조용히 빠지고 자리표시로 채워지기 때문)."""
    if not contact:
        return []
    if not isinstance(contact, dict):
        return ['contact는 {"dept": 부서, "people": [[구분, 직위, 성명, 전화], ...]} 형식 — 지금 입력은 담당 표에 들어가지 않음']
    out = []
    unknown = [str(k) for k in contact if k not in ("dept", "people")]
    if unknown:
        out.append(f'contact: 알 수 없는 항목({", ".join(unknown)})은 담당 표에 들어가지 않음 — '
                   '{"dept": 부서, "people": [[구분, 직위, 성명, 전화], ...]} 형식으로 적을 것')
    return out


# ── 점검·정규화 ──
TEXT_TYPES = ("h", "l1", "l2", "l3", "note", "ref", "p", "plain", "caption")
ALL_TYPES = TEXT_TYPES + ("table", "box", "image", "photos")
LEAD = re.compile(r"^[\s\u3000]*(?:(?![○〇]{2})[○〇ㅇ◦∘•●·‧*]+[\s\u3000]+|[\-‐–—―]+[\s\u3000]*|[□■◆◇❍▪▶►☞※]+[\s\u3000]*)+")   # ○○부 같은 가림 표기(○ 2개 이상)는 남김
LETTER_LEAD = re.compile(LEAD.pattern.replace("●·‧*", "●·‧"))
DASH = re.compile(r"[‐–—―]")
VERB_END = re.compile(r"(니다|했다|한다|이다|된다|있다|없다|였다|밝혔다)\.?\s*(붙임\s?\d+|참고\s?\d+)?\s*$")


def _walk(structure):
    for k, b in enumerate(structure.get("body") or []): yield f"body[{k}]", b
    for a, ap in enumerate(structure.get("appendix") or []):
        for k, b in enumerate(ap.get("body") or []): yield f"appendix[{a}].body[{k}]", b


def _block_shape_error(where, b, t):
    """body 항목이 문자열 등 객체가 아닐 때 — 기대 형태를 적은 한국어 오류 문구(스택 추적 대신)."""
    kinds = "l1~l6(1.·가.·1)·가)·(1)·(가) 자동 번호)·table·lines" if _is_letter(t) else "h·l1·l2·l3·note·ref·caption·table"
    if t == "report": kinds = kinds.replace("l3·", "l3·l4·")
    shown = json.dumps(b, ensure_ascii=False)[:40]
    return (f"{where}: body 항목은 {{\"type\": ..., \"text\": ...}} 객체여야 함(받은 값: {type(b).__name__} {shown}). "
            f"type은 {kinds}. 예: [{{\"type\": \"l1\", \"text\": \"...\"}}, {{\"type\": \"l2\", \"text\": \"...\"}}] — get_writing_guide(doc_type='{t}')의 schema·example 참고")


def _normalize(structure, t):
    """기호·대시·앞 공백 제거, 블록 형식 검증. (정리된 구조, 고칠 점) 반환. 원본은 바꾸지 않는다."""
    remote = http_security.current_http.get() is not None
    validate_structure(structure or {}, check_image=http_security.asset_path if remote else None)
    s = json.loads(json.dumps(structure or {})); w = []
    if not isinstance(s.get("body", []), list):
        raise ValueError(f"body는 블록 배열이어야 함(받은 값: {type(s['body']).__name__}) — get_writing_guide(doc_type='{t}')의 schema 참고")
    if not (s.get("title") or "").strip(): w.append("title(제목)이 비어 있음")
    elif len(s["title"]) > 40: w.append(f"제목이 깁니다({len(s['title'])}자) — 40자 안쪽 권장(긴 제목은 두 줄·축소됨)")
    s.setdefault("body", [])
    if not s["body"]: w.append("body가 비어 있음")
    letter = _is_letter(t)
    deep_items = ()
    if letter or (t == "report" and s.get("outline_numbering") is True):
        deep_items = ("l4", "l5", "l6")
    elif t == "report":
        deep_items = ("l4",)
    text_types = TEXT_TYPES + deep_items
    all_types = text_types + ("table", "lines") if letter else ALL_TYPES + deep_items
    lead_pattern = LETTER_LEAD if letter else LEAD
    for where, b in _walk(s):
        if not isinstance(b, dict):
            raise ValueError(_block_shape_error(where, b, t))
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
            elif t == "report":
                try:
                    RP.normalize_table_grid(b["rows"])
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
        word = "참고" if t == "press_release" else "붙임"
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
    if t == "press_release":
        if not s.get("release"): w.append("release(보도시점)가 비어 있음 — 원고에 없으면 그대로 두어도 됨")
        w.extend(_contact_warnings(s.get("contact")))
    return s, w


def _press_release_checks(s, ministry):
    """보도자료 작성 점검 E1~E18. warnings 목록에 [작성] 접두어로 추가."""
    CK = PRESS_GUIDE["check"]
    body = s.get("body") or []
    # 본문 문장 블록: type이 p·l1·l2·l3인 블록 (순서 유지)
    text_blocks = [(i, b) for i, b in enumerate(body) if b.get("type") in _TEXT_TYPES_PRESS]
    return _press_lead_checks(s, ministry, CK, text_blocks) + _press_title_checks(s, CK) + _press_wording_checks(s, CK, text_blocks)


def _press_lead_checks(s, ministry, CK, text_blocks):
    """E1~E6: 리드(누가·언제·완결·길이·인용)와 인용 문단의 위치."""
    w = []
    # 리드: 본문 문장 블록 중 type이 p 또는 l1인 첫 블록의 text
    lead_block = None
    for i, b in text_blocks:
        if b.get("type") in ("p", "l1"):
            lead_block = b
            break
    lead = lead_block.get("text", "") if lead_block else ""
    kind = s.get("kind", "보도자료")
    is_explanation = kind in ("설명자료", "해명자료")

    # E1: 리드 누가 — ministry가 비면 who_regex만 사용
    if not is_explanation and lead:
        window = lead[:CK["who_window"]]
        if not ministry:
            if not re.search(CK["who_regex"], window):
                w.append("[작성] 리드(첫 문단) 앞부분에 '누가'(기관·기관장)가 없음 — '○○부(장관 ○○○)는 …'처럼 시작 (G20 39)")
        else:
            if (ministry not in window
                    and CK["ministry_short"].get(ministry, "") not in window
                    and not re.search(CK["who_regex"], window)):
                w.append("[작성] 리드(첫 문단) 앞부분에 '누가'(기관·기관장)가 없음 — '○○부(장관 ○○○)는 …'처럼 시작 (G20 39)")

    # E2: 리드 언제
    if not is_explanation and lead:
        if not re.search(CK["when_regex"], lead):
            w.append("[작성] 리드에 '언제'(날짜·시행일·기간)가 없음 — 예: '10월 28일(수)', '11월 2일부터' (G20 39)")

    # E3: 리드 완결
    if not is_explanation and lead:
        lead_stripped = lead.rstrip()
        # 끝의 "참고 N" 제거 후 확인
        lead_clean = re.sub(r"\s*참고\s*\d+\s*$", "", lead_stripped)
        if not lead_clean.endswith("다.") and not lead_clean.endswith("다"):
            w.append("[작성] 리드는 '~한다/~했다'로 끝나는 완결 문장으로 (G20 54)")

    # E4: 리드 길이
    if not is_explanation and lead:
        if len(lead) > CK["lead_max"]:
            w.append(f"[작성] 리드가 깁니다({len(lead)}자) — 누가·언제·무엇만 한 문장으로, 세부는 다음 문단 (G20 38)")

    # E5: 리드 인용
    if not is_explanation and lead:
        if re.search(CK["quote_regex"], lead):
            w.append("[작성] 리드에 인용문 — 리드는 사실만, 인용은 본문 끝으로 (G20 38~39)")

    # E6: 인용 위치
    if not is_explanation:
        # 인용 블록 찾기: 본문 문장 블록 중 quote_regex 매치 + quote_verbs 중 하나 포함
        quote_blocks = []
        for i, b in text_blocks:
            txt = b.get("text", "")
            if re.search(CK["quote_regex"], txt):
                for verb in CK["quote_verbs"]:
                    if verb in txt:
                        quote_blocks.append(i)
                        break
        if quote_blocks:
            last_qi = quote_blocks[-1]
            # 마지막 인용 블록 뒤에 본문 문장 블록이 3개 이상
            after_count = sum(1 for i, _ in text_blocks if i > last_qi)
            if after_count >= 3:
                w.append("[작성] 인용 문단은 본문 끝(마지막~끝에서 셋째 문단)에 둔다 (말뭉치: 끝 세 문단 안 88%)")
    return w


def _press_title_checks(s, CK):
    """E7~E9: 제목의 과장 낱말·마침표, 부제 수."""
    w = []
    # E7: 제목 과장
    title = s.get("title", "")
    if title:
        for hw in CK["hype_words"]:
            if hw in title:
                w.append(f"[작성] 제목의 '{hw}' — 본문에 비교 기준·근거가 있는지 확인 (말뭉치·G20 33)")

    # E8: 제목 마침표
    if title and title.endswith("."):
        w.append("[작성] 제목 끝에 마침표를 찍지 않는다")

    # E9: 부제 수
    subtitles = s.get("subtitles") or []
    if len(subtitles) > CK["subtitle_max_count"]:
        w.append(f"[작성] 부제는 1개가 가장 좋고 2개를 넘기지 않는다 (G20 36)")
    return w


def _press_wording_checks(s, CK, text_blocks):
    """E10~E18: 숫자 단위, 외국 문자·약어, 쉬운 말, 권위적 표현, 종결 어미, 긴 문장."""
    w = []
    title = s.get("title", "")
    subtitles = s.get("subtitles") or []
    # E10: 숫자 단위 — _check_number_units에서 문서 최대 3개, 블록마다 1개 처리
    unit_warnings = _check_number_units(s, CK)
    w.extend(unit_warnings)

    # E11: 단위 띄어쓰기 — 본문 문장 블록과 note 대상, 매치마다
    unit_space_hits = []
    for _, b in text_blocks:
        txt = b.get("text", "")
        m = re.search(CK["unit_space_regex"], txt)
        if m and len(unit_space_hits) < 3:
            unit_space_hits.append(m)
    # note 블록도 대상
    for _, b in _walk(s):
        if b.get("type") == "note":
            txt = b.get("text", "")
            m = re.search(CK["unit_space_regex"], txt)
            if m and len(unit_space_hits) < 3:
                unit_space_hits.append(m)
    for m in unit_space_hits:
        matched = m.group(0)
        # 정규화 예시: 숫자와 단위 사이에 공백 추가
        norm = re.sub(r"(\d[\d,.]*[천만억조]*)\s*([가-힣]+)", r"\1 \2", matched)
        w.append(f"[작성] 단위는 띄어 쓴다: '{matched}' → '{norm}' (G11 32~33, H22 66)")

    # E12: 외국 문자 먼저
    foreign_hits = []
    check_texts = [title] + (subtitles or []) + [b.get("text", "") for _, b in text_blocks]
    for txt in check_texts:
        if txt and re.search(CK["foreign_first_regex"], txt) and len(foreign_hits) < 3:
            foreign_hits.append(txt)
    for txt in foreign_hits:
        w.append(f"[작성] 외국 문자는 한글을 먼저 쓰고 괄호 안에: '{txt}' (국어기본법 제14조, G20 63)")

    # E13: 약어 풀이 — 약어별 첫 등장만 확인, 괄호 안 첫 등장은 경고 제외
    if text_blocks:
        joined = "".join(b.get("text", "") for _, b in text_blocks)
        acronym_hits = []
        seen_acronyms = set()
        for m in re.finditer(CK["acronym_regex"], joined):
            if len(acronym_hits) >= 3:
                break
            acr = m.group(0)
            if acr in CK["replace_words"] or acr in seen_acronyms:
                continue  # E14가 다루거나 이미 첫 등장 처리한 약어 제외
            pos = m.start()
            before = joined[:pos]
            # 닫히지 않은 "("가 없고 바로 뒤가 "("도 아님 → 괄호 안이 아님
            is_outside = (before.count("(") == before.count(")") and
                          not (pos < len(joined) and joined[pos] == "("))
            if is_outside:
                acronym_hits.append(acr)
            seen_acronyms.add(acr)  # 첫 등장 처리 완료 (괄호 안이든 밖이든)
        for acr in acronym_hits:
            w.append(f"[작성] '{acr}' 첫 등장에 한글 풀이 없음 — '인공지능(AI)'처럼 한글(약어)로 (G20 63)")

    # E14: 쉬운 말
    replace_hits = []
    for txt in [title] + (subtitles or []) + [b.get("text", "") for _, b in text_blocks] + \
               [b.get("text", "") for _, b in _walk(s) if b.get("type") == "note"]:
        if not txt:
            continue
        for rw, replacement in CK["replace_words"].items():
            if rw in txt:
                src = CK["replace_sources"].get(rw, CK["replace_sources"].get("_default", "G20 108~109"))
                w.append(f"[작성] '{rw}' → '{replacement}' ({src})")
                replace_hits.append(rw)

    # E15: 권위적 표현
    auth_hits = []
    for _, b in text_blocks:
        txt = b.get("text", "")
        for auth_word, suggestion in CK["authoritarian"].items():
            if auth_word in txt and len(auth_hits) < 3:
                w.append(f"[작성] 권위적 표현 '{auth_word}' → '{suggestion}' (G11 53)")
                auth_hits.append(auth_word)

    # E16: 종결 혼용
    has_nida = False
    has_da = False
    for _, b in text_blocks:
        txt = b.get("text", "")
        # 인용 부분 제거
        txt_no_quote = re.sub(r"[“\"][^”\"]{8,}[”\"]|[\"][^\"]{8,}[\"]", "", txt)
        if "니다." in txt_no_quote:
            has_nida = True
        # "다."로 끝나는 문장 확인 (명사형 종결 아님)
        if re.search(r"[다]\.(?:\s|$)", txt_no_quote) and "니다." not in txt_no_quote:
            has_da = True
    if has_nida and has_da:
        w.append("[작성] '-다'와 '-습니다' 혼용 — 한 가지로 (G20 55, G11 65)")

    # E17: 명사형 종결
    noun_end_hits = []
    for _, b in text_blocks:
        if b.get("type") not in ("p", "l1"):
            continue
        txt = b.get("text", "").strip()
        if re.search(r"(함|임|됨|음|예정|필요)\.?$", txt) and len(noun_end_hits) < 3:
            noun_end_hits.append(txt)
    for txt in noun_end_hits:
        tail = txt[-12:] if len(txt) >= 12 else txt
        w.append(f"[작성] 명사형 종결 — '-다'로 끝낸다: '…{tail}' (G20 55)")

    # E18: 긴 문장
    long_sent_hits = []
    for _, b in text_blocks:
        txt = b.get("text", "")
        # "다."로 문장 분리
        sentences = re.split(r"(?<=다\.)\s+", txt)
        for sent in sentences:
            if len(sent) > CK["sentence_max"] and len(long_sent_hits) < 3:
                long_sent_hits.append(sent)
    for sent in long_sent_hits:
        w.append(f"[작성] 문장이 깁니다({len(sent)}자) — 3줄(약 150자) 안쪽으로 끊는다 (G20 56)")
    return w


def _check_number_units(s, CK):
    """E10 숫자 단위 점검. 본문 문장 블록과 note 블록의 text 대상."""
    w = []
    body = s.get("body") or []
    text_blocks = []
    for b in body:
        if b.get("type") in _TEXT_TYPES_PRESS or b.get("type") == "note":
            text_blocks.append(b.get("text", ""))
    # appendix의 note도 포함
    for ap in s.get("appendix") or []:
        for b in ap.get("body") or []:
            if b.get("type") == "note":
                text_blocks.append(b.get("text", ""))
    if not text_blocks:
        return w

    hit_count = 0
    block_hit = set()
    for txt in text_blocks:
        if hit_count >= 3:
            break
        # 블록마다 최대 1개(block_hit)
        # 숫자 토큰 찾기
        for m in re.finditer(r"(?<![\w.,’'‘])(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", txt):
            if hit_count >= 3 or id(txt) in block_hit:
                break
            token = m.group(0)
            # 정수부가 한 자리이고 쉼표·소수점이 없으면 건너뜀
            if len(token) == 1 and "," not in token and "." not in token:
                continue
            start = m.start()
            end = m.end()
            rest = txt[end:]
            # 토큰 바로 앞 글자가 제·-·–·~·∼·/·: 중 하나이면 건너뜀
            if start > 0:
                prev_char = txt[start - 1]
                if prev_char in "제-–~∼/:":
                    continue
            r = rest.lstrip(" ")
            # 정상(건너뜀) 조건 확인
            if _is_unit_ok(rest, r, CK):
                continue
            # 그 밖 → 경고
            if hit_count < 3 and id(txt) not in block_hit:
                hit_count += 1
                block_hit.add(id(txt))
                ctx_start = max(0, start - 8)
                ctx_end = min(len(txt), end + 8)
                ctx = txt[ctx_start:ctx_end]
                w.append(f"[작성] 숫자 뒤 단위 없음: '{ctx}' — 건·명·원·% 등 단위를 붙인다 (G11 32, 말뭉치)")
    return w


def _is_unit_ok(rest, r, CK):
    """숫자를 건너뛰어야 하는 경우(정상)인지 확인."""
    # units 중 하나로 시작하면 정상
    for u in sorted(CK["units"], key=len, reverse=True):
        if r.startswith(u):
            return True
    # 첫 글자가 라틴 문자(A-Z, a-z) 또는 단위 기호
    if r and (('A' <= r[0].upper() <= 'Z') or r[0] in "%℃㎡㎢㎞㎏"):
        return True
    # rest[0]이 :·~·∼·-·–·/·(`` ` ``·`(`·`)`·×) 중 하나
    if rest and rest[0] in r":~∼-–/·`()×":
        return True
    # rest가 "."로 시작하고 그다음이 (공백 뒤)숫자 또는 "("
    if rest.startswith("."):
        after_dot = rest[1:].lstrip()
        if after_dot and (after_dot[0].isdigit() or after_dot[0] == "("):
            return True
    # rest가 ","로 시작하고 바로 다음 글자가 숫자
    if rest.startswith(",") and len(rest) > 1 and rest[1].isdigit():
        return True
    return False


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


def _style_warnings(s, t, style="standard"):
    w = []; prev = None
    rank = {"l1": 0, "l2": 1, "l3": 2}
    if t == "report": rank["l4"] = 3
    for where, b in _walk(s):
        typ, txt = b.get("type"), (b.get("text") or "")
        if where.endswith("[0]") and where.startswith("appendix"): prev = None
        if typ in rank:
            if prev is not None and rank[typ] - rank[prev] > 1: w.append(f"{where}: 계층 건너뜀({prev} 다음 {typ})")
            if prev is None and typ == "l3": w.append(f"{where}: 첫 계층 항목이 '-'(l3)임")
            if prev is None and typ == "l4": w.append(f"{where}: 상위 소항목(l3) 없이 세항목(l4)이 시작됨")
            prev = typ
        elif typ == "h": prev = None
        if typ == "l1" and style != "simplified":
            n = _count_sentences(txt)
            if n >= 2: w.append(f"{where}: □(l1)는 두괄식 한 문장 — 문장이 {n}개")
        if t == "report" and style != "simplified" and typ in rank and VERB_END.search(txt):
            w.append(f"{where}: 명사형 종결(~함·~임·~ 예정)이 아님: '…{txt.strip()[-12:]}'")
        # simplified 모드: 표 병합 점검
        if style == "simplified" and typ == "table":
            rows = b.get("rows") or []
            for ri, r in enumerate(rows):
                for ci, cell in enumerate(r):
                    if isinstance(cell, dict) and cell.get("merge"):
                        w.append(f"{where}: 표 셀 병합 사용 — 간소화 모드는 병합 금지, 같은 값을 행마다 반복할 것")
    return w


def _check_simplified_structure(s, t):
    """간소화 모드 전용 점검: 번호 수준 건너뜀, 표 제목 누락, 5단계 초과, 병합 사용."""
    w = []
    rank = {"h": 0, "l1": 1, "l2": 2, "l3": 3}
    if t == "report": rank["l4"] = 4
    max_level = 0
    prev_level = None
    for where, b in _walk(s):
        typ = b.get("type")
        if typ in rank:
            level = rank[typ]
            max_level = max(max_level, level)
            if prev_level is not None and level > prev_level + 1:
                w.append(f"{where}: 번호 수준 건너뜀({prev_level}단계 다음 {level}단계) — 간소화 모드는 Ⅰ.→1.→가.→1)→가) 순서 준수")
            prev_level = level
        elif typ == "h":
            prev_level = 0
        elif typ == "table":
            rows = b.get("rows") or []
            for ri, r in enumerate(rows):
                for ci, cell in enumerate(r):
                    if isinstance(cell, dict) and cell.get("merge"):
                        w.append(f"{where}: 표 셀 병합 사용 — 간소화 모드는 병합 금지, 같은 값을 행마다 반복할 것")
    if max_level > 4:
        w.append(f"간소화 모드: 5단계({max_level}단계) 초과 — 간소화 모드는 Ⅰ.→1.→가.→1)→가) 4단계까지만 지원")
    return w   # 표 제목은 _normalize가 본다


_APPROVAL_SHAPE = ("approval 형태: {drafter: {title, name, mark:'★'|'⊙'|''}, reviewers: [{title, name, opinion:bool}], "
                   "approver: {title, name}, coordinators: [{title}]} — get_writing_guide(doc_type='official')의 example_official 참고")


def _validate_decision(appr, label):
    """전결·대결 표시와 서명 날짜(시행규칙 제7조①~④) 입력 검증."""
    approver = appr.get("approver") or {}
    values = O._common().get("approval_table", {}).get("decision_values", [])
    decision = approver.get("decision")
    if decision not in (None, "") and decision not in values:
        raise ValueError(f"{label} approval.approver.decision은 {'|'.join(repr(v) for v in values)}만 허용(시행규칙 제7조②③): {decision}")
    if approver.get("date") is not None and not isinstance(approver["date"], str):
        raise ValueError(f"{label} approval.approver.date는 서명 날짜 문자열이어야 함(시행규칙 제7조①)")
    absent = appr.get("absent_approver")
    if absent in (None, "", {}):
        return
    if not isinstance(absent, dict) or not isinstance(absent.get("title"), str) or not absent["title"].strip():
        raise ValueError(f"{label} approval.absent_approver는 {{title}} 객체여야 함 — 위임전결 사항을 대결할 때 전결권자의 직위(시행규칙 제7조③)")
    if decision != "대결":
        raise ValueError(f"{label} approval.absent_approver는 approver.decision이 '대결'일 때만 쓴다"
                         "(전결권자 서명란에 '전결', 대결한 사람 서명란에 '대결' — 시행규칙 제7조③)")


def _validate_approval(appr, *, required, internal_report=False):
    label = "내부결재 보고서" if internal_report else "기안문"
    shape = ("approval 형태: {drafter: {title, name}, reviewers: [{title, name}], approver: {title, name}}"
             if internal_report else _APPROVAL_SHAPE)
    if not isinstance(appr, dict):
        raise ValueError(f"{label} approval은 객체여야 함(받은 값: {type(appr).__name__}) — {shape}")

    def validate_role(key, role):
        if not isinstance(role, dict) or not isinstance(role.get("title", ""), str):
            raise ValueError(f"{label} approval.{key}는 직위와 이름을 나눈 객체여야 함"
                             f"(받은 값: {json.dumps(role, ensure_ascii=False)[:40]}) — {shape}")
        if internal_report and role.get("name") is not None and not isinstance(role["name"], str):
            raise ValueError(f"{label} approval.{key}.name은 성명 문자열이어야 함 — {shape}")

    for key, role_label in (("drafter", "기안자"), ("approver", "결재권자")):
        if required and not appr.get(key):
            raise ValueError(f"{label} approval.{key}({role_label}) 누락 — {shape}")
        validate_role(key, appr.get(key, {}))

    if not internal_report:
        _validate_decision(appr, label)
    reviewers = appr.get("reviewers", [])
    if not internal_report:
        reviewers = reviewers or []
    if not isinstance(reviewers, list) or not all(isinstance(role, dict) for role in reviewers):
        raise ValueError(f"{label} approval.reviewers는 객체의 목록이어야 함"
                         f"(받은 값: {json.dumps(reviewers, ensure_ascii=False)[:40]}) — {shape}")
    if internal_report:
        for i, role in enumerate(reviewers):
            validate_role(f"reviewers[{i}]", role)


def _valid_disclosure(value):
    """공개 구분: 공개 | 부분공개 | 비공개. 부분공개·비공개는 뒤에 비공개 사유 호 번호를 괄호로 붙일 수 있다."""
    rule = O._common().get("footer_lines", {})
    values = rule.get("disclosure_values", [])
    reason = rule.get("disclosure_reason", {})
    if not isinstance(value, str):
        return False
    if value in values:
        return True
    return any(re.fullmatch(re.escape(base) + reason.get("pattern", ""), value) for base in reason.get("applies_to", []))


def _validate_review_marks(s):
    """검토 생략 사유(영 제9조①)와 다른 의견(영 제9조③④, 시행규칙 제6조③) 입력 검증."""
    appr = s.get("approval") or {}
    for i, role in enumerate(appr.get("reviewers") or []):
        reason = role.get("absent_reason")
        if reason in (None, ""):
            continue
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"기안문 approval.reviewers[{i}].absent_reason은 검토를 생략한 사유 문자열이어야 함(예: '출장' — 영 제9조①)")
        if str(role.get("name") or "").strip() or role.get("opinion"):
            raise ValueError(f"기안문 approval.reviewers[{i}]: absent_reason은 검토를 생략한 검토자에게만 쓴다 — name·opinion과 함께 쓸 수 없음(영 제9조①)")
    if s.get("as_dispatch") is not None and not isinstance(s["as_dispatch"], bool):
        raise ValueError("기안문 as_dispatch는 true 또는 false여야 함")
    for i, role in enumerate(appr.get("coordinators") or []):
        if isinstance(role, dict) and role.get("opinion") is not None and not isinstance(role["opinion"], bool):
            raise ValueError(f"기안문 approval.coordinators[{i}].opinion은 true 또는 false여야 함")
    opinions = s.get("opinions")
    if opinions in (None, "", []):
        return
    if not isinstance(opinions, list) or not all(
            isinstance(o, dict) and all(isinstance(o.get(k), str) and o[k].strip() for k in ("text", "by")) for o in opinions):
        raise ValueError("기안문 opinions는 [{text: 의견 내용, by: 의견을 낸 사람의 소속·직위·성명}] 목록이어야 함(영 제9조③④)")


def _validate_sender_acting(s):
    """발신 명의의 권한대행·직무대리 표시(시행규칙 제10조, 제11조③) 입력 검증."""
    acting = s.get("sender_acting")
    if acting in (None, "", {}):
        return
    rule = O._common().get("sender_acting", {})
    values = rule.get("values", [])
    shape = "sender_acting 형태: {type: " + "|".join(repr(v) for v in values) + ", title: 대행하는 사람의 직위, name: 성명(선택)}"
    if not isinstance(acting, dict) or any(not isinstance(acting.get(k) or "", str) for k in ("type", "title", "name")):
        raise ValueError(f"기안문 sender_acting은 객체여야 함 — {shape}")
    kind = (acting.get("type") or "").strip()
    if kind not in values:
        raise ValueError(f"기안문 sender_acting.type은 {'|'.join(repr(v) for v in values)}만 허용(시행규칙 제10조): {kind} — {shape}")
    if not (acting.get("title") or "").strip() and kind not in rule.get("without_title", []):
        raise ValueError("기안문 sender_acting.title 누락 — 권한대행은 대행하는 사람의 직위를 적어야 함(시행규칙 제10조). "
                         "title 없이 쓰는 것은 보조기관·보좌기관의 '직무대리'뿐(제11조③)")
    if not str(s.get("sender") or "").strip():
        raise ValueError("기안문 sender_acting은 발신 명의(sender)와 함께 쓴다(시행규칙 제10조)")


def _validate_official(structure, required=True):
    """기안문 구조 필수 검증: 필수 키, to·disclosure 허용값, 결재란 drafter·approver 필수, attachments 문자열 목록.
    위반 시 Exception 발생 (check_structure 테스트용)."""
    s = structure or {}
    # 필수 키
    for key in (("org", "to", "title", "sender", "approval") if required else ()):
        if not s.get(key) and not (key == "sender" and O.internal_without_sender(s)):
            raise ValueError(f"기안문 필수 필드 누락: {key}")
    # to 허용값
    to = s.get("to") or ""
    if to not in ("내부결재", "수신자 참조") and not (to.endswith("장관") or to.endswith("청장") or to.endswith("과장") or "(" in to):
        pass  # to는 자유 형식도 허용 — 수신자 참조/내부결재 이외는 값 자체 허용
    # disclosure 허용값
    disclosure = (s.get("contact") or {}).get("disclosure", "")
    if disclosure and not _valid_disclosure(disclosure):
        raise ValueError("disclosure는 '공개'|'부분공개'|'비공개'만 허용(부분공개·비공개는 '비공개(5)'처럼 "
                         f"정보공개법 제9조제1항 각 호의 번호를 괄호로 붙일 수 있음): {disclosure}")
    fmt = s.get("page_number_format")
    formats = O._common().get("page_number", {}).get("formats", [])
    if fmt not in (None, "") and fmt not in formats:
        raise ValueError(f"page_number_format은 {'|'.join(repr(v) for v in formats)}만 허용(시행규칙 제18조): {fmt}")
    seal = s.get("seal_omission")
    seal_values = O._common().get("seal_omission", {}).get("values", [])
    if seal not in (None, "") and seal not in seal_values:
        raise ValueError(f"seal_omission은 {'|'.join(repr(v) for v in seal_values)}만 허용(시행규칙 제11조④): {seal}")
    _validate_sender_acting(s)
    if seal and O.internal_without_sender(s):
        raise ValueError("seal_omission은 발신 명의가 있는 문서에만 쓴다 — 내부결재문서는 발신 명의를 표시하지 않음(영 제13조③)")
    appr = s.get("approval") or {}
    _validate_approval(appr, required=required)
    coords = appr.get("coordinators") or []
    if not isinstance(coords, list) or not all(isinstance(role, dict) for role in coords):
        raise ValueError(f"기안문 approval.coordinators는 {{title}} 객체의 목록이어야 함(받은 값: {json.dumps(coords, ensure_ascii=False)[:40]}) — {_APPROVAL_SHAPE}")
    _validate_review_marks(s)
    split = s.get("split_by_recipient")
    if split is not None and not isinstance(split, bool):
        raise ValueError("기안문 split_by_recipient는 true 또는 false여야 함")
    if split:
        recipients = s.get("recipients")
        if to != "수신자 참조" or not isinstance(recipients, list) or not recipients or not all(isinstance(r, str) and r.strip() for r in recipients):
            raise ValueError("기안문 split_by_recipient는 to가 '수신자 참조'이고 recipients에 수신자명이 하나 이상 있을 때만 쓴다(영 제12조②)")
        if len({r.strip() for r in recipients}) != len(recipients):
            raise ValueError("기안문 split_by_recipient: recipients에 같은 수신자가 두 번 들어 있음")
        if any(r.strip() in ("수신자 참조", "내부결재") for r in recipients):
            raise ValueError("기안문 split_by_recipient: recipients에는 실제 수신자명만 적는다('수신자 참조'·'내부결재'는 쓸 수 없음)")
    for key, fields in (("doc_no", "{issue, issue_date, receive, receive_date}"), ("contact", "{zip, address, homepage, phone, fax, email, disclosure}")):
        v = s.get(key)
        if v not in (None, "") and not isinstance(v, dict):
            raise ValueError(f"기안문 {key}는 {fields} 객체여야 함(받은 값: {json.dumps(v, ensure_ascii=False)[:40]}) — get_writing_guide(doc_type='official')의 example_official 참고")
    # attachments는 문자열 목록(선택이지만 형식 검증)
    atts = s.get("attachments") or []
    if (not required and not isinstance(atts, list)) or not all(isinstance(a, str) for a in atts):
        raise ValueError("attachments는 문자열 목록이어야 함")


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


_CIVIL_END = re.compile(r"(?:^|\s+)끝\.\s*$")
_CIVIL_AMOUNT = re.compile(r"[0-9][0-9,]*\s*원(?:\s*\(금?[가-힣 ]+원\))?")


def _letter_form_checks(s, doc_type, form):
    warnings = []
    if doc_type == "civil_reply":
        for key in ("is_disposition", "is_refusal"):
            if key in s and not isinstance(s[key], bool):
                raise ValueError(f"{key}는 true 또는 false여야 함")
    roles = set()
    for block in s["body"]:
        lines = (block.get("lines") or []) if block.get("type") == "lines" else [block.get("text", "")]
        if block.get("type") == "table":
            lines = [cell for row in (block.get("rows") or []) if isinstance(row, list) for cell in row]
        for line in lines:
            if not isinstance(line, str) or not _CIVIL_END.sub("", line).strip():
                continue
            role = block.get("role")
            if isinstance(role, str):
                roles.add(role)
            if any("(" not in m.group() for m in _CIVIL_AMOUNT.finditer(line)):
                warnings.append(f"금액 한글 병기 필요(시행규칙 제2조②): {line}")
    for item in form["required_roles"]:
        role, label = item["role"], item["label"]
        if role not in roles:
            suffix = "" if doc_type == "civil_reply" else f'({form["basis"]})'
            warnings.append(f"{label}이 비어 있음 — role='{role}' 블록에 적으세요{suffix}")
    if doc_type == "civil_reply" and (s.get("is_disposition") or s.get("is_refusal")) and "appeal" not in roles:
        warnings.append("불복 고지·구제절차가 비어 있음 — role='appeal' 블록에 적으세요")
    if s.get("end_mark") != "끝." and _civil_inline_end(s) is None:
        warnings.append("끝 표시가 빠짐 — end_mark에 '끝.'을 적으세요")
    return warnings


def _civil_draft_warnings(s):
    to = s.get("to") or ""
    if "민원인" in to and "귀하" not in to:
        yield "개인 수신인 뒤에 '귀하'가 필요한지 확인하세요"
    if re.search(r"→|->", s.get("via") or ""):
        yield "(경유) 칸에 이송 이력이 포함되어 있습니다. 경유 기관 표기를 확인하세요"
    org = s.get("org") or ""
    sender = s.get("sender") or ""
    if re.fullmatch(r"[가-힣]+구", org) and sender == org + "청장":
        yield "기관명에 상위 지방자치단체를 함께 표기하는지 확인하세요"
    if any(re.search(r"검토용\s*초안", value) for block in s["body"] for value in _block_text(block)):
        yield "본문에 '검토용 초안' 문구가 있습니다. 발송 전 확인하세요"


_PLACEHOLDER = re.compile(r"\(\s*원고의\s+[^()\n]+\)|[○〇]{2,}")


def _block_text(block):
    for key in ("text", "title", "caption"):
        value = block.get(key)
        if isinstance(value, str):
            yield value
    lines = block.get("lines")
    if isinstance(lines, list):
        yield from (line for line in lines if isinstance(line, str))
    rows = block.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list):
                yield from (cell for cell in row if isinstance(cell, str))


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
    if doc_type == "civil_reply":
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


def _civil_inline_end(s):
    """번호 없는 마지막 끝 표시 문단과 본문 끝의 인라인 표시를 인식한다."""
    if s["body"]:
        last = s["body"][-1]
        txt = last.get("text")
        if isinstance(txt, str) and _CIVIL_END.search(txt):
            return _CIVIL_END.sub("", txt)
    return None


_LETTER_MARKDOWN = (
    ("제목 (#)", re.compile(r"^[^\S\n]*#{1,6}(?=\s|$)", re.MULTILINE)),
    ("목록 (- )", re.compile(r"^[^\S\n]*-[^\S\n]+", re.MULTILINE)),
    ("링크 ([…](…))", re.compile(r"\[[^\]\n]+\]\([^\n]+?\)")),
)


def _letter_markdown_warnings(value, path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _letter_markdown_warnings(child, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _letter_markdown_warnings(child, f"{path}[{i}]")
    elif isinstance(value, str):
        for label, pattern in _LETTER_MARKDOWN:
            if pattern.search(value):
                yield f"{path}: 마크다운 {label} 표시를 일반 문장으로 바꾸세요"



@letter_forms.snapshot
def check(structure, doc_type="report", style="standard", ministry="", report_kind="standard"):
    kind = PL.variant(doc_type)
    t = _norm_type(doc_type)
    if t == "auto": t = "press_release" if any(k in (structure or {}) for k in ("release", "contact", "subtitles")) else "report"
    if t == "minutes":
        return t, M.normalize(structure), []
    if t == A4.DOC_TYPE:
        validate_structure(structure)
        A4.validate(structure)
        return t, deepcopy(structure), []
    used, extra = set(), []
    if t in ("report", "press_release"):
        structure, extra, used = PL.expand(structure)
    s, w = _normalize(structure, t)
    w = extra + w + (PL.missing_sections(s, kind, used) if kind else [])
    if kind:
        s.setdefault("page_number", True)   # 계획서·결과보고는 여러 쪽이 보통이라 쪽 번호를 찍는다(false면 뺀다)
    if _is_letter(t):
        _validate_official(s, required=t == "official")
        w.extend(_letter_markdown_warnings(structure))
    elif t == "report" and report_kind == "internal" and "approval" in s:
        _validate_approval(s["approval"], required=True, internal_report=True)
    form = letter_forms.current().get(t)
    if form:
        return t, s, w + _letter_form_checks(s, t, form)
    w = w + _style_warnings(s, t, style)
    if style == "simplified":
        w = w + _check_simplified_structure(s, t)
    if t == "press_release":
        w = w + _press_release_checks(s, ministry)
    return t, s, w


def _infer_doc_type(structure, doc_type):
    """doc_type을 비우면 구조 키로 문서 종류를 정한다: release·subtitles·contact → 보도자료, to·sender → 기안문, 그 밖 → 보고서.
    보도자료 구조를 doc_type 없이 넘겨 보고서로 만들어지던 문제 방지."""
    if doc_type: return doc_type
    if isinstance(structure, dict):
        if any(k in structure for k in ("is_disposition", "is_refusal", "end_mark")): return "civil_reply"
        if any(k in structure for k in ("release", "subtitles", "distribute")): return "press_release"
        if any(k in structure for k in ("to", "sender", "recipients")): return "official"
    return "report"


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
