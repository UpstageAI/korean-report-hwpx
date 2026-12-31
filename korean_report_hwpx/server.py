"""korean-report-hwpx — 한국 공문서(보고서·보도자료) 기관 서식 HWPX 생성 MCP 서버. 작성 Mia(윤승미)

외부 API 없이 로컬에서 동작한다. 원고 정리·구조화는 사용자 쪽 AI(Claude·ChatGPT 등)가 하고,
이 서버는 작성 규칙(get_writing_guide)을 알려 주고, 구조를 점검(check_structure)한 뒤 기관 서식 HWPX로 그린다(build_document).
서식은 정책브리핑 보도자료 2,670건 전수 조사로 정한 규칙값.
- 보고서(개조식): rules_report/(참고·붙임 구간 1,326건, 기관 42곳 + 공통) — refs/보고서_서식_규칙.md
- 보도자료: rules/·templates/(52개 기관) — refs/보도자료_서식_규칙.md
원본 문서·기관 로고는 포함하지 않는다.
등록 도구:
  get_writing_guide     — 문서 종류 판단 기준·작성 규칙·구조 JSON 스키마와 예시 (MCP prompt로도 제공)
  draft_press_structure — 사실 메모 → 보도자료 구조 초안
  check_structure       — 구조 JSON 생성 전 점검(고칠 점 목록)
  build_document        — 구조 JSON → 기관 서식 HWPX (+ 고칠 점 목록). build_from_structure는 별칭
  check_official_format — 만든 HWPX의 서식 점검
  read_hwpx, edit_hwpx  — 받은 HWPX의 문단 보기, 지정한 글만 고쳐 새 파일로
  read_form, fill_form  — 빈 서식의 표 칸 보기, 채우기
  list_ministries       — 지원 기관과 문서 종류별 지원 여부
  get_rules             — 기관·문서 종류별 서식 규칙값
이 파일에는 도구 등록과 문서 만들기만 둔다. 나머지는 옆 모듈에 있다:
  doctype.py(문서 종류 이름·조사·날짜), guide.py(작성 규칙 글·스키마·예시), structure_check.py(구조 점검·정규화),
  press_draft.py(보도자료 초안), markdown_export.py(.md 내보내기), engine/(HWPX 조립·읽기·고치기)
"""
from copy import deepcopy
import functools
import inspect
import json
import re
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult, TextContent

from . import __version__, doctypes, format_check, http_security, letter_forms, local_files, press_draft, settings
from .errors import INPUT, ISSUE_GUIDE, OUT_OF_SCOPE, ClassifiedValueError

from .engine import annex4 as A4, minutes as M, official as O, pages, plans as PL  # noqa: F401 — 기존 import 경로
from .engine import compose as C
from .engine import edit as E
from .engine import form
from .engine import report as RP

from .doctypes import press_example as _press_example  # noqa: F401
from .document_checks import _official_draft_warnings as _official_draft_warnings
from .document_dates import _normalize_official_dates as _normalize_official_dates
from .doctype import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    BLANKS_GUIDANCE, LABEL, PRESS_GUIDE, REPORT_KINDS, ROOT, STYLES, _is_letter, _josa, _label, _today, _정규화날짜,
)
from .guide import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    ANNEX4_EXAMPLE, ANNEX4_GUIDE, ANNEX4_SCHEMA, CHOOSE, COMMON_RULES, EXAMPLE_REPORT, OFFICIAL_COMMON, OFFICIAL_EXAMPLE, OFFICIAL_RULES,
    OFFICIAL_SCHEMA, ONE_PAGE_RULES, PRESS_RULES, REPORT_RULES, SCHEMA, SIMPLIFIED_RULES, _style, guide_response, guide_text,
)
from .structure_check import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    ALL_TYPES, DASH, LEAD, LETTER_LEAD, TEXT_TYPES, VERB_END, _APPROVAL_SHAPE, _CIVIL_AMOUNT, _CIVIL_END, _LETTER_MARKDOWN, _NOT_SENTENCE_DOT,
    _PLACEHOLDER, _SENTENCE_END, _TEXT_TYPES_PRESS, _as_structure, _block_shape_error, _block_text, _check_number_units, _check_simplified_structure,
    _civil_draft_warnings, _civil_inline_end, _contact_warnings, _count_sentences, _document_blanks, _infer_doc_type, _is_unit_ok,
    _letter_markdown_warnings, _normalize, _placeholder_blanks, _press_release_checks, _size_warnings, _style_warnings, _valid_disclosure,
    _validate_approval, _validate_decision, _validate_official, _validate_review_marks, _validate_sender_acting, _walk, check, checked_document,
)
from .press_draft import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    _FACTS_HINT, _KIND_SET, _body_type_for, _build_lead, _clean_subtitle, _contact_to_struct, _is_para_style, _make_quote_block, _normalize_quote_text,
    _strip_end_punctuation, draft,
)
from .markdown_export import (  # noqa: F401 — 옮긴 이름을 예전처럼 server에서도 쓸 수 있게
    _export_markdown, _number_official_body_for_md, _prepare_simplified_for_md,
)


