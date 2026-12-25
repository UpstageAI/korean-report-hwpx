"""korean-report-hwpx — 한국 공문서(보고서·보도자료) 기관 서식 HWPX 생성 MCP 서버. 작성 Mia(윤승미)

외부 API 없이 로컬에서 동작한다. 원고 정리·구조화는 사용자 쪽 AI(Claude·ChatGPT 등)가 하고,
이 서버는 작성 규칙(get_writing_guide)을 알려 주고, 구조를 점검(check_structure)한 뒤 기관 서식 HWPX로 그린다(build_document).
서식은 정책브리핑 보도자료 2,670건 전수 조사로 정한 규칙값.
- 보고서(개조식): rules_report/(참고·붙임 구간 1,326건, 기관 42곳 + 공통) — refs/보고서_서식_규칙.md
- 보도자료: rules/·templates/(52개 기관) — refs/보도자료_서식_규칙.md
원본 문서·기관 로고는 포함하지 않는다.
도구:
  get_writing_guide    — 문서 종류 판단 기준·작성 규칙·구조 JSON 스키마와 예시 (MCP prompt로도 제공)
  check_structure      — 구조 JSON 생성 전 점검(고칠 점 목록)
  build_document       — 구조 JSON → 기관 서식 HWPX (+ 고칠 점 목록). build_from_structure는 별칭
  list_ministries      — 지원 기관과 문서 종류별 지원 여부
  get_rules            — 기관·문서 종류별 서식 규칙값
"""
from copy import deepcopy
import json
import os
import re
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import __version__, format_check, http_security, letter_forms, local_files, press_draft
from .structure_limits import MAX_BYTES, validate_structure

from .engine import annex4 as A4
from .engine.blank import OUTLINE_LEVELS
from .engine import compose as C
from .engine import edit as E
from .engine import form
from .engine import minutes as M
from .engine import plans as PL
from .engine import report as RP
from .engine import official as O  # _정규화날짜, _check_amount_needed, item_label 등


from .doctype import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    BLANKS_GUIDANCE, LABEL, PRESS_GUIDE, REPORT_KINDS, ROOT, STYLES, _check_ministry, _is_letter, _josa, _label, _norm_type, _today, _정규화날짜,
)
from .guide import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    ANNEX4_EXAMPLE, ANNEX4_GUIDE, ANNEX4_SCHEMA, CHOOSE, COMMON_RULES, EXAMPLE_REPORT, OFFICIAL_COMMON, OFFICIAL_EXAMPLE, OFFICIAL_RULES,
    OFFICIAL_SCHEMA, ONE_PAGE_RULES, PRESS_RULES, REPORT_RULES, SCHEMA, SIMPLIFIED_RULES, _style, guide_text,
)
from .structure_check import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    ALL_TYPES, DASH, LEAD, LETTER_LEAD, TEXT_TYPES, VERB_END, _APPROVAL_SHAPE, _CIVIL_AMOUNT, _CIVIL_END, _LETTER_MARKDOWN, _NOT_SENTENCE_DOT,
    _PLACEHOLDER, _SENTENCE_END, _TEXT_TYPES_PRESS, _as_structure, _block_shape_error, _block_text, _check_number_units, _check_simplified_structure,
    _civil_draft_warnings, _civil_inline_end, _contact_warnings, _count_sentences, _document_blanks, _infer_doc_type, _is_unit_ok, _letter_form_checks,
    _letter_markdown_warnings, _normalize, _placeholder_blanks, _press_release_checks, _size_warnings, _style_warnings, _valid_disclosure,
    _validate_approval, _validate_decision, _validate_official, _validate_review_marks, _validate_sender_acting, _walk, check,
)
from .press_draft import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    _FACTS_HINT, _KIND_SET, _body_type_for, _build_lead, _clean_subtitle, _contact_to_struct, _is_para_style, _make_quote_block, _normalize_quote_text,
    _strip_end_punctuation, draft,
)
from .markdown_export import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    _export_markdown, _number_official_body_for_md, _prepare_simplified_for_md,
)

mcp = MCPServer(
    "korean-report-hwpx", title="Korean Government Documents (공문서 HWPX — 보고서·보도자료·기안문·민원 회신문)", version=__version__,
    instructions="사용자가 '보도자료', '보도참고자료', '설명자료', '해명자료', '보고서', '기안문', '민원 회신문', 'HWPX', '한글' 파일을 원할 때 쓴다. "
                 "파이썬 등으로 HWPX를 직접 만들지 말고 이 도구를 쓴다. 외부 API 없이 로컬에서 동작한다. "
                 "보도자료 순서: get_writing_guide(doc_type='press_release', ministry=기관) → draft_press_structure(사실 메모 → 구조 초안) → 문장 다듬기 → check_structure → build_document. "
                 "일반 순서: get_writing_guide로 작성 규칙과 구조 스키마 확인 → 원고를 구조 JSON으로 정리 → (선택) check_structure → build_document. "
                 "결과의 warnings가 있으면 구조·서식을 고쳐 다시 build_document. "
                 f"{BLANKS_GUIDANCE} "
                 "받은 HWPX에서 일부만 고쳐 달라고 하면 새로 만들지 말고 read_hwpx → edit_hwpx, 빈 서식의 표 칸을 채울 때는 read_form → fill_form을 쓴다. "
                 "기관을 말하지 않으면 ministry를 비워 공통 서식(보고서)으로 만든다. 원고에 없는 사실·숫자·담당자는 지어내지 않는다. "
                 "보고서 분량을 말하면(예: 1쪽) check_structure·build_document에 target_pages로 넘겨 돌려받은 분량과 경고대로 고친다.")


