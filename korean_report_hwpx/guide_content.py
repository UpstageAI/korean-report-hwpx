"""작성 안내 원문·스키마·예시. 종류별 조합과 순서는 doctypes에서 정한다."""
import json
from pathlib import Path

from .engine import annex4 as A4
from .engine import compose as C

ROOT = Path(__file__).resolve().parent
PRESS_GUIDE = json.loads((ROOT / "guides" / "press_writing.json").read_text("utf-8"))

BLANKS_GUIDANCE = "blanks는 사용자가 채울 칸입니다. 무엇을 채울지 사용자에게 물어보고, 원고에 없는 내용은 지어내지 마세요."


BUILD_FILES = """[만들 때 고를 수 있는 것]
- out_path는 저장 폴더 안의 경로다. 로컬에서 폴더를 주면 기본 이름으로 저장하고 확장자가 없는 파일명에는 .hwpx를 붙인다. 같은 이름의 .json에 구조도 저장한다.
- logo_path에는 문서에 넣을 기관 로고 그림의 경로를 준다."""

POLISH_OPTION = "- polish=True이면 맥 한글의 실제 줄 배치에 맞춰 문단별 자간을 다듬는다. 수 분 걸릴 수 있으며 HTTP에서는 쓸 수 없다."
MARKDOWN_OUTPUT = "- export_markdown=True이면 HWPX 옆에 같은 구조의 .md를 저장한다. 표는 병합 없는 GFM 표로 옮긴다."

OUTLINE_GUIDANCE = "- structure.outline_numbering을 true로 두면 본문 l1~l6에 한글에서 편집할 수 있는 개요 번호(1., 가., 1), 가), (1), (가))를 붙인다."

INTERNAL_REPORT = """[내부결재 보고서]
- report_kind='internal'을 점검과 생성에 함께 준다. 제목 상자의 라벨을 빼고 쪽 번호는 '- n -', 작성일·부서는 "'26. 10. 8.(목) / 과·팀명"으로 표시한다.
- 결재란을 넣으려면 structure.approval에 기안자 drafter와 결재권자 approver를 넣고, 검토자가 있으면 reviewers 배열에 결재 순서대로 넣는다.
  각 사람은 {"title": "직위", "name": "성명"}으로 적는다. name을 생략하면 서명 칸이 빈다. 결재란은 기본 배치이므로 기관 원본과 위치를 대조한다."""

PRESS_BUILD = """[보도자료를 만들 때]
- slogan_path에는 담당자 표 아래에 넣을 슬로건 그림 경로를 준다.
- 초안은 메모의 사실을 그대로 쓰고 조사, 인용 표현, 수치 표의 머리와 제목, 참고 번호를 붙인다. 문장을 다듬은 뒤 check_structure에 ministry를 주어 리드·제목·인용·숫자·쉬운 말을 점검한다."""

