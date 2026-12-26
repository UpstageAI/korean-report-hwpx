"""문서 종류 호환 이름, 조사와 날짜."""
from . import doctypes
from .doctypes import LABEL as LABEL, check_ministry as _check_ministry, is_letter as _is_letter, label as _label  # noqa: F401
from .document_dates import _today as _today, _정규화날짜 as _정규화날짜
from .guide_content import BLANKS_GUIDANCE as BLANKS_GUIDANCE, PRESS_GUIDE as PRESS_GUIDE, ROOT as ROOT


STYLES = ("standard", "simplified")
REPORT_KINDS = ("standard", "internal")


def _norm_type(doc_type):
    return doctypes.get(doc_type).document_key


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