from mcp.server.mcpserver.exceptions import ToolError
import functools

from .engine import pages  # 분량 예측


class _InputError(ToolError, ValueError):
    """입력 오류: MCP 클라이언트에는 메시지가 그대로 가고(ToolError), 파이썬에서 직접 부를 때는 기존처럼 ValueError로 잡힌다."""

# 자주 쓰는 기관 약칭 → 정식 이름(52개 기관 이름)
_MINISTRY_ALIAS = {"과기정통부": "과학기술정보통신부", "과기부": "과학기술정보통신부", "행안부": "행정안전부", "복지부": "보건복지부",
                   "고용부": "고용노동부", "노동부": "고용노동부", "국토부": "국토교통부", "산업부": "산업통상부", "중기부": "중소벤처기업부",
                   "농식품부": "농림축산식품부", "해수부": "해양수산부", "문체부": "문화체육관광부", "여가부": "성평등가족부",
                   "식약처": "식품의약품안전처", "공정위": "공정거래위원회", "금융위": "금융위원회", "권익위": "국민권익위원회",
                   "개인정보위": "개인정보보호위원회", "인사처": "인사혁신처", "보훈부": "국가보훈부", "방통위": "방송미디어통신위원회",
                   "원안위": "원자력안전위원회", "기후부": "기후에너지환경부", "재경부": "재정경제부", "기재부": "재정경제부", "국조실": "국무조정실"}


def _tool():
    """mcp.tool() + 예상한 입력 오류(ValueError 등)를 ToolError로 바꿔 메시지가 모델에게 그대로 가게 한다
    (그대로 두면 MCP SDK가 'Error executing tool <이름>'만 돌려줘 모델이 원인을 모른 채 같은 호출을 반복함).
    ministry 인자는 약칭(과기정통부·행안부 등)을 정식 이름으로 바꾼다."""
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **kw):
            if isinstance(kw.get("ministry"), str):
                kw["ministry"] = _MINISTRY_ALIAS.get(kw["ministry"].strip(), kw["ministry"].strip())
            try:
                return fn(*a, **kw)
            except (ValueError, TypeError, KeyError, FileNotFoundError, json.JSONDecodeError) as e:
                raise _InputError(str(e)) from e
            except AttributeError as e:   # 구조의 한 조각이 기대한 객체가 아닐 때(문자열·목록) — 스택 추적 대신 스키마 안내
                raise _InputError(f"입력 형식 오류({e}) — 구조 JSON의 각 조각이 get_writing_guide(doc_type=...)의 schema·example과 같은 형태(객체/배열)인지 확인") from e
        return mcp.tool()(inner)
    return deco


def out_dir():
    d = local_files.output_root()
    d.mkdir(parents=True, exist_ok=True); return d


@_tool()
@letter_forms.snapshot
def get_writing_guide(doc_type: str = "report", ministry: str = "", style: str = "standard", include_examples: bool = False) -> dict:
    """원고를 공문서 구조 JSON으로 바꿀 때 지켜야 할 작성 규칙과 스키마·예시. build_document 전에 먼저 확인한다.
    보도자료를 쓸 때는 doc_type='press_release'와 ministry를 주면 작성 방법(리드·제목·인용·숫자·쉬운 말)과 사실 메모 양식, 구조 예시 하나를 함께 준다.
    include_examples=True면 사실 메모와 구조가 짝을 이룬 가상 예시 묶음(examples_press_release)도 준다(doc_type='press_release'일 때만).
    doc_type: 'report'(보고서) | 'plan'(계획서 — 일정표·예산표) | 'result'(결과보고 — 정산표·사진) | 'press_release'(보도자료) | 'official'(기안문·시행문, 별지 제1호서식 — 결재란·문서번호·연락처 스키마와 예시 포함) | 'civil_reply'(민원 회신문) | 'auto'(보고서·보도자료 둘 다 + 판단 기준). ministry: 기관 이름(선택).
    회의록은 doc_type='minutes' 또는 '회의록'을 지정한다.
    법정 서식(별표 4)은 doc_type='annex4'로 선택한다.
    추가 공문형 서식은 doc_type으로 이름 또는 ID를 지정한다. 목록은 get_writing_guide(doc_type='auto')에서 확인한다.
    style: 'standard'(기본, 기존 동작) | 'simplified'(간소화 모드 — 항목 번호 자동 부여, 제목 상자 없음, 표 머리 음영 없음, 표 제목 자동 번호, 서술식 허용)."""
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    t = _norm_type(doc_type)
    kind = PL.variant(doc_type)
    out = {"guide": guide_text(doc_type if kind else t, ministry or None, style), "schema": SCHEMA, "style": style}
    if t in (A4.DOC_TYPE, "auto"):
        out["schema"] = {**SCHEMA, A4.DOC_TYPE: ANNEX4_SCHEMA.copy()}
        out["example_annex4"] = deepcopy(ANNEX4_EXAMPLE)
    if kind:
        out["schema"] = {"report": SCHEMA["report"], "블록": {**SCHEMA["블록"], **PL.SCHEMA}}
        out[f"example_{kind}"] = deepcopy(PL.EXAMPLES[kind])
    elif t in ("report", "auto"): out["example_report"] = EXAMPLE_REPORT
    if t in ("press_release", "auto"):
        ex = next((e for e in PRESS_GUIDE["examples"] if e["ministry"] == ministry), PRESS_GUIDE["examples"][0])
        out["example_press_release"] = ex["structure"]
        if include_examples and t == "press_release":
            out["examples_press_release"] = PRESS_GUIDE["examples"]
        out["press_writing"] = {"steps": PRESS_GUIDE["steps"], "facts_template": PRESS_GUIDE["facts_template"],
                                 "facts_fields": PRESS_GUIDE["facts_fields"], "kinds": PRESS_GUIDE["kinds"],
                                 "types_order": PRESS_GUIDE["types_order"]}
    if t == "official":
        out["schema"] = OFFICIAL_SCHEMA   # 종류 이름으로 감싸면 구조까지 감싸서 보내는 일이 있어 바로 준다
        out["example_official"] = OFFICIAL_EXAMPLE
    if t in ("minutes", "auto"):
        out["schema"] = {**out["schema"], "minutes": M.SCHEMA}
        out["example_minutes"] = deepcopy(M.EXAMPLE)
    form = letter_forms.current().get(t)
    if form:
        out[f"example_{t}"] = deepcopy(form["example"])
        if t != "civil_reply":
            schema = {k: v for k, v in SCHEMA["civil_reply"].items() if k not in ("is_disposition", "is_refusal")}
            roles = "|".join(item["role"] for item in form["required_roles"])
            schema["body"] = "[{type: l1~l6|p|table|lines, text|rows|lines, role?: str}]"
            if roles:
                schema["body"] += f" (필수 role: {roles})"
            out["schema"] = {**SCHEMA, t: schema}
    if t != "auto" and not kind and t != "official":
        # 고른 문서 종류의 스키마만 준다. 블록 설명은 블록을 쓰는 보고서·보도자료에만 붙인다.
        wanted = {t, "블록"} if t in ("report", "press_release") else {t}
        out["schema"] = {key: value for key, value in out["schema"].items() if key in wanted}
    if ministry and ministry in C.ministries(): out["ministry_style"] = _style(ministry)
    return out


