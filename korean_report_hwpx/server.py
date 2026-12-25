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

from . import __version__, format_check, http_security, letter_forms, local_files
from .structure_limits import MAX_BYTES, validate_structure

ROOT = Path(__file__).resolve().parent
from .engine import annex4 as A4
from .engine.blank import OUTLINE_LEVELS
from .engine import compose as C
from .engine import edit as E
from .engine import form
from .engine import minutes as M
from .engine import plans as PL
from .engine import report as RP
from .engine import official as O  # _정규화날짜, _check_amount_needed, item_label 등

PRESS_GUIDE = json.loads((ROOT / "guides" / "press_writing.json").read_text("utf-8"))

LABEL = {"report": "보고서", "press_release": "보도자료", "official": "기안문", "minutes": M.LABEL, A4.DOC_TYPE: A4.LABEL}


def _is_letter(doc_type):
    return doc_type == "official" or doc_type in letter_forms.current()


def _label(doc_type):
    if doc_type in LABEL:
        return LABEL[doc_type]
    return letter_forms.current()[doc_type]["label"]
STYLES = ("standard", "simplified")
REPORT_KINDS = ("standard", "internal")

BLANKS_GUIDANCE = "blanks는 사용자가 채울 칸입니다. 무엇을 채울지 사용자에게 물어보고, 원고에 없는 내용은 지어내지 마세요."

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


# ── 작성 규칙(사용자 AI용) ──
CHOOSE = """[문서 종류 판단]
- press_release(보도자료): 언론·국민에게 대외 발표·배포하려는 글(기사체, '~했다고 밝혔다', 보도시점·담당자, 인용문 등). 기관(ministry) 지정 필수.
- report(보고서): 내부 보고·계획·검토·현황 정리용 글(추진계획, 검토안, 현황 보고, 회의 결과, 메모·요점 정리 등). 기관 선택(비우면 공통 서식).
  일정표·예산표가 드는 추진계획·실시계획은 plan(계획서), 행사·교육·용역을 마치고 정산까지 적는 글은 result(결과보고).
- minutes(회의록): 회의 정보, 안건별 발언과 의결, 참석자 서명을 남기는 문서.
- civil_reply(민원 회신문): 민원인에게 처리 결과와 근거를 문서로 알리는 글. 기관명은 원고의 org로 입력한다.
- 애매하면 report."""

COMMON_RULES = """[공통 규칙]
- 사실·숫자·고유명사·인용·일정은 원고에 있는 것만 쓴다. 원고에 없는 내용(효과 수치, 예산, 기관명, 담당자 등)을 지어내지 않는다.
- text에는 기호(□ ㅇ ○ - * ※)를 넣지 않는다 — 계층은 type으로 표시하고 기호는 서식이 붙인다. 대시(–—)·앞 공백도 넣지 않는다.
- 문장마다 핵심 문구·결과·수치는 **굵게** 한다(한 문장에 1~3곳). 날짜·장소처럼 정보만 주는 말까지 다 굵게 하지는 않는다.
- 각주 대상 단어 뒤에는 '*'를 붙이고(위첨자로 처리) 바로 아래 note 블록에 설명.
- 약어·전문 용어·규모(예: PoC, 시상 규모) 같은 보충 설명은 문장 안에 늘어놓지 말고 단어 뒤 '*'(두 번째는 '**')와 바로 아래 note 블록으로 단다.
- 표·통계·일정·세부 목록 같은 참고 자료는 appendix로 빼고, 본문 해당 문장 끝에 '참고 1'(보도자료) 또는 '붙임 1'(보고서)을 적는다.
- 담당자·전화가 원고에 없으면 비운다(보도자료는 placeholder_contact=True면 '○○과 / 김○○ / 044-000-0000' 자리표시).
- 날짜는 '2026. 10. 7.(수)', 시각은 '14:00'. 연·월·일 뒤 온점 다음은 빈칸 하나(행정안전부 공문서 작성법, 영 제7조⑤) — '11.3.'처럼 붙여 쓰지 않는다.
  본문 문장 안의 날짜·숫자+단위 빈칸은 줄 끝에서 갈라지지 않도록 묶음 빈칸(<hp:nbSpace/>)으로 저장되므로 한글 화면에는 '11. 3.(화)'로 보인다(태그만 떼는 텍스트 추출기에서는 '11.3.(화)'처럼 붙어 보일 수 있으나 압축한 것이 아님). 표 칸은 보통 빈칸 그대로."""