class _InputError(ClassifiedValueError, ToolError):
    """직접 호출은 ValueError로 잡고 MCP 호출은 SDK가 만든 오류 글을 받는다."""


def _is_tool_request(context: Context | None) -> bool:
    try:
        return context is not None and context.request_context.method == "tools/call"
    except ValueError:  # 요청 밖에서 직접 만든 SDK Context
        return False


class _ReportServer(MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context | None = None,
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc, UnexpectedToolError) or not _is_tool_request(context):
                raise
            cause = exc.__cause__
            kind = cause.kind if isinstance(cause, _InputError) else INPUT
            if name not in {tool.name for tool in await self.list_tools()}:  # 찾는 도구가 이 서버에 없다
                kind = OUT_OF_SCOPE
            text = str(exc)
            texts = [text]
            structured = {"error": text, "오류 종류": kind}
            if kind == OUT_OF_SCOPE:
                texts.append(ISSUE_GUIDE)
                structured["알릴 곳"] = ISSUE_GUIDE
            return CallToolResult(content=[TextContent(type="text", text=part) for part in texts], is_error=True,
                                  structured_content=structured)


mcp = _ReportServer(
    "korean-report-hwpx", title="Korean Government Documents (공문서 HWPX — 보고서·보도자료·기안문·민원 회신문)", version=__version__,
    instructions=(
        "보고서·기안문·민원 회신문·보도자료(보도참고자료·설명자료·해명자료) 등 한글 HWPX는 직접 만들지 말고 이 로컬 도구를 쓴다.\n"
        "보도자료: get_writing_guide(doc_type='press_release', ministry=기관) → draft_press_structure → 문장 다듬기 → check_structure → build_document.\n"
        "일반: get_writing_guide → 원고를 구조 JSON으로 정리 → check_structure → build_document.\n"
        "세금 불복은 get_writing_guide(doc_type=서식 키)를 먼저 불러 세법 MCP와 이어 쓰는 순서를 확인한다.\n"
        "받은 파일 수정: read_hwpx → edit_hwpx. 빈 서식 채우기: read_form → fill_form.\n"
        "보고서는 기관을 생략하면 공통 서식이다. 목표 쪽수는 점검·생성 때 target_pages로 준다. "
        "warnings를 고쳐 다시 만들고 blanks는 사용자에게 묻는다. 원고에 없는 사실·숫자·담당자를 지어내지 않는다.\n"
        "오류 종류가 '입력'이면 인자를 고쳐 다시 부르고, '범위 밖'이면 다른 방법을 안내하고 '알릴 곳'도 사용자에게 전한다."
    ),
)


# 자주 쓰는 기관 약칭 → 정식 이름(52개 기관 이름)
_MINISTRY_ALIAS = {"과기정통부": "과학기술정보통신부", "과기부": "과학기술정보통신부", "행안부": "행정안전부", "복지부": "보건복지부",
                   "고용부": "고용노동부", "노동부": "고용노동부", "국토부": "국토교통부", "산업부": "산업통상부", "중기부": "중소벤처기업부",
                   "농식품부": "농림축산식품부", "해수부": "해양수산부", "문체부": "문화체육관광부", "여가부": "성평등가족부",
                   "식약처": "식품의약품안전처", "공정위": "공정거래위원회", "금융위": "금융위원회", "권익위": "국민권익위원회",
                   "개인정보위": "개인정보보호위원회", "인사처": "인사혁신처", "보훈부": "국가보훈부", "방통위": "방송미디어통신위원회",
                   "원안위": "원자력안전위원회", "기후부": "기후에너지환경부", "재경부": "재정경제부", "기재부": "재정경제부", "국조실": "국무조정실"}