@mcp.prompt(name="writing_guide", title="공문서 작성 규칙")
@letter_forms.snapshot
def writing_guide_prompt(doc_type: str = "report", ministry: str = "") -> str:
    """원고를 보고서·보도자료·기안문·민원 회신문 구조로 정리할 때의 작성 규칙과 구조 예시."""
    t = _norm_type(doc_type)
    if t == "press_release":
        ex = next((e for e in PRESS_GUIDE["examples"] if e["ministry"] == ministry), PRESS_GUIDE["examples"][0])["structure"]
    elif t == "official":
        ex = OFFICIAL_EXAMPLE
    elif t == "minutes":
        ex = M.EXAMPLE
    elif t == A4.DOC_TYPE:
        ex = ANNEX4_EXAMPLE
    elif t in letter_forms.current():
        ex = letter_forms.current()[t]["example"]
    else:
        ex = EXAMPLE_REPORT
    return guide_text(doc_type, ministry or None) + "\n\n[구조 예시]\n" + json.dumps(ex, ensure_ascii=False, indent=1)


@_tool()
def check_structure(structure: dict | str, doc_type: str = "", style: str = "standard", ministry: str = "",
                    target_pages: int = 0, report_kind: str = "standard") -> dict:
    """구조 JSON을 만들기 전에 점검만 한다(파일 생성 없음): 필수 필드, 알 수 없는 블록, text 속 기호, 계층 건너뜀,
    □ 두 문장 이상, 보고서 명사형 종결이 아닌 문장, 긴 제목 등. structure는 JSON 문자열로 줘도 된다.
    보도자료를 ministry와 함께 점검하면 작성 점검(E1~E18: 리드·제목·인용·숫자·쉬운 말 등)을 추가로 수행한다.
    target_pages: 목표 본문 쪽수(예: 1). 주면 분량을 재서 넘침·덜 참·붙임 없음을 경고.
    report_kind: 'standard'(기본, 일반 보고서 서식) | 'internal'(내부 결재 보고서 — 제목 상자 라벨 없음, 쪽 번호, 작성일·부서 "'26. 10. 8.(목) / 과·팀명" 형식).
    돌려주는 값: {ok, doc_type, warnings, blanks, 분량(report일 때)}.
    style: 'standard'(기본) | 'simplified'(간소화 모드 — 번호 수준 건너뜀, 표 제목 누락, 병합 사용, 5단계 초과 추가 점검)."""
    structure = _as_structure(structure)
    doc_type = _infer_doc_type(structure, doc_type)
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    if report_kind not in REPORT_KINDS:
        raise ValueError(f"report_kind은 'standard' 또는 'internal': {report_kind}")
    t, s, w = check(structure, doc_type, style, ministry, report_kind)
    result = {"ok": not w, "doc_type": t, "warnings": w, "blanks": _document_blanks(s, t)}
    # 보고서일 때 분량 예측
    if t == "report":
        result["분량"] = pages.estimate(s, style=style, report_kind=report_kind, ministry=ministry)
        if target_pages > 0:
            _size_warnings(s, w, target_pages, result)
    return result


