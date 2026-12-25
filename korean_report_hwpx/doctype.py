"""문서 종류 이름과 표기, 조사, 날짜처럼 여러 모듈이 함께 쓰는 것. server.py에서 옮김(동작 그대로)."""
import json
from pathlib import Path

from . import letter_forms
from .engine import annex4 as A4
from .engine import compose as C
from .engine import minutes as M
from .engine import official as O
from .engine import plans as PL

ROOT = Path(__file__).resolve().parent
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


def _today():
    import datetime
    d = datetime.date.today()
    return f"{d.year}. {d.month}. {d.day}."


def _정규화날짜(s):
    """YYYY-MM-DD / YYYY.MM.DD → YYYY. MM. DD. (server.py에서 사용)."""
    return O._정규화날짜(s) if hasattr(O, '_정규화날짜') else s