def _tool(*, details=""):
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
                kind = e.kind if isinstance(e, ClassifiedValueError) else INPUT
                raise _InputError(str(e), kind=kind) from e
            except AttributeError as e:   # 구조의 한 조각이 기대한 객체가 아닐 때(문자열·목록) — 스택 추적 대신 스키마 안내
                raise _InputError(f"입력 형식 오류({e}) — 구조 JSON의 각 조각이 get_writing_guide(doc_type=...)의 schema·example과 같은 형태(객체/배열)인지 확인") from e
        description = inspect.getdoc(fn) or ""
        if details:
            description += "\n" + details
        return mcp.tool(description=description)(inner)
    return deco


def out_dir():
    d = local_files.output_root()
    d.mkdir(parents=True, exist_ok=True); return d


@_tool()
@letter_forms.snapshot
def get_writing_guide(doc_type: str = "report", ministry: str = "", style: str = "standard", include_examples: bool = False) -> dict:
    """구조를 쓰기 전에 문서별 작성 규칙과 예시를 확인한다. 보도자료는 이어서 draft_press_structure를 부른다.
    doc_type: report(보고서), plan(계획서), result(결과보고), press_release(보도자료), 'official'(기안문), civil_reply(민원 회신), minutes(회의록), annex4(별표 4) 또는 서식 키. auto는 종류 판단과 서식 목록.
    ministry: 기관 이름.
    style: standard(표준) 또는 simplified(간소화).
    include_examples: 보도자료 사실 메모와 초안의 짝 예시를 추가한다.
    결과는 guide, schema, style, example_<종류>. 보도자료는 press_writing, 추가 예시는 examples_press_release, 기관별 본문 방식은 ministry_style."""
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    return guide_response(doctypes.get(doc_type), ministry, style, include_examples)


@mcp.prompt(name="writing_guide", title="공문서 작성 규칙")
@letter_forms.snapshot
def writing_guide_prompt(doc_type: str = "report", ministry: str = "") -> str:
    """원고를 보고서·보도자료·기안문·민원 회신문 구조로 정리할 때의 작성 규칙과 구조 예시."""
    guide = doctypes.get(doc_type).guide
    ex = (guide.prompt_example or guide.example)(ministry)
    return guide_text(doc_type, ministry or None) + "\n\n[구조 예시]\n" + json.dumps(ex, ensure_ascii=False, indent=1)


def _read_request(structure: dict | str, doc_type: str, style: str, report_kind: str) -> tuple[dict, doctypes.DocType, list[str]]:
    """도구가 받은 구조와 문서 종류를 읽고, 옵션과 최상위 문자열 칸을 확인한다."""
    parsed = _as_structure(structure)
    doc_type = _infer_doc_type(parsed, doc_type)
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    if report_kind not in REPORT_KINDS:
        raise ValueError(f"report_kind은 'standard' 또는 'internal': {report_kind}")
    spec = doctypes.get(doc_type)
    if spec.infer:
        spec = spec.infer(parsed)
    return parsed, spec, spec.guide.string_field_errors(parsed)


@_tool()
@letter_forms.snapshot
def check_structure(structure: dict | str, doc_type: str = "", style: str = "standard", ministry: str = "",
                    target_pages: int = 0, report_kind: str = "standard") -> dict:
    """get_writing_guide(doc_type)대로 쓴 구조를 점검한다. warnings를 고친 뒤 build_document를 부른다.
    structure: 구조 JSON 객체 또는 문자열.
    doc_type: 문서 종류나 서식 키. 생략하면 구조에서 판단한다.
    style: standard(표준) 또는 simplified(간소화).
    ministry: 기관 이름. 보도자료는 해당 기관의 작성 규칙도 점검한다.
    target_pages: 보고서 목표 본문 쪽수.
    report_kind: standard(일반) 또는 internal(내부결재).
    결과는 ok, doc_type, warnings, blanks와 보고서·불복 서식의 분량."""
    structure, spec, errors = _read_request(structure, doc_type, style, report_kind)
    if errors:
        return {"ok": False, "doc_type": spec.document_key, "warnings": errors, "blanks": []}
    spec, s, w = checked_document(structure, spec, style, ministry, report_kind)
    t = spec.document_key
    result = {"ok": not w, "doc_type": t, "warnings": w, "blanks": _document_blanks(s, spec)}
    estimate = spec.build.estimate
    if estimate:
        result["분량"] = estimate(s, style=style, report_kind=report_kind, ministry=ministry)
        if target_pages > 0 and "target_pages" in spec.build.allowed_options:
            _size_warnings(s, w, target_pages, result)
    return result