@_tool()
def check_official_format(hwpx_path: str, agency: str = "", doc_type: str = "", edition: str = "") -> dict:
    """저장된 HWPX의 공통 공문서 형식을 점검한다.

    hwpx_path: 로컬 HWPX 경로. HTTP에서는 기본 저장 폴더의 파일 이름 또는 경로.
    agency, doc_type, edition이 다음 조합과 모두 일치하면 해당 판본의 글자 크기와 행간도 점검한다.
    - 화학물질안전원 / 연구과제 보고서 / 140076265 (요약문·서론의 쪽번호 설정 포함)
    - 국민권익위원회 / 표준 의결서 / 11-1140100-000055-01 (관련법령란)
    규칙별 측정값·기준값·판정·위치와 틀린 규칙 수를 반환한다.
    출력 좌표나 적용 정보를 확인할 수 없는 항목은 '잴 수 없음'으로 표시한다.
    """
    path = Path(hwpx_path).expanduser()
    if path.suffix.lower() != ".hwpx":
        raise ValueError("hwpx_path에는 .hwpx 파일을 지정해야 함")
    if http_security.current_http.get() is not None:
        path = http_security.output_path(out_dir().resolve(), hwpx_path, "")
    try:
        stream, _ = http_security._open_regular(path)
    except (OSError, ValueError):
        raise ValueError("읽을 수 있는 일반 .hwpx 파일을 지정해야 함") from None
    with stream:
        return format_check.check_format(stream, agency=agency, doc_type=doc_type, edition=edition)


@_tool()
def read_form(file: str) -> dict:
    """HWPX의 채울 수 있는 표 칸 목록(fields)을 ID, 이름, 현재 값으로 반환한다.
    remaining_fields에는 앞뒤 공백을 제외한 값이 비어 있거나 ○○○인 칸을 같은 형식으로 담는다.
    HTTP에서는 기본 저장 폴더의 .hwpx 파일만 읽을 수 있다.
    """
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return form.read(file, root)


@_tool()
def fill_form(file: str, values: dict[str, str | bool], out_path: str = "") -> dict:
    """read_form에서 찾은 칸 이름 또는 ID에 한 줄 문자열(체크 칸은 true/false)을 입력해 새 HWPX로 저장한다.
    같은 이름의 칸이 여럿이면 ID를 사용한다. 못 찾은 이름은 not_found로 반환한다.
    글자 폭과 칸 크기로 볼 때 입력이 넘칠 수 있는 칸은 warnings에 ID와 이름을 표시한다. 입력값은 그대로 저장한다.
    remaining_fields에는 입력을 반영한 뒤에도 비어 있거나 ○○○만 적힌 칸의 ID, 이름, 현재 값을 담는다.
    out_path를 생략하면 기본 저장 폴더에 새 이름으로 저장한다. 확장자 없는 파일 이름에는 .hwpx를 붙인다.
    로컬에서는 폴더를 지정할 수 있고, 필요한 상위 폴더는 저장할 때 만든다.
    HTTP에서는 입력·출력 모두 기본 저장 폴더 바로 아래의 파일이어야 한다.
    """
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return form.fill(file, values, out_path, root, out_dir)


@_tool()
def read_hwpx(file: str, query: str = "", include_empty: bool = False, start: int = 0, limit: int = 200, blanks: bool = False) -> dict:
    """받은 HWPX의 문단을 차례로 보여 준다: ID, 글, 표·머리말 등에 있으면 위치(where).
    일부만 고치려면 여기서 ID를 확인하고 edit_hwpx를 부른다. 빈 서식의 빈칸은 include_empty=True로 본다(표 칸은 왼쪽 칸 이름도 표시).
    query를 주면 그 말이 든 문단만. 길면 next_start를 start에 넣어 이어 읽는다.
    원고 내용을 받은 서식에 옮겨 적을 때는 blanks=True로 채울 칸만 본다: slots(이름 있는 빈칸, ○○·날짜 빈자리·□가 든 글)와
    lists(명단처럼 줄마다 채우는 표의 열 이름과 행별 칸 ID). 원고에 값이 있는 칸을 짝지어 edit_hwpx에 한 번에 넘긴다.
    원고에 없는 값은 짐작해 적지 말고 비워 둔다.
    HTTP에서는 기본 저장 폴더의 .hwpx 파일만 읽을 수 있다."""
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return E.read(file, root, query, include_empty, start, limit, blanks)


@_tool()
def edit_hwpx(file: str, edits: list[dict], out_path: str = "", list_blanks: bool = False) -> dict:
    """받은 HWPX에서 지정한 글만 고쳐 새 파일로 저장한다. 글자 모양·표·그림과 고치지 않은 문단은 원본 그대로이고 원본 파일은 바꾸지 않는다.
    edits는 다음 모양의 객체 배열이다. ID는 read_hwpx가 준 값(모두 고치기 전 문서 기준).
    - {"id": "s0.p3", "text": "새 글"}: 그 문단의 글 전체를 새 글로. 달라진 글자만 갈아 끼우므로 굵게 등 부분 모양이 남는다. 비우려면 "".
    - {"after": "s0.p3", "texts": ["새 문단", ...]}: 그 문단과 같은 모양의 문단을 바로 뒤에 넣는다.
    - {"row_after": "s0.p12", "rows": [["1", "홍길동", ""], ...]}: 그 문단이 든 표 행과 같은 모양의 행을 바로 뒤에 넣는다. 행마다 칸 수만큼 적는다.
      빈 행이 있으면 그 행을 먼저 채우고 모자랄 때만 쓴다.
      세로로 합친 칸이나 표·그림이 든 행이면 넣지 않고 까닭을 알린다.
    - {"id": "s0.p3", "delete": true}: 그 문단을 지운다.
    - {"find": "2026년", "replace": "2027년"}: 문서 전체에서 바꾼다(다른 고침을 마친 뒤, id로 고치거나 새로 넣은 문단은 빼고).
    표의 한 줄짜리 빈칸은 read_form·fill_form이 더 간단하다. 사용자가 고치라고 한 곳만 고치고, changes(바꾼 곳의 전·후)를 사용자에게 보여 준다.
    old_values_left는 고친 문단에서 없앤 날짜·수량이 다른 문단에 남은 곳이다. 함께 고칠지 사용자에게 묻는다.
    서식을 채울 때는 list_blanks=True로 아직 빈 칸(blanks_left, ID는 새 파일 기준)을 받아 사용자에게 알린다.
    out_path를 생략하면 기본 저장 폴더에 새 이름으로 저장한다. 이미 있는 파일에는 저장하지 않는다."""
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return E.edit(file, edits, out_path, root, out_dir, list_blanks)