REPORT_RULES = """[보고서(개조식) 규칙]
- title: 보고서 제목 한 줄(예: '○○ 추진계획(안)', '○○ 현황 보고'). date: 원고에 작성일이 명시된 경우에만 '2026. 10. 7.' 형식으로 넣고, 없으면 ""(서버가 오늘 날짜로 채움). 날짜를 추정해 지어내지 않는다. dept: 작성 부서, 없으면 "".
- body 블록 type:
  "h": 소제목('Ⅰ. 추진 배경', 'Ⅱ. 현황 및 문제점', 'Ⅲ. 추진 방안'처럼 로마 숫자. 짧은 원고면 생략)
  "l1": □ 대항목 — 한 문장에 주체·언제·무엇·결과를 압축한 두괄식 결론(두 문장 이상 금지). 예: '○○부는 10. 28.(수) △△에서 □□를 개최하여 우수과제 30건을 시상함'
  "l2": ㅇ 중항목 — □의 근거·세부
  "l3": - 소항목 — ㅇ의 하위 나열
  "l4": 세항목 — l3의 하위 나열. 표준·간소화 모두 가)·나)·다) 순으로 자동 부여하고 상위 항목이 바뀌면 가)부터 다시 시작. text에는 번호 없이 내용만 입력.
  "note": * 각주, "ref": ※ 참고·유의 사항
  "caption": 표 제목(꺾쇠 없이), "table": rows 2차원 배열(첫 행 머리) — 예산·일정·현황 수치는 표로
  셀 병합은 시작 칸에 {"text": "값", "merge": {"row": 2, "col": 1}}로 입력한다. row는 차지할 행 수, col은 차지할 열 수(생략 시 1)다.
  배열의 행·열 위치를 유지하고 병합으로 덮이는 칸은 빈 문자열로 둔다. 간소화 보고서와 Markdown에서는 같은 값을 덮인 칸에 반복한다.
  표는 가능하면 4열 이하. 긴 설명은 '요지' 한 칸에 모으고, 법원·일자처럼 짧은 정보는 문서번호 칸에 함께 적는다. 표마다 앞에 caption을 둔다
- 계층을 건너뛰지 않는다(□ 다음 바로 - 금지).
- 문장은 명사형으로 끝낸다(~함, ~임, ~됨, ~ 예정, ~ 필요). '~합니다·~했다' 금지.
- 개요(일시·장소·참석·주요 내용·주최)는 문장으로 늘어놓지 말고 2열 표로(구분|내용) 묶는다.
- 세부 자료는 appendix: [{"title":"붙임 1","heading":"제목","body":[블록...]}]."""

SIMPLIFIED_RULES = """[간소화 모드 규칙] style="simplified" 지정 시 적용.
- 항목 기호(□ ㅇ ○ - * ※) 대신 단계별 번호 사용: 소제목은 Ⅰ. Ⅱ. Ⅲ., 대항목은 1. 2. 3., 중항목은 가. 나. 다., 소항목은 1) 2) 3), 그 아래는 가) 나) 다). 번호는 서버가 구조 JSON의 계층 수준(level)에서 자동 부여하며, 사용자가 번로를 직접 쓰지 않는다.
- 단계별 들여쓰기 유지됨.
- 서술식 문장 허용: ~합니다·~했다 등 동사형 종결도 사용 가능(명사형 종결 경고 없음).
- 제목 상자(테두리·음영) 없이 일반 제목 문단으로 표시.
- 표 머리 음영 없음.
- 표 제목: caption 블록을 앞에 두거나, table 블록의 title/caption 키에 표 제목을 직접 지정하면 서버가 표 바로 위에 '〈표 1〉 제목' 형식으로 자동 번호 부여한다. 두 방식 모두 표마다 번호가 증가한다.
- 표 셀 병합 금지: 구조에 병합이 있으면 같은 값을 행마다 반복하도록 풀어 쓴다.
- check_structure가 간소화 규칙(번호 수준 건너뜀, 표 제목 누락, 병합 사용, 5단계 초과)을 점검.
- export_markdown=True이면 같은 구조로 .md 파일을 HWPX 옆에 함께 저장(GFM 표, 병합 없이, 번호 위계는 #, ##, ###와 번호 텍스트)."""