FILE_TOOLS = """[받은 HWPX의 문단 고치기]
read_hwpx에서 원본 문단 ID를 확인한 뒤 edit_hwpx의 edits 배열에 필요한 고침만 넣는다. 각 고침의 예는 다음과 같다.
- {"id": "s0.p3", "text": "새 글"}은 문단 글을 바꾼다. 빈 문자열은 글만 비운다. 달라진 글자만 바꾸므로 부분 서식이 남는다.
- {"id": "s0.p3", "fill": {"성명": "신청인", "전화": "000-0000-0000"}}은 한 문단에 이름표가 여럿일 때 고른 이름표의 빈자리만 채운다. 이름표는 read_hwpx(blanks=True)의 parts에 있다.
- {"after": "s0.p3", "texts": ["새 문단"]}은 같은 모양의 문단을 바로 뒤에 넣는다.
- {"row_after": "s0.p12", "rows": [["1", "담당 부서", ""]]}는 표 행을 복사해 뒤에 넣는다. 행마다 칸 수를 맞춘다. 빈 행부터 채우고 모자랄 때 추가한다. 세로로 합친 칸 자리에는 ""를 적으면 그 칸이 새 행까지 늘어난다(본뜬 행이 합친 칸의 마지막 행이어도 같다. 가로로 합친 칸은 한 칸으로 센다). 표·그림·누름틀이 든 행은 복사할 수 없다.
- {"id": "s0.p4", "delete": true}는 문단을 지운다.
- {"find": "2026년", "replace": "2027년"}은 다른 고침을 마친 뒤 ID로 바꾼 문단과 새로 넣은 문단을 제외하고 찾아 바꾼다.
서식을 채울 때는 read_hwpx(blanks=True)의 slots(이름 있는 빈칸·날짜 빈자리·선택 칸 등)와 lists(명단의 열 이름과 행별 문단 ID)를 원고와 짝짓는다. 표의 한 줄 입력은 read_form과 fill_form으로 채울 수 있다.
한 문단에 이름표가 여럿이면 slots의 parts(이름 name, 빈자리 범위 start 이상 end 미만)를 보고, slots에 없던 그런 문단은 part_slots에 있다.
금액·기간은 단위 앞의 빈자리를 채운다. 제출일과 제출기한이 함께 있으면 parts에 표시된 날짜 이름을 쓴다. 값이 길어 다음 이름표의 탭 위치를 맞추기 어려우면 warnings에 해당 이름표가 나온다.
고친 곳의 전후(changes)를 보여 주고 old_values_left에 남은 날짜·수량도 고칠지 묻는다. list_blanks=True이면 blanks_left에 남은 빈칸과 새 문서 기준 ID를 준다.
옛 .hwp(HWP 5.x)는 read_hwpx·read_form으로 읽기만 된다(결과에 format: "hwp"). 고치거나 채우려면 한글에서 HWPX로 저장한 뒤 edit_hwpx·fill_form을 쓴다. 암호·배포용·HWP 3.x 문서는 읽지 않는다.
fill_form·edit_hwpx는 새 이름으로 저장한다. 로컬 out_path는 폴더도 가능하고 확장자를 생략하면 .hwpx를 붙인다. HTTP에서 읽거나 쓸 때는 기본 저장 폴더 바로 아래의 HWPX를 지정한다.

[저장한 HWPX의 판본별 서식 점검]
check_official_format의 agency, doc_type, edition이 모두 일치하면 글자 크기와 행간 등 판본별 규칙도 점검한다.
- 화학물질안전원 / 연구과제 보고서 / 140076265 (요약문·서론의 쪽 번호 설정 포함)
- 국민권익위원회 / 표준 의결서 / 11-1140100-000055-01 (관련법령란)
좌표나 적용 정보를 확인할 수 없는 규칙은 '잴 수 없음'으로 표시한다."""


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
  장 제목 모양(선택): structure.heading_style = "plain"(기본, 일반 문단) | "box"(상자: 1칸 표, 네 변 가는 선) | "band"(띠: 번호 칸 색 바탕·흰 글자 + 제목 칸).
  장 제목 위 간격만 바꾸려면 structure.heading_space_before = 0~40(pt, 본문 장 제목 기본 10). 사용자가 장 제목을 본문과 떼어 달라고 하거나 기관 문서가 상자·띠를 쓰면 box·band를 고른다.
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
REPORT_SCHEMA = {"title": "str(필수)", "date": "str", "dept": "str", "body": "[블록 또는 l4(세항목, text: str)]", "appendix": "[{title, heading, body:[블록 또는 l4]}]"}
PRESS_SCHEMA = {"release": "str", "distribute": "str", "title": "str(필수)", "subtitles": "[str]", "body": "[블록]",
                      "appendix": "[{title, heading, body:[블록]}]", "contact": "{dept: str, people: [[구분, 직위, 이름, (전화)]]}",
                      "kind": "str(보도자료|보도참고자료|설명자료|해명자료, 선택)"}
BLOCK_SCHEMA = {"h|l1|l2|l3|note|ref|p|caption": {"type": "...", "text": "str"}, "table": {"type": "table", "rows": "[[str]]", "title|caption": "str(표 제목, 선택)"},
             "box": {"type": "box", "lines": "[str]"}, "image": {"type": "image", "path": "str", "width_mm": "int", "caption": "str(선택)"}}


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
CIVIL_SCHEMA = {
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


MINUTES_GUIDE = ('[회의록 — doc_type="minutes"] 회의 정보, 참석자, 안건별 발언 요지와 의결 결과를 입력하세요. '
                 '누락 칸에는 ○○○을 표시하고, 참석자 서명 칸은 수기 서명을 위해 비워 둡니다.')
