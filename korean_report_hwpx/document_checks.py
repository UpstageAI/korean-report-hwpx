"""등록표에서 선택하는 개별 문서의 점검 함수."""
import json
import re

from .engine import official as O
from .guide_content import PRESS_GUIDE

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


def _walk(structure):
    for k, b in enumerate(structure.get("body") or []): yield f"body[{k}]", b
    for a, ap in enumerate(structure.get("appendix") or []):
        for k, b in enumerate(ap.get("body") or []): yield f"appendix[{a}].body[{k}]", b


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
            if _is_unit_ok(rest, r, CK, txt[:start]):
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


def _is_hangul(ch):
    return "가" <= ch <= "힣"


def _ends_word(after, last, CK, skip=(), extra=()):
    """낱말 뒤 글(after)이 바로 끝나거나 조사 하나만 붙고 끝나는지. last는 낱말의 끝 글자(받침에 맞는 조사만 받는다)."""
    if not after or not _is_hangul(after[0]):
        return True
    particles = CK["unit_particles"]
    final = (ord(last) - ord("가")) % 28  # 받침 번호: 0 없음, 8 ㄹ
    names = [*particles["any"], *particles["batchim" if final else "open"], *extra]
    if final == 8:  # ㄹ 받침은 '으로'가 아니라 '로'
        names = [n for n in names if n != "으로"] + ["로"]
    return any(after.startswith(n) and not _is_hangul(after[len(n):len(n) + 1] or " ")
               for n in names if n not in skip)


def _is_bound_unit(rest, r, CK):
    """다른 낱말과 겹치는 단위(벌금·선정·해당 등): 단위 뒤에서 낱말이 끝날 때만 단위로 본다."""
    for u in CK["units_bound"]:
        src = r if u in CK["units_bound_spaced"] else rest
        if src.startswith(u) and _ends_word(src[len(u):], u[-1], CK, CK["units_bound_except"].get(u, ())):
            return True
    return False


def _is_degree(rest, before, CK):
    """숫자에 붙은 '도'가 온도·각도 단위인지. 조사 '도'와 글만으로 못 가르면 앞의 단서가 있을 때만 단위로 본다."""
    if not rest.startswith("도"):
        return False
    D = CK["degree"]
    after = rest[1:]
    if after and (after[0].isspace() or after[0] == ","):
        word = after.lstrip()
        for w in D["range_words"]:
            if after[0] != "," and word.startswith(w) and _ends_word(word[len(w):], w[-1], CK):
                return True
        sentence = re.split(r"[.!?]\s+", before)[-1]
        return bool(re.search(D["cue_regex"], sentence) or re.search(D["cue_before_regex"], sentence))
    return _ends_word(after, "도", CK, D["except"], D["extra"])


def _is_unit_ok(rest, r, CK, before=""):
    """숫자를 건너뛰어야 하는 경우(정상)인지 확인. before는 숫자 앞 글('도'를 가를 때만 쓴다)."""
    # units 중 하나로 시작하면 정상
    for u in sorted(CK["units"], key=len, reverse=True):
        if r.startswith(u):
            return True
    if _is_bound_unit(rest, r, CK) or _is_degree(rest, before, CK):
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


_CIVIL_END = re.compile(r"(?:^|\s+)끝\.\s*$")
_CIVIL_AMOUNT = re.compile(r"[0-9][0-9,]*\s*원(?:\s*\(금?[가-힣 ]+원\))?")


def letter_form_checks(s, form, *, civil):
    warnings = []
    if civil:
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
            suffix = "" if civil else f'({form["basis"]})'
            warnings.append(f"{label}이 비어 있음 — role='{role}' 블록에 적으세요{suffix}")
    if civil and (s.get("is_disposition") or s.get("is_refusal")) and "appeal" not in roles:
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



def press_fields(s):
    warnings = []
    if not s.get("release"):
        warnings.append("release(보도시점)가 비어 있음 — 원고에 없으면 그대로 두어도 됨")
    return warnings + _contact_warnings(s.get("contact"))


def internal_approval(s, original, report_kind):
    if report_kind == "internal" and "approval" in s:
        _validate_approval(s["approval"], required=True, internal_report=True)
    return []


def letter_approval(s, original, report_kind, *, required):
    _validate_official(s, required=required)
    return list(_letter_markdown_warnings(original))


def _official_draft_warnings(s):
    """기안문을 만들 때만 붙이는 알림: 금액 한글 병기, 다른 의견 표시, 내부결재의 발신 명의."""
    w = []
    # 금액 한글 병기 경고 (제2조②) — 판정은 official._check_amount_needed 한 곳
    for b in s.get("body") or []:
        txt = b.get("text", "")
        if O._check_amount_needed(txt):
            w.append(f"금액 한글 병기 필요(시행규칙 제2조②): {txt.strip()}")
    marked = [r for r in (s.get("approval") or {}).get("reviewers") or [] if r.get("opinion")] + \
             [c for c in (s.get("approval") or {}).get("coordinators") or [] if c.get("opinion") and c.get("title")]
    if s.get("opinions") and not marked:
        w.append("다른 의견을 적었으면 그 검토자·협조자에 opinion: true로 \"(의견 있음)\"을 표시(시행규칙 제6조③)")
    if str(s.get("to") or "").strip() == "내부결재" and str(s.get("sender") or "").strip():
        w.append("내부결재문서는 발신 명의를 표시하지 않음(영 제13조③) — 발신하지 않는 문서면 sender를 비우세요")
    return w