PRESS_RULES = """[보도자료 규칙]
- title: 핵심 한 줄. subtitles: 부제 명사문 1~2개(앞뒤 '-' 없이).
- release: 보도시점(예: '2026. 10. 7.(수) 조간', '배포 즉시'), 없으면 "". distribute: 배포 일시, 없으면 "".
- kind: '보도자료'(기본)·'보도참고자료'·'설명자료'·'해명자료' 중 선택(머리 이름). 없으면 '보도자료'.
- body 블록 type — 기관 본문 방식에 맞춘다(get_writing_guide의 ministry_style):
  문단식 기관 → "p"(기사체 문단, 첫 문단은 누가·언제·무엇), 하위 나열이 필요할 때만 "l2"(ㅇ)·"l3"(-)
  □식 기관 → "l1"(□ 대항목, 두괄식 한 문장), "l2"(ㅇ), "l3"(-)
  공통 → "note"(*), "ref"(※), "caption", "table"(rows), "box"(lines: 강조 상자), "image"(path, width_mm)
- 기관장 인용은 본문 끝(마지막 문단), 형식 '○○○ 장관은 "…."라고 말했다.'
- contact: {"dept": 부서명, "people": [[구분, 직위, 이름, "(전화)"], ...]}. 원고에 있으면 본문에서는 뺀다.
- 참고 자료는 appendix: [{"title":"참고 1","heading":"제목","body":[블록...]}]."""

EXAMPLE_REPORT = {
    "title": "○○ 서비스 도입 추진계획(안)", "date": "2026. 10. 7.", "dept": "○○과",
    "body": [{"type": "h", "text": "Ⅰ. 추진 배경"},
             {"type": "l1", "text": "민원 창구 대기 시간 장기화로 개선 필요"},
             {"type": "l2", "text": "하루 평균 창구 민원 약 400건, 재방문 비율 18%"},
             {"type": "l3", "text": "서류 미비로 인한 재방문이 대부분임"},
             {"type": "caption", "text": "소요 예산"}, {"type": "table", "rows": [["구분", "금액(억 원)"], ["시스템 구축", "2"]]},
             {"type": "table", "title": "서식별 비교", "rows": [["구분", "값"], ["가", "100"]]},
             {"type": "l1", "text": "단계별 확대 예정 붙임 1"}],
    "appendix": [{"title": "붙임 1", "heading": "세부 일정", "body": [{"type": "l1", "text": "1~2월 시범 운영"}]}]}