@_tool()
def check_official_format(hwpx_path: str, agency: str = "", doc_type: str = "", edition: str = "") -> dict:
    """저장한 HWPX의 서식을 점검한다. 판본별 추가 점검 조합은 get_writing_guide('auto')에서 확인한다.
    hwpx_path: 점검할 HWPX 경로. HTTP에서는 기본 저장 폴더 파일만.
    agency: 판본의 발행 기관.
    doc_type: 판본의 문서 종류.
    edition: 판본 식별 번호.
    결과는 규칙별 결과(잰 값·기준값·판정·위치)와 틀린 규칙 수."""
    path = Path(hwpx_path).expanduser()
    if path.suffix.lower() == ".hwp":
        raise ClassifiedValueError(form.HWP_READ_ONLY, kind=OUT_OF_SCOPE)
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
    """빈 서식에서 fill_form으로 채울 표 칸을 찾는다.
    file: 원본 HWPX 경로. 옛 .hwp(HWP 5.x)도 읽는다(결과에 format, 고치기는 HWPX로 저장 후). HTTP에서는 기본 저장 폴더 파일만.
    결과는 fields(칸 ID·이름·현재 값), remaining_fields(비었거나 ○○○인 칸)."""
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return form.read(file, root)


@_tool()
def fill_form(file: str, values: dict[str, str | bool], out_path: str = "") -> dict:
    """read_form에서 찾은 표 칸을 채워 새 HWPX로 저장한다.
    file: 원본 HWPX 경로. HTTP에서는 기본 저장 폴더 파일만.
    values: 칸 이름이나 ID별 한 줄 문자열(체크 칸은 true/false). 이름이 겹치면 ID를 쓴다.
    out_path: 새 파일 경로. 생략하면 기본 저장 폴더에 새 이름을 쓴다. HTTP에서는 기본 저장 폴더 바로 아래만.
    결과는 path, filled, not_found, ambiguous, warnings(넘칠 수 있는 칸), remaining_fields."""
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return form.fill(file, values, out_path, root, out_dir)


@_tool()
def read_hwpx(file: str, query: str = "", include_empty: bool = False, start: int = 0, limit: int = 200, blanks: bool = False) -> dict:
    """받은 HWPX에서 edit_hwpx에 쓸 문단 ID를 찾는다.
    file: 원본 HWPX 경로. 옛 .hwp(HWP 5.x)도 읽는다(결과에 format, 고치기는 HWPX로 저장 후). HTTP에서는 기본 저장 폴더 파일만.
    query: 문단에 포함할 검색어.
    include_empty: 빈 문단도 표시한다.
    start: 시작 위치. 이어 읽을 때 next_start를 넣는다.
    limit: 한 번에 읽을 최대 문단 수.
    blanks: 채울 곳만 찾는다.
    결과는 paragraphs(id·text·where), total, 다음 위치 next_start. blanks 모드에서는 slots(빈칸, 이름표가 여럿이면 parts), part_slots, lists(명단), 생략분 not_shown."""
    root = out_dir().resolve() if http_security.current_http.get() is not None else None
    return E.read(file, root, query, include_empty, start, limit, blanks)


@_tool()
def edit_hwpx(file: str, edits: list[dict], out_path: str = "", list_blanks: bool = False) -> dict:
    """read_hwpx로 찾은 문단을 고쳐 새 HWPX로 저장한다. 고침 예시는 get_writing_guide('auto')에 있다.
    file: 원본 HWPX 경로. HTTP에서는 기본 저장 폴더 파일만.
    edits: 원본 ID 기준 고침 배열. id/text로 교체, id/fill로 이름표별 채우기, after/texts로 문단 추가, row_after/rows로 행 추가, id/delete로 삭제, find/replace로 찾아 바꾼다.
    out_path: 새 파일 경로. 생략하면 자동으로 이름을 짓는다.
    list_blanks: 새 파일의 남은 빈칸도 확인한다.
    결과는 path, changed, changes(전·후). 해당하면 warnings, old_values_left(남은 옛 날짜·수량), blanks_left."""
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
    """get_writing_guide('press_release')의 사실 메모를 보도자료 초안으로 바꾼다. 문장을 다듬고 check_structure를 부른다.
    facts: press_writing.facts_template에 맞춘 JSON 객체 또는 그 문자열("headline"은 제목).
    ministry: 기관 이름. 생략하면 facts.ministry를 쓴다.
    결과는 structure, doc_type, ministry, missing, warnings, blanks, next."""
    return press_draft.draft(facts, ministry)