def _default_file_name(name, doc_type, title):
    """저장용 기본 파일 이름: {name}_{LABEL}_{제목 정리 30자}.hwpx — 빈 out_path·폴더 out_path에서 함께 쓴다."""
    label = _label(doc_type)
    cleaned = re.sub(r'[^가-힣A-Za-z0-9]+', '_', title or label)[:30]
    return f"{name}_{label}_{cleaned}.hwpx"


def _dst(ministry, title, out_path, doc_type):
    name = ministry or "공통"
    base = _default_file_name(name, doc_type, title)
    if http_security.current_http.get() is not None:
        return http_security.output_path(out_dir().resolve(), out_path, base)
    return local_files.output_path(local_files.output_root().absolute(), out_path, base)


# 중복 정의 제거 — report.py에서 import
from .engine.report import _strip_existing_number, _simplify_numbers, _add_table_numbers, _convert_table_titles, _unroll_table_merges  # noqa: F401


@_tool()
def draft_press_structure(facts: dict | str, ministry: str = "") -> dict:
    """사실 메모를 보도자료 구조 JSON 초안으로 옮긴다. facts는 산문이 아니라 JSON 객체(또는 그 문자열)이며,
    필드는 get_writing_guide(doc_type='press_release')의 press_writing.facts_template을 따른다
    (headline, release, who, when, what 또는 lead, background, points, numbers, plan, quote, appendix, contact; 설명·해명자료는 kind, issue, position, grounds).
    예: {"headline": "○○ 시행", "release": "2026. 11. 3.(화) 조간", "who": "○○부(장관 ○○○)", "when": "11월 3일(화)", "what": "○○를 시행한다", "points": ["..."], "contact": {"dept": "○○과", "people": [["담당자", "사무관", "김○○", "044-000-0000"]]}}
    메모에 없는 문장·숫자·이름을 만들지 않는다. 붙이는 고정 말은 조사(은/는), “ ”라고, ”라며, “, 인용 동사, 표 머리 구분·수치·기준·비교, 주요 수치, 참고 N뿐이다."""
    return press_draft.draft(facts, ministry)


def _normalize_official_dates(doc):
    """기안문 날짜 정규화: doc_no의 issue_date/receive_date 및 body 텍스트 내 YYYY-MM-DD·YYYY.MM.DD → YYYY. MM. DD."""
    import re as _re
    dn = doc.get("doc_no") or {}
    for k in ("issue_date", "receive_date"):
        if dn.get(k):
            dn[k] = O._정규화날짜(dn[k])
    approver = (doc.get("approval") or {}).get("approver")
    if isinstance(approver, dict) and isinstance(approver.get("date"), str):
        approver["date"] = O._정규화날짜(approver["date"])
    # body 텍스트 내 날짜 정규화 (YYYY-MM-DD → YYYY. MM. DD.)
    for b in doc.get("body") or []:
        if b.get("text"):
            b["text"] = _re.sub(r"(\d{4})-(\d{1,2})-(\d{1,2})",
                                lambda m: f"{m.group(1)}. {int(m.group(2))}. {int(m.group(3))}.",
                                b["text"])
    return doc


def _build(doc_type, ministry, doc, dst, logo_path="", slogan_path="", placeholder_contact=True, polish=False, style="standard", report_kind="standard",
           composed=None):
    if doc_type == A4.DOC_TYPE:
        A4.Annex4Composer(ministry).build(doc, dst)
    elif doc_type == "report":
        if composed is not None:   # build_document가 분량 예측에 쓴 조립 결과 — 다시 조립하지 않고 저장만
            composed.save(dst)
        elif polish:
            from .engine import polish as PL
            PL.polish(ministry, doc, dst, log=lambda m: None, build=RP.compose, logo_path=logo_path or None, style=style, report_kind=report_kind)
        else:
            RP.compose(ministry, doc, dst, logo_path=logo_path or None, style=style, report_kind=report_kind)
    elif doc_type == "minutes":
        if polish:
            from .engine import polish as PL
            PL.polish(ministry, doc, dst, log=lambda m: None, build=M.compose, logo_path=logo_path or None, style=style)
        else:
            M.compose(ministry, doc, dst, logo_path=logo_path or None, style=style)
    elif _is_letter(doc_type):
        if doc_type == "official":
            compose_letter = O.compose
        else:
            compose_letter = functools.partial(O.compose_civil_reply, label=_label(doc_type))
        # 날짜 정규화는 build_document에서 이미 완료 (s_for_md용)
        if polish:
            from .engine import polish as PL
            PL.polish(ministry, doc, dst, log=lambda m: None, build=compose_letter, logo_path=logo_path or None)
        else:
            compose_letter(ministry, doc, dst, logo_path=logo_path or None)
    else:
        kw = dict(logo_path=logo_path or None, slogan_path=slogan_path or None, placeholder_contact=placeholder_contact)
        if polish:
            from .engine import polish as PL
            PL.polish(ministry, doc, dst, log=lambda m: None, **kw)
        else:
            C.compose(ministry, doc, dst, **kw)
    return dst