OFFICIAL_EXAMPLE = {
    "org": "행정안전부", "to": "수신자 참조", "via": "",
    "title": "2026년 공공부문 AI 업무도구 실증 참여 안내",
    "body": [
        {"type": "l1", "text": "국산 AI 모델 실증(POC) 참여 기관을 다음과 같이 안내합니다."},
        {"type": "l2", "text": "실증 기간: 2026. 11. 2. ~ 2026. 12. 19."},
        {"type": "l2", "text": "실증 범위: 업무 단위 도구의 시제품(POC·MVP) 수준"},
        {"type": "l3", "text": "문서 기반 추출·요약·분류, 법령 근거를 붙인 검토, 서식 채우기"},
        {"type": "l3", "text": "민원 분류·배정 같은 정형 판단"},
        {"type": "l1", "text": "참여를 희망하는 기관은 2026. 10. 31.까지 참여 신청서를 제출해 주시기 바랍니다."},
        {"type": "l2", "text": "실증 지원 예산은 기관당 금5,000,000원(금오백만원) 한도입니다."},
        {"type": "table", "rows": [["구분", "내용", "기한"], ["신청", "참여 신청서 제출", "2026. 10. 31."], ["선정", "결과 통보", "2026. 11. 7."]]}],
    "attachments": ["실증 참여 신청서 1부.", "실증 참여 안내문 1부."],
    "recipients": ["기획재정부장관", "국세청장", "조달청장"],
    "sender": "행정안전부장관",
    "approval": {
        "drafter": {"title": "주무관", "name": "", "mark": "★"},
        "reviewers": [{"title": "디지털정부과장", "name": "", "opinion": False}, {"title": "디지털정부국장", "name": "", "opinion": True}],
        "approver": {"title": "차관", "name": ""},
        "coordinators": [{"title": "정보공개정책과장"}]},
    "doc_no": {"issue": "디지털정부과-1234", "issue_date": "2026. 10. 14.", "receive": "", "receive_date": ""},
    "contact": {"zip": "30112", "address": "세종특별자치시 한누리대로 411", "homepage": "www.mois.go.kr",
                "phone": "044-000-0000", "fax": "044-000-0001", "email": "○○○@korea.kr", "disclosure": "공개"}}
SCHEMA = {
    "report": {"title": "str(필수)", "date": "str", "dept": "str", "body": "[블록 또는 l4(세항목, text: str)]", "appendix": "[{title, heading, body:[블록 또는 l4]}]"},
    "press_release": {"release": "str", "distribute": "str", "title": "str(필수)", "subtitles": "[str]", "body": "[블록]",
                      "appendix": "[{title, heading, body:[블록]}]", "contact": "{dept: str, people: [[구분, 직위, 이름, (전화)]]}",
                      "kind": "str(보도자료|보도참고자료|설명자료|해명자료, 선택)"},
    "블록": {"h|l1|l2|l3|note|ref|p|caption": {"type": "...", "text": "str"}, "table": {"type": "table", "rows": "[[str]]", "title|caption": "str(표 제목, 선택)"},
             "box": {"type": "box", "lines": "[str]"}, "image": {"type": "image", "path": "str", "width_mm": "int", "caption": "str(선택)"}},
}


def _style(ministry):
    return "문단식(기호 없는 기사체 문단 위주)" if C.load_rules(ministry).get("style") == "para" else "□식(□→ㅇ→- 개조식)"


OFFICIAL_COMMON = """[공통 규칙]
- 사실·숫자·고유명사·일정은 원고에 있는 것만 쓴다. 없는 내용(예산, 기관명, 담당자, 문서번호 등)은 비워 두고 지어내지 않는다.
- text에는 기호·번호(□ ㅇ - 1. 가.)와 대시(–—)를 넣지 않는다. 꼭 강조할 말만 **굵게** 한다.
- 날짜는 '2026. 10. 7.(수)', 시각은 '14:00'(영 제7조⑤). 날짜와 숫자+단위는 줄 끝에서 갈라지지 않게 서버가 묶는다."""