def _build(doc_type, ministry, doc, dst, logo_path="", slogan_path="", placeholder_contact=True, polish=False, style="standard", report_kind="standard",
           composed=None):
    build = doctypes.get(doc_type).build
    if build.estimate and composed is not None:
        composed.save(dst)
        return dst
    options = build.options(logo_path, slogan_path, placeholder_contact, style, report_kind)
    compose = build.compose
    if polish:
        from .engine import polish as polisher
        polisher.polish(ministry, doc, dst, log=lambda m: None, build=compose, **options)
    else:
        compose(ministry, doc, dst, **options)
    return dst


@_tool()
def list_ministries() -> str:
    """기관을 고를 때 지원 여부를 확인한다. 결과는 기관, 보고서, 보도자료, 기안문, 보도자료_본문방식을 담은 JSON 배열 문자열."""
    report_agencies = set(RP.ministries())
    out = []
    for agency in [*C.ministries(), ""]:
        row = {"기관": agency or "공통(미지정)"}
        for spec in doctypes.BUILTINS.values():
            if spec.ministry_status:
                row[spec.label] = spec.ministry_status(agency, agency in report_agencies)
        body_style = ""
        if agency:
            body_style = "문단식" if C.load_rules(agency).get("style") == "para" else "□식"
        row["보도자료_본문방식"] = body_style
        out.append(row)
    return json.dumps(out, ensure_ascii=False)   # 배열 한 덩어리(dict 목록을 그대로 주면 MCP가 항목마다 TextContent로 쪼갬)


@_tool()
@letter_forms.snapshot
def get_rules(ministry: str = "", doc_type: str = "report") -> dict:
    """기관과 문서 종류에 적용할 서식 규칙을 조회한다.
    ministry: 기관 이름. 기안문과 기관을 생략한 보고서는 공통 서식.
    doc_type: 문서 종류 또는 서식 키.
    결과는 종류별 규칙 객체. 보고서는 levels(계층), gaps(간격), title_box(제목 상자), table_head(표 머리), 적용 등을 담는다."""
    return doctypes.get(doc_type).rules(ministry)


_BUILD_ARGUMENTS = """structure: 구조 JSON 객체 또는 문자열.
doc_type: 문서 종류나 서식 키. 생략하면 구조에서 판단한다.
ministry: 기관 이름. 보도자료는 필수.
out_path: HWPX 저장 경로.
logo_path: 기관 로고 그림 경로.
slogan_path: 보도자료 슬로건 그림 경로.
placeholder_contact: 보도자료의 빈 담당자 칸에 자리표시를 넣는다.
polish: 맥 한글에서 문단 자간을 다듬는다.
style: standard(표준) 또는 simplified(간소화).
export_markdown: HWPX 옆에 .md도 저장한다.
report_kind: standard(일반) 또는 internal(내부결재).
target_pages: 보고서 목표 본문 쪽수.
결과는 hwpx, doc_type, 문서종류, 기관, warnings, blanks, structure. 조건에 따라 분량, ok, md, files, download_url, 안내."""