@_tool()
def list_ministries() -> str:
    """지원 기관과 문서 종류별 지원 여부를 JSON 배열 하나(문자열)로 돌려준다: [{기관, 보고서, 보도자료, 기안문, 보도자료_본문방식}, ...].
    보고서: 기관 규칙(42곳) 또는 공통 규칙, 보도자료: 52개 기관, 기안문: rules_official/_공통.json.
    보고서는 기관을 비우거나 '공통'으로 하면 기관 간 공통 서식으로 만든다. 기안문은 기관 지정 없이 공통 서식으로만 지원."""
    rep = set(RP.ministries()); out = []
    for o in C.ministries():
        r = C.load_rules(o)
        out.append({"기관": o, "보고서": "기관 규칙" if o in rep else "공통 규칙", "보도자료": "지원", "기안문": "공통 서식",
                    "보도자료_본문방식": "문단식" if r.get("style") == "para" else "□식"})
    out.append({"기관": "공통(미지정)", "보고서": "공통 규칙", "보도자료": "미지원(기관 지정 필요)", "기안문": "공통 서식",
                "보도자료_본문방식": ""})
    return json.dumps(out, ensure_ascii=False)   # 배열 한 덩어리(dict 목록을 그대로 주면 MCP가 항목마다 TextContent로 쪼갬)


@_tool()
@letter_forms.snapshot
def get_rules(ministry: str = "", doc_type: str = "report") -> dict:
    """기관·문서 종류별 서식 규칙값: 계층별 기호·기호 앞 공백·글꼴·크기·줄 간격, 계층 사이 빈 줄 크기,
    보고서는 제목 상자·표 머리 규칙 포함. ministry를 비우면 보고서 공통 규칙.
    기안문(doc_type='official')은 rules_official/_공통.json 값만 반환(기관 지정 없음)."""
    t = _norm_type(doc_type)
    if t == "auto": t = "report"
    if t == A4.DOC_TYPE:
        return A4.load_rules()
    _check_ministry(ministry, t)
    if _is_letter(t):
        r = O._common()
        r.pop("_설명", None)
        return r
    r = RP.load_rules(ministry) if t in ("report", "minutes") else C.load_rules(ministry)
    r.pop("_base", None)
    if t == "report": r["적용"] = "기관 규칙" if RP.resolve(ministry)[0] != RP.COMMON else "공통 규칙"
    return r