OFFICIAL_RULES = """[기안문·시행문(별지 제1호서식) 규칙 — doc_type="official"]
먼저 채울 것
- org(행정기관명), title, body, approval은 필수. 상급기관은 "국무조정실 ○○위원회"처럼 한 줄로 함께 적는다.
- to: "내부결재" | "○○장관(○○과장)" | "수신자 참조"(이때 recipients에 수신자 목록). via(경유)는 없으면 비운다.
- sender: 발신 명의(기관장 등). to가 "내부결재"면 비운다(영 제13조③).
- body: l1~l6 항목과 table(rows)·lines(문자열 배열). 번호는 서버가 1., 가., 1), 가), (1), (가) 순서로 붙인다. 항목이 하나뿐인 l1에는 번호를 붙이지 않는다.
  관련 문서가 있으면 첫 항목에 "관련: ○○과-0000(2026. 10. 1.)"처럼 적고, 다음 항목에 용건, 그 아래 l2로 일시·장소·대상처럼 나눠 적는다.
- 금액은 "금1,200,000원(금일백이십만원)"처럼 한글을 함께 적는다(시행규칙 제2조②).
- attachments: "교육 계획 1부."처럼 이름과 부수. "붙임"과 번호, 마지막의 "끝."은 서버가 붙이므로 적지 않는다(제4조④⑤).
- approval: drafter({title, name, mark}), reviewers([{title, name, opinion}]), approver({title, name}), coordinators([{title}]).
  mark는 발의자 "★", 보고자 "⊙"(제6조①). 원고에 성명이 없으면 name을 비운다.
- doc_no({issue, issue_date, receive, receive_date}), contact({zip, address, homepage, phone, fax, email, disclosure}).
  disclosure는 "공개" | "부분공개" | "비공개". 뒤의 둘은 "비공개(5)"처럼 정보공개법 제9조제1항의 호 번호를 적는다.
해당할 때만 쓰는 것(원고에 그런 말이 없으면 넣지 않는다)
- 전결·대결: approver에 decision("전결"|"대결")과 date. approver는 실제로 결재한 사람이고 서명하지 않는 기관장 칸은 만들지 않는다(시행규칙 제7조).
  위임전결 사항을 대결하면 approval.absent_approver({title: 전결권자 직위})를 더한다.
- 검토 생략: 그 검토자에 name 대신 absent_reason("출장" 등). 다른 의견: 그 검토자·협조자에 opinion: true, 내용은 opinions([{text, by}])(영 제9조). 시행문이면 as_dispatch: true로 의견 내용을 뺀다.
- sender_acting({type: "권한대행"|"직무대리", title, name}): 발신 명의를 대신할 때(시행규칙 제10조). 보조기관 직무대리는 title 없이.
- seal_omission("관인생략"|"서명생략"): 단순한 자료요구·업무연락·통보 등에만(시행규칙 제11조④·별표 1). "서명생략"은 보조기관·보좌기관 사이 문서만.
- split_by_recipient: true — 수신자마다 그 수신자만 적은 시행문을 한 부씩(영 제12조②). 결과는 files.
- page_number_format: "total" — 쪽 번호를 4-1, 4-2처럼(순서가 중요한 문서, 시행규칙 제18조제1호).
- 표의 빈 행: 본문이 표로 끝나고 아래 행이 비면 서버가 "이하 빈칸"을 넣고 "끝."을 뺀다(제4조⑤2호). 뒤쪽 칸만 비었으면 blank_below: true일 때만 넣고, false면 넣지 않는다."""


OFFICIAL_SCHEMA = {
    "org": "str(필수)", "to": "str(필수)", "via": "str", "title": "str(필수)",
    "body": "[{type: l1~l6, text: str} | {type: table, rows: [[str]], blank_below?: bool} | {type: lines, lines: [str]}]",
    "attachments": "[str]", "recipients": "[str]", "sender": "str",
    "approval": "{drafter: {title, name, mark}, reviewers: [{title, name, opinion?, absent_reason?}], approver: {title, name, decision?, date?}, "
                "coordinators: [{title, opinion?}], absent_approver?: {title}}",
    "doc_no": "{issue, issue_date, receive, receive_date}", "contact": "{zip, address, homepage, phone, fax, email, disclosure}",
    "선택": "sender_acting, seal_omission, opinions, as_dispatch, split_by_recipient, page_number_format, outline_numbering",
}
SCHEMA["civil_reply"] = {
    "org": "str", "to": "str", "via": "str", "title": "str(필수)",
    "body": "[{type: l1~l6|p|table|lines, text|rows|lines, role?: conclusion|basis|appeal}]",
    "is_disposition": "bool(처분 통지 여부)", "is_refusal": "bool(민원 내용 거부 여부)",
    "end_mark": "끝.", "attachments": "[str]", "sender": "str", "recipients": "[str]",
    "approval": "{drafter: {title, name, mark}, reviewers: [{title, name, opinion}], approver: {title, name}, coordinators: [{title}]}",
    "doc_no": "{issue, issue_date, receive, receive_date}",
    "contact": "{dept, name, zip, address, homepage, phone, fax, email, disclosure}",
}


