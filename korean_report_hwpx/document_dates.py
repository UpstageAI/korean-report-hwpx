"""작성일과 공문 결재·본문 날짜의 표기."""
from .engine import official as O


def _today():
    import datetime
    d = datetime.date.today()
    return f"{d.year}. {d.month}. {d.day}."


def _정규화날짜(s):
    """YYYY-MM-DD / YYYY.MM.DD → YYYY. MM. DD. (server.py에서 사용)."""
    return O._정규화날짜(s) if hasattr(O, '_정규화날짜') else s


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