@_tool()
@letter_forms.snapshot
def build_document(structure: dict | str, doc_type: str = "", ministry: str = "", out_path: str = "",
                   logo_path: str = "", slogan_path: str = "", placeholder_contact: bool = True, polish: bool = False,
                   style: str = "standard", export_markdown: bool = False, report_kind: str = "standard",
                   target_pages: int = 0) -> dict:
    """보고서·보도자료(보도참고·설명·해명자료 포함)·기안문을 기관 서식 HWPX(한글 파일)로 만든다.
    구조 JSON은 get_writing_guide 규칙대로 작성한다(외부 전송 없음, 모두 로컬).
    structure는 JSON 문자열로 줘도 된다.
    doc_type='report': {title, date, dept, body, appendix} — ministry를 비우면 공통 서식(기관명 칸 비움).
    doc_type='plan'(계획서)·'result'(결과보고): 보고서와 같은 구조에 일정표·예산표·정산표·사진 블록과 구성 점검을 더한다.
    doc_type='press_release': {release, distribute, title, subtitles, body, appendix, contact} — ministry 필수.
    doc_type='minutes': 회의록. meeting_name, held_at, location, author, attendees, agenda를 입력한다.
    doc_type='annex4': 법정 서식(별표 4). {title, pages:[{body:[{type:p, text}|{type:table, rows, head?}]}]}. 쪽 번호는 pages 배열 기준.
    doc_type='civil_reply': 기안문 필드(원고에 없으면 비움)와 is_disposition, is_refusal, body[].role, end_mark.
    doc_type='official': {org, to, via, title, body, attachments, recipients, sender, approval, doc_no, contact} — 기안문·시행문(별지 제1호서식).
      body: [{type: l1~l6|table|lines, text|rows|lines}] (문자열 목록 아님, 번호는 서버가 붙임), attachments: [str],
      approval: {drafter: {title, name, mark:'★'|'⊙'|''}, reviewers: [{title, name, opinion:bool}], approver: {title, name}, coordinators: [{title}]},
      doc_no: {issue, issue_date, receive, receive_date}, contact: {zip, address, homepage, phone, fax, email, disclosure:'공개'|'부분공개'|'비공개'}. 예시는 get_writing_guide(doc_type='official').example_official.
    text 앞 기호·대시·공백은 서버가 지운다. warnings가 있으면 구조를 고쳐 다시 호출한다.
    ministry 인자로 check_structure에 기관을 넘겨 보도자료 작성 점검(E1~E18)을 수행한다.
    out_path: 저장 폴더 안의 경로(선택). 폴더면 기본 파일 이름으로 저장, 확장자가 없으면 .hwpx를 붙인다.
    logo_path: 기관 로고 그림(선택). slogan_path: 보도자료 슬로건 그림(선택).
    placeholder_contact: 보도자료 담당자가 없으면 '○○과 / 김○○ / 044-000-0000' 자리표시로 채움.
    polish: True면 맥 한컴오피스 한글로 실제 줄 배치를 받아 문단별 자간을 다듬음(맥+한글 필요, 수 분 소요).
    style: 'standard'(기본) | 'simplified'(간소화 — 항목·표 제목 자동 번호, 제목 상자·표 머리 음영 없음, 서술식 허용).
    structure.outline_numbering: true이면 보고서·기안문 본문 l1~l6에 편집 가능한 한글 개요 번호 적용(1., 가., 1), 가), (1), (가)).
    export_markdown: True이면 같은 구조의 .md를 HWPX 옆에 저장(GFM 표, 병합 없음).
    report_kind: 'standard'(기본) | 'internal'(내부 결재 보고서 — 제목 상자 라벨 없음, 쪽 번호 "- n -", 작성일·부서 "'26. 10. 8.(목) / 과·팀명").
    내부결재 보고서의 선택 입력 structure.approval은 {drafter: {title, name}, reviewers: [{title, name}], approver: {title, name}}.
    기안자·결재권자는 필수, 검토자는 0명 이상. name을 생략하면 서명 칸을 비운다.
    결재란 배치는 기관 서식에 따라 다를 수 있음 — 원문 확인 전 기본 배치.
    target_pages: 목표 본문 쪽수(예: 1). 주면 분량을 재서 넘침·덜 참·붙임 없음을 경고.
    돌려주는 값: {hwpx, doc_type, 문서종류, 기관, warnings, blanks, structure(정리된 구조), 분량(report일 때), md(export_markdown=True일 때)}. 같은 이름 .json에 구조도 저장."""
    remote = http_security.current_http.get()
    if remote is not None:
        if polish:
            raise ValueError("HTTP 모드에서는 polish를 사용할 수 없음")
        for image in (logo_path, slogan_path):
            if image:
                http_security.asset_path(image)
    structure = _as_structure(structure)
    doc_type = _infer_doc_type(structure, doc_type)
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    if report_kind not in REPORT_KINDS:
        raise ValueError(f"report_kind은 'standard' 또는 'internal': {report_kind}")
    source = deepcopy(structure) if structure.get("split_by_recipient") is True else None
    t, s, w = check(structure, doc_type, style, ministry, report_kind)
    if t == A4.DOC_TYPE:
        if polish or logo_path or slogan_path or export_markdown or style != "standard" or report_kind != "standard" or target_pages:
            raise ValueError("별표 4 서식에는 기관 서식용 부가 옵션을 사용할 수 없습니다.")
        if len(s["pages"]) > 1:
            w.append(A4.PAGE_WARNING)
    if t == "civil_reply":
        w.extend(_civil_draft_warnings(s))
    # 기안문 날짜 정규화 (제7조⑤) — HWPX·마크다운 공통
    if _is_letter(t):
        s = _normalize_official_dates(s)
    if t == "official":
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
    # press_release: kind 기본값 — 템플릿 머리 이름이 '보도참고자료'·'보도설명자료'인 기관도 '보도자료'로
    if t == "press_release":
        s["kind"] = s.get("kind") or "보도자료"
        cells = (C.load_layout(ministry).get("release") or {}).get("cells") if ministry else None
        if s.get("distribute") and cells and not any(c.get("role") == "distribute" for c in cells):
            w.append(f"{ministry} 서식에는 배포 일시 칸이 없어 distribute({s['distribute']})를 넣지 않음 — 필요하면 보도시점에 함께 적을 것")
    result = {"hwpx": "", "doc_type": t, "문서종류": PL.LABELS.get(PL.variant(doc_type)) or _label(t), "기관": ministry or "공통(미지정)", "warnings": w, "blanks": _document_blanks(s, t), "structure": s}
    org = ministry if ministry and ministry != "공통" else ""
    _check_ministry(org, t)
    filename_org = org
    if t in letter_forms.current() and isinstance(s.get("org"), str):
        filename_org = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', '_', s["org"]).strip(" .") or org
    dst = _dst(filename_org, s.get("meeting_name") if t == "minutes" else s.get("title"), out_path, t)
    if t == "official" and s.get("split_by_recipient") is True:
        # 수신자별 시행문(영 제12조② 단서): 수신자마다 그 수신자만 적힌 문서를 한 부씩 만든다.
        return _split_by_recipient(source, dst, lambda doc, path: build_document(
            doc, "official", ministry, path, logo_path, slogan_path, placeholder_contact, polish, style, export_markdown, report_kind, target_pages))
    # table.title/caption 키를 caption 블록으로 변환 (모든 스타일)
    if t != A4.DOC_TYPE:
        s = _convert_table_titles(s)
    render = M.document(s) if t == "minutes" else s
    if t in letter_forms.current():
        inline_end = _civil_inline_end(s)
        if inline_end is not None:
            body = s["body"][:-1]
            if inline_end:
                body.append({**s["body"][-1], "text": inline_end})
            render = {**s, "body": body}
    # 마크다운 export를 위한 변환본 준비
    if export_markdown:
        s_for_md = render if t == "minutes" or t in letter_forms.current() else _prepare_simplified_for_md(s, style, t)
        report_outline = t == "report" and s.get("outline_numbering") is True
        if _is_letter(t) or report_outline:
            s_for_md = _number_official_body_for_md(
                s_for_md, omit_single_top=t == "official", include_appendix=report_outline,
            )
    composed = None
    # 보고서일 때 분량 예측: 저장할 문서를 한 번만 조립해 그 XML로 잰다(polish·로고가 있으면 예전처럼 따로 잰 뒤 만듦)
    if t == "report":
        if not str(s.get("date") or "").strip():
            s["date"] = _today()  # 작성일 미기재 시 오늘 날짜
        if not (polish or logo_path):
            composed = RP.compose(org, s, None, style=style, report_kind=report_kind)
        result["분량"] = pages.estimate(s, style=style, report_kind=report_kind, ministry=ministry,
                                      xml=(composed.header, composed.section) if composed else None)
        if target_pages > 0:
            _size_warnings(s, w, target_pages, result)
            result["warnings"] = w
    def write_documents(target):
        _build(t, org, render, target, logo_path, slogan_path, placeholder_contact, polish, style, report_kind, composed)
        # 저장용 구조는 변환 전 원본 유지
        target.with_suffix(".json").write_text(json.dumps(s, ensure_ascii=False, indent=1), "utf-8")
        if export_markdown:
            return _export_markdown(s_for_md, target, "standard", t)
        return ""

    if remote is None:
        root = local_files.output_root().absolute()
        local_files.check_output(dst.with_suffix(".json"), root, {".json"})
        if export_markdown:
            local_files.check_output(dst.with_suffix(".md"), root, {".md"})
        if polish:
            local_files.check_output(Path(str(dst) + ".polish.json"), root, {".json"})
        md_path = write_documents(dst)
    else:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=dst.parent) as staging:
            target = Path(staging) / dst.name
            md_path = write_documents(target)
            files = [target.with_suffix(".json")]
            if md_path:
                files.append(Path(md_path))
                md_path = str(dst.with_suffix(".md"))
            files.append(target)
            url = remote.publish(files, dst)
        if url:
            result["download_url"] = url
            result["안내"] = "사용자에게 download_url 링크를 그대로 보여 주면 한글(HWPX) 파일을 받을 수 있다"
    result["hwpx"] = str(dst)
    if md_path:
        result["md"] = md_path
    return result