ONE_PAGE_RULES = """[1쪽 보고서] 사용자가 "1쪽", "한 장", "1페이지" 보고서를 원하면 적용한다(N쪽이면 같은 방식으로 N쪽).
- 목표는 보고받는 사람이 읽고 되묻지 않는 것이다. 짧게 줄이는 게 아니라 핵심을 압축해 본문 1쪽을 꽉 채운다.
- 첫 장이 보고의 전부다. 읽는 사람은 첫 장만 보고 결론을 잡고, 궁금한 것만 바로 붙임으로 가서 확인한다.
- 주요 내용 □마다 무엇을·왜·누가·언제·얼마(숫자)를 ㅇ과 -로 받친다. 한 줄짜리 □만 나열하지 않는다.
- 안건·과제·일정처럼 여럿을 나열하는 것은 본문 표로 압축한다.
- 본문에 다 못 담는 세부는 붙임으로 받친다: 주요 내용 하나당 붙임 하나(세부·표), 마지막 붙임은 출처(매체·제목·날짜). 본문 해당 □ 끝에 '붙임 N'을 적는다.
- 시사점(조치 계획)은 우리 기관이 할 일을 기한과 함께 쓴다.
- check_structure와 build_document에 target_pages=1을 넘겨 분량을 잰다. 돌려받은 '분량'(본문 쪽수·마지막 쪽 채움)과 경고를 보고, 넘치면 세부를 붙임으로 옮기고, 덜 차면 주요 내용 세부를 보강해 다시 만든다.
- 끝내기 전에 보고받는 사람이 물을 질문 3개를 떠올려 본문이나 붙임에 답이 있는지 확인한다.
- 1쪽 보고서는 줄이는 문서가 아니라 꽉 채우는 문서다 — '본문이 1쪽을 넘음' 경고가 나오면 항목을 단순 삭제하지 말고, 본문은 핵심 수치·표로 압축하고 세부는 주요 내용마다 붙임으로 옮긴다.
- 기관 서식(예: 행정안전부)은 □ 항목 전체가 제목 서체(HY헤드라인M, 굵게 보임)로 찍히는 규칙이라 **…** 키워드 강조가 드러나지 않는다. 키워드 강조만 원하면 ministry를 비워 공통 서식으로 만든다."""

ANNEX4_GUIDE = (
    '법정 서식(별표 4)은 doc_type="annex4"로 선택합니다. '
    'title은 서식 명칭이고 pages에는 한 쪽씩 body 블록을 넣습니다. '
    '표의 첫 행이 회색 제목 칸이면 head를 true로 지정하세요. ' + A4.PAGE_WARNING
)
ANNEX4_SCHEMA = {"title": "str", "pages": "[{body: [{type: p, text: str} | {type: table, rows: str[][], head?: bool}]}]"}
ANNEX4_EXAMPLE = {
    "title": "신청서",
    "pages": [{"body": [{"type": "table", "head": True, "rows": [["성명", "신청일"], ["", ""]]}]}],
}