@_tool(details=_BUILD_ARGUMENTS)
@letter_forms.snapshot
def build_document(structure: dict | str, doc_type: str = "", ministry: str = "", out_path: str = "",
                   logo_path: str = "", slogan_path: str = "", placeholder_contact: bool = True, polish: bool = False,
                   style: str = "standard", export_markdown: bool = False, report_kind: str = "standard",
                   target_pages: int = 0) -> dict:
    """보고서·보도자료(보도참고·설명·해명자료 포함)·기안문을 기관 서식 HWPX(한글 파일)로 만든다.
    구조는 get_writing_guide(doc_type)대로 쓰고 check_structure로 점검한다."""
    remote = http_security.current_http.get()
    if remote is not None:
        if polish:
            raise ClassifiedValueError("HTTP 모드에서는 polish를 사용할 수 없음", kind=OUT_OF_SCOPE)
        for image in (logo_path, slogan_path):
            if image:
                http_security.asset_path(image)
    structure, spec, errors = _read_request(structure, doc_type, style, report_kind)
    if errors:
        raise ValueError("\n".join(errors))
    source = deepcopy(structure) if structure.get("split_by_recipient") is True else None
    spec, s, w = checked_document(structure, spec, style, ministry, report_kind)
    t = spec.document_key
    build = spec.build
    selected_options = dict(polish=polish, logo_path=logo_path, slogan_path=slogan_path, export_markdown=export_markdown,
                            style=style != "standard", report_kind=report_kind != "standard", target_pages=target_pages)
    if any(value and name not in build.allowed_options for name, value in selected_options.items()):
        raise ClassifiedValueError(build.option_error, kind=OUT_OF_SCOPE)
    spec.check_ministry(ministry)
    if build.prepare:
        w.extend(build.prepare(s, ministry))
    result = {"hwpx": "", "doc_type": t, "문서종류": spec.label, "기관": ministry or "공통(미지정)", "warnings": w,
              "blanks": _document_blanks(s, spec), "structure": s}
    org = ministry if ministry and ministry != "공통" else ""
    filename_org = org
    if build.filename_org and isinstance(s.get(build.filename_org), str):
        filename_org = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', '_', s[build.filename_org]).strip(" .") or org
    dst = _dst(filename_org, s.get(build.filename_title), out_path, spec.variant_of or spec)
    if build.split_recipients and s.get("split_by_recipient") is True:
        # 수신자별 시행문(영 제12조② 단서): 수신자마다 그 수신자만 적힌 문서를 한 부씩 만든다.
        return _split_by_recipient(source, dst, lambda doc, path: build_document(
            doc, t, ministry, path, logo_path, slogan_path, placeholder_contact, polish, style, export_markdown, report_kind, target_pages))
    # table.title/caption 키를 caption 블록으로 변환 (모든 스타일)
    if build.table_titles:
        s = _convert_table_titles(s)
    render = build.render_body(s) if build.render_body else s
    if export_markdown:
        md = spec.markdown
        s_for_md = render if md.use_rendered_body else _prepare_simplified_for_md(s, style, spec)
        outline = md.outline and s.get("outline_numbering") is True
        if md.number_body or outline:
            s_for_md = _number_official_body_for_md(s_for_md, omit_single_top=md.omit_single_top, include_appendix=outline)
    composed = None
    # 저장할 문서를 한 번만 조립해 분량을 잰다(polish·로고가 있으면 따로 잰 뒤 만듦).
    if build.default_date and not str(s.get("date") or "").strip():
        s["date"] = build.default_date()
    if build.estimate:
        if not (polish or logo_path):
            options = build.options(logo_path, slogan_path, placeholder_contact, style, report_kind)
            composed = build.compose(org, s, None, **options)
        result["분량"] = build.estimate(s, style=style, report_kind=report_kind, ministry=ministry,
                                      composed=composed)
        if target_pages > 0:
            _size_warnings(s, w, target_pages, result)
            result["warnings"] = w
    def write_documents(target):
        _build(spec, org, render, target, logo_path, slogan_path, placeholder_contact, polish, style, report_kind, composed)
        # 저장용 구조는 변환 전 원본 유지
        target.with_suffix(".json").write_text(json.dumps(s, ensure_ascii=False, indent=1), "utf-8")
        if export_markdown:
            return _export_markdown(s_for_md, target, "standard", spec)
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
    """build_document와 같다(별칭). 인자와 결과는 build_document 설명을 따른다."""
    return build_document(structure, doc_type, ministry, out_path, logo_path, slogan_path, placeholder_contact, polish, style, export_markdown, report_kind, target_pages)


def main():
    import argparse
    p = argparse.ArgumentParser(prog="korean-report-hwpx", description="한국 공문서(보고서·보도자료·기안문) 기관 서식 HWPX 생성 MCP 서버")
    p.add_argument("--http", action="store_true"); p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int)
    p.add_argument("--allow-host", action="append", default=[], help="외부 접속 허용 호스트(터널 주소 등), '*'는 검사 끔")
    p.add_argument("--public-url", default=settings.get("public_url") or "",
                   help="외부에서 이 서버에 닿는 주소(예: https://xxx.trycloudflare.com). 주면 결과에 download_url을 넣는다")
    a = p.parse_args()
    if a.http:
        import sys
        from copy import deepcopy

        import uvicorn

        try:
            port = a.port if a.port is not None else int(settings.get("port") or 8002)
            if not 0 <= port <= 65535:
                raise ValueError
        except ValueError:
            p.error("PORT 또는 --port는 0~65535 사이 정수여야 함")
        token = (settings.get("http_token") or "").strip()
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