def _split_by_recipient(structure, dst, build):
    """수신자별 시행문: 수신란에 그 수신자만 적고 수신자란은 없이, 수신자마다 한 부. 시행문이므로 다른 의견 내용은 싣지 않는다."""
    files, warnings, first = [], [], None
    for index, recipient in enumerate(structure["recipients"], 1):
        doc = {**deepcopy(structure), "to": recipient.strip(), "recipients": [], "split_by_recipient": False, "as_dispatch": True}
        name = re.sub(r"[^가-힣A-Za-z0-9]+", "_", recipient).strip("_")[:20]
        result = build(doc, str(dst.with_name(f"{dst.stem}_{index:02d}_{name}{dst.suffix}")))
        first = first or result
        files.append({"수신자": recipient.strip(), **{key: result[key] for key in ("hwpx", "md", "download_url") if result.get(key)}})
        warnings += [w for w in result["warnings"] if w not in warnings]
    return {**{key: first[key] for key in ("hwpx", "doc_type", "문서종류", "기관", "blanks")}, "warnings": warnings, "files": files,
            "structure": structure, "안내": f"수신자별 시행문 {len(files)}부를 만들었다(영 제12조②) — files의 수신자별 파일을 각각 전달"}


def _http_app(host, allow_hosts, token, public_url=""):
    """Streamable HTTP(/mcp) 및 만료되는 파일별 다운로드 링크."""
    token = (token or "").strip()
    settings = http_security.transport_settings(host, allow_hosts, token)
    app = mcp.streamable_http_app(streamable_http_path="/mcp", host=host, transport_security=settings)
    return http_security.wrap_app(app, settings, token, http_security.Downloads(public_url, out_dir))


@_tool()
def build_from_structure(structure: dict | str, doc_type: str = "", ministry: str = "", out_path: str = "",
                         logo_path: str = "", slogan_path: str = "", placeholder_contact: bool = True, polish: bool = False,
                         style: str = "standard", export_markdown: bool = False, report_kind: str = "standard", target_pages: int = 0) -> dict:
    """build_document와 같다(별칭). structure는 JSON 문자열로 줘도 된다."""
    return build_document(structure, doc_type, ministry, out_path, logo_path, slogan_path, placeholder_contact, polish, style, export_markdown, report_kind, target_pages)


def main():
    import argparse
    p = argparse.ArgumentParser(prog="korean-report-hwpx", description="한국 공문서(보고서·보도자료·기안문) 기관 서식 HWPX 생성 MCP 서버")
    p.add_argument("--http", action="store_true"); p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int)
    p.add_argument("--allow-host", action="append", default=[], help="외부 접속 허용 호스트(터널 주소 등), '*'는 검사 끔")
    p.add_argument("--public-url", default=os.environ.get("KOREAN_REPORT_HWPX_PUBLIC_URL", ""),
                   help="외부에서 이 서버에 닿는 주소(예: https://xxx.trycloudflare.com). 주면 결과에 download_url을 넣는다")
    a = p.parse_args()
    if a.http:
        import sys
        from copy import deepcopy

        import uvicorn

        try:
            port = a.port if a.port is not None else int(os.environ.get("PORT") or 8002)
            if not 0 <= port <= 65535:
                raise ValueError
        except ValueError:
            p.error("PORT 또는 --port는 0~65535 사이 정수여야 함")
        token = (os.environ.get("KOREAN_REPORT_HWPX_HTTP_TOKEN") or "").strip()
        try:
            app = _http_app(a.host, a.allow_host, token, a.public_url)
        except ValueError as exc:
            p.error(str(exc))
        print(f"원격 실행: http://{a.host}:{port}/mcp (Bearer 인증 {'켬' if token else '끔'}, 다운로드 링크 {'켬' if a.public_url else '끔'})", file=sys.stderr)
        log_config = deepcopy(uvicorn.config.LOGGING_CONFIG)
        log_config.setdefault("filters", {})["download_paths"] = {"()": http_security.DownloadAccessFilter}
        log_config["loggers"]["uvicorn.access"]["filters"] = ["download_paths"]
        uvicorn.run(app, host=a.host, port=port, log_config=log_config)
    else:
        mcp.run("stdio")


if __name__ == "__main__":
    main()