@letter_forms.snapshot
def guide_text(doc_type="report", ministry=None, style="standard"):
    t = _norm_type(doc_type)
    if t == A4.DOC_TYPE:
        return ANNEX4_GUIDE
    # 기안문은 종류를 이미 고른 뒤라 판단 기준을 빼고, 기안문에 쓰지 않는 각주·붙임 구조 규칙도 뺀다.
    parts = [OFFICIAL_COMMON] if t == "official" else [CHOOSE, COMMON_RULES]
    if t in ("report", "auto"): parts.append(REPORT_RULES)
    kind = PL.variant(doc_type)
    if kind:
        parts += [PL.RULES[kind], PL.BLOCK_GUIDE]
    elif t in ("report", "auto"):
        parts.append(ONE_PAGE_RULES)
    if t in ("press_release", "auto"):
        parts.append(PRESS_RULES)
        parts.append("\n".join(PRESS_GUIDE["guide"]))
    if t == "official": parts.append(OFFICIAL_RULES)
    if t in ("minutes", "auto"):
        parts.append('[회의록 — doc_type="minutes"] 회의 정보, 참석자, 안건별 발언 요지와 의결 결과를 입력하세요. '
                     '누락 칸에는 ○○○을 표시하고, 참석자 서명 칸은 수기 서명을 위해 비워 둡니다.')
    forms = letter_forms.current()
    if t in forms:
        form = forms[t]
        heading = f'[{form["label"]} — doc_type="{t}"]'
        if t != "civil_reply":
            heading += f' 근거: {form["basis"]}'
        lines = [heading, *("- " + line for line in form["guide"])]
        if t != "civil_reply" and form["required_roles"]:
            required = ", ".join(f'{item["label"]}(role={item["role"]})' for item in form["required_roles"])
            lines.append(f"- 필수 본문 블록: {required}")
        parts.append("\n".join(lines))
    if t == "auto":
        parts.append(ANNEX4_GUIDE)
        parts.append("[공문형 서식] doc_type을 명시하여 작성 안내와 예시를 확인하세요.\n" + "\n".join(
            f'- {key}({form["label"]}): {form["when"]}' for key, form in forms.items() if key != "civil_reply"
        ))
    if ministry and ministry in C.ministries(): parts.append(f"[기관] {ministry} — 보도자료 본문 방식: {_style(ministry)}")
    if style == "simplified":
        parts.append(SIMPLIFIED_RULES)
    parts.append("[순서] 원고 → 위 규칙으로 구조 JSON 작성 → check_structure(선택) → build_document → warnings가 있으면 고쳐 다시 build_document")
    parts.append(BLANKS_GUIDANCE)
    return "\n\n".join(parts)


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
    w = []
    body = s.get("body") or []
    # 본문 문장 블록: type이 p·l1·l2·l3인 블록 (순서 유지)
    text_blocks = [(i, b) for i, b in enumerate(body) if b.get("type") in _TEXT_TYPES_PRESS]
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
    table_count = 0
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
            table_count += 1
            rows = b.get("rows") or []
            for ri, r in enumerate(rows):
                for ci, cell in enumerate(r):
                    if isinstance(cell, dict) and cell.get("merge"):
                        w.append(f"{where}: 표 셀 병합 사용 — 간소화 모드는 병합 금지, 같은 값을 행마다 반복할 것")
    if max_level > 4:
        w.append(f"간소화 모드: 5단계({max_level}단계) 초과 — 간소화 모드는 Ⅰ.→1.→가.→1)→가) 4단계까지만 지원")
    # 표 제목 점검
    for where, b in _walk(s):
        if b.get("type") == "table":
            # 직전 블록이 caption인지 확인
            pass  # _normalize에서 이미 점검함
    return w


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


def _norm_type(doc_type):
    t = letter_forms.normalize_name(doc_type or "auto")
    if PL.variant(t):
        return "report"
    t = {"보고서": "report", "보도자료": "press_release", "press": "press_release", "자동": "auto",
         "회의록": "minutes", "기안문": "official", "시행문": "official", "민원 회신문": "civil_reply", "민원회신문": "civil_reply"}.get(doc_type, t)
    if t == letter_forms.normalize_name(A4.LABEL):
        return A4.DOC_TYPE
    forms = letter_forms.current()
    types = ("auto", *LABEL, *forms)
    if t in types:
        return t
    for key, form in forms.items():
        if t == letter_forms.normalize_name(form["label"]) or t in map(letter_forms.normalize_name, form.get("aliases", [])):
            return key
    choices = "·".join(repr(kind) for kind in types)
    raise ValueError(f"doc_type은 {choices} 중 하나: {doc_type}")


def _josa(word, pair="은/는"):
    """조사 붙이기: 끝 공백·괄호 묶음·닫는 따옴표를 번갈아 뗀 뒤 마지막 글자로 판단.
    한글 음절은 받침 유무, 숫자는 끝자리, 라틴 문자는 L·M·N·R 여부로 앞/뒤 조사 결정."""
    front, back = pair.split("/")
    s = word
    # 끝 공백, 괄호 묶음, 닫는 따옴표를 더 뗄 것이 없을 때까지 번갈아 제거
    while True:
        before = s
        s = s.rstrip()
        # 끝 괄호 묶음 제거: "("와 ")"가 모두 있고 ")"로 끝나면 "("부터 ")"까지 제거
        if s.endswith(")") and "(" in s:
            idx = s.rfind("(")
            if idx >= 0:
                s = s[:idx].rstrip()
        # 끝 닫는 따옴표 제거
        if s and s[-1] in "」』'\"":
            s = s[:-1].rstrip()
        if s == before:
            break
    if not s:
        return back
    last = s[-1]
    # 한글 음절: 받침 유무로 판단
    if "\uAC00" <= last <= "\uD7A3":
        return front if ((ord(last) - 0xAC00) % 28) != 0 else back
    # 숫자: 0·1·3·6·7·8 → 앞, 2·4·5·9 → 뒤
    if last.isdigit():
        return front if last in "013678" else back
    # 라틴 문자: L·M·N·R → 앞, 그 밖 → 뒤
    if "A" <= last.upper() <= "Z":
        return front if last.upper() in "LMNR" else back
    return back


def _check_ministry(ministry, doc_type):
    if doc_type == "press_release":
        if ministry not in C.ministries():
            raise ValueError(f"보도자료는 기관 지정이 필요합니다(52개 중 하나, list_ministries 참고): {ministry or '(없음)'}")
    elif doc_type not in letter_forms.current() and ministry and ministry not in ("공통",) and ministry not in C.ministries():
        raise ValueError(f"지원하지 않는 기관: {ministry} (list_ministries 참고, 비우면 공통 서식)")


_KIND_SET = {"보도자료", "보도참고자료", "설명자료", "해명자료"}
_TEXT_TYPES_PRESS = ("p", "l1", "l2", "l3")  # 본문 문장 블록 유형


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


@_tool()
def draft_press_structure(facts: dict | str, ministry: str = "") -> dict:
    """사실 메모를 보도자료 구조 JSON 초안으로 옮긴다. facts는 산문이 아니라 JSON 객체(또는 그 문자열)이며,
    필드는 get_writing_guide(doc_type='press_release')의 press_writing.facts_template을 따른다
    (headline, release, who, when, what 또는 lead, background, points, numbers, plan, quote, appendix, contact; 설명·해명자료는 kind, issue, position, grounds).
    예: {"headline": "○○ 시행", "release": "2026. 11. 3.(화) 조간", "who": "○○부(장관 ○○○)", "when": "11월 3일(화)", "what": "○○를 시행한다", "points": ["..."], "contact": {"dept": "○○과", "people": [["담당자", "사무관", "김○○", "044-000-0000"]]}}
    메모에 없는 문장·숫자·이름을 만들지 않는다. 붙이는 고정 말은 조사(은/는), “ ”라고, ”라며, “, 인용 동사, 표 머리 구분·수치·기준·비교, 주요 수치, 참고 N뿐이다."""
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


def _today():
    import datetime
    d = datetime.date.today()
    return f"{d.year}. {d.month}. {d.day}."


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


def _정규화날짜(s):
    """YYYY-MM-DD / YYYY.MM.DD → YYYY. MM. DD. (server.py에서 사용)."""
    return O._정규화날짜(s) if hasattr(O, '_정규화날짜') else s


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
