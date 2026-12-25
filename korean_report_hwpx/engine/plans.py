"""계획서·결과보고 구성: 일정표·예산표·정산표 블록을 표로 펼치고 합계를 셈하고, 빠진 칸을 알린다."""

import re
from decimal import Decimal, InvalidOperation

LABELS = {"plan": "계획서", "result": "결과보고서"}
ALIASES = {"plan": "plan", "계획서": "plan", "추진계획": "plan", "추진계획서": "plan", "실시계획": "plan",
           "result": "result", "결과보고": "result", "결과보고서": "result"}
BLOCKS = ("schedule", "budget", "settlement", "photos")
UNITS = {"원": 1, "천원": 1_000, "만원": 10_000, "백만원": 1_000_000, "억원": 100_000_000}
MARK = "■"
MAX_PHOTOS = 20

# 구성 항목 → 있으면 그 항목을 쓴 것으로 보는 말(소제목과 □ 항목에서 찾는다)
SECTIONS = {
    "plan": [("추진 배경·목적", ("배경", "목적", "근거", "필요")), ("추진 내용(일시·장소·대상·방법)", ("개요", "내용", "추진 계획", "추진계획", "추진 방안", "추진방안", "세부")),
             ("추진 일정", ("일정",)), ("소요 예산", ("예산", "비예산"))],
    "result": [("개요(일시·장소·참석)", ("개요",)), ("추진 결과", ("결과", "실적", "성과")),
               ("예산 집행", ("예산", "집행", "정산", "비예산")), ("평가·개선 사항 또는 향후 계획", ("평가", "개선", "향후", "행정사항", "조치", "시사점"))],
}
# 이 블록이 있으면 해당 구성 항목이 있는 것으로 본다
BLOCK_SECTION = {"schedule": "추진 일정", "budget": "소요 예산", "settlement": "예산 집행"}


def variant(doc_type):
    return ALIASES.get(str(doc_type or "").strip())


def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{where}: 금액은 숫자여야 함")
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError(f"{where}: 금액은 숫자여야 함(받은 값: {str(value)[:20]})") from None
    if not number.is_finite() or abs(number) >= Decimal(10) ** 15 or number != round(number, 4):
        raise ValueError(f"{where}: 금액이 너무 크거나 소수 자릿수가 너무 많음")
    return number


def _money(number):
    text = f"{number:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _unit(block, where):
    unit = re.sub(r"\s", "", str(block.get("unit") or "원"))
    if unit not in UNITS:
        raise ValueError(f"{where}.unit은 {'·'.join(UNITS)} 중 하나")
    return unit


def _items(block, where, key="items"):
    items = block.get(key)
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"{where}.{key}는 객체 배열이어야 함")
    return items


def _basis_won(basis):
    """산출 근거가 "150,000원×15명×2회"처럼 곱셈 하나로만 적혀 있으면 원 단위 값, 아니면 None."""
    parts = re.split(r"\s*[×xX*]\s*", basis.strip())
    if len(parts) < 2:
        return None
    total = Decimal(1)
    priced = 0
    for part in parts:
        found = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)\s*(백만\s?원|천\s?원|만\s?원|억\s?원|원|[가-힣a-zA-Z%㎡]{0,6})", part)
        unit = re.sub(r"\s", "", found[2]) if found else "%"
        # "2만명"·"3천부"처럼 수 단위가 붙은 수량이나 비율은 뜻을 넘겨짚지 않고 검산에서 뺀다.
        if "%" in unit or (unit not in UNITS and unit[:1] in tuple("십백천만억조")):
            return None
        priced += unit in UNITS
        total *= Decimal(found[1].replace(",", "")) * UNITS.get(unit, 1)
    return total if priced == 1 else None


def _caption(block, default, unit=""):
    title = str(block.get("title") or block.get("caption") or default).strip()
    return {"type": "caption", "text": f"{title}(단위: {unit})" if unit else title}


def _periods(value, periods, where):
    out = set()
    for item in value if isinstance(value, list) else [value]:
        ends = [part.strip() for part in re.split(r"\s*[~∼]\s*", str(item).strip())] if str(item).strip() not in periods else [str(item).strip()]
        if len(ends) > 2 or any(end not in periods for end in ends):
            raise ValueError(f"{where}.when은 periods에 적은 이름이나 '시작~끝'이어야 함(받은 값: {str(item)[:20]})")
        first, last = periods.index(ends[0]), periods.index(ends[-1])
        if first > last:
            raise ValueError(f"{where}.when의 시작이 끝보다 늦음: {item}")
        out.update(range(first, last + 1))
    return out


def _schedule(block, where, warnings):
    if not isinstance(block.get("periods"), list):
        raise ValueError(f"{where}.periods는 기간 이름의 배열이어야 함(예: ['1월', '2월'])")
    periods = [str(period).strip() for period in block["periods"]]
    if not 1 <= len(periods) <= 17 or not all(periods) or len(set(periods)) != len(periods):
        raise ValueError(f"{where}.periods는 서로 다른 기간 이름 1~17개여야 함(예: ['1월', '2월'])")
    items = _items(block, where)
    owners = any(str(item.get("owner") or "").strip() for item in items)
    rows = [["추진 내용", *(["담당"] if owners else []), *periods]]
    for index, item in enumerate(items):
        spot = f"{where}.items[{index}]"
        if not item.get("when"):
            warnings.append(f"{spot}: when(시기)이 비어 있음")
        marked = _periods(item["when"], periods, spot) if item.get("when") else set()
        rows.append([str(item.get("task") or ""), *([str(item.get("owner") or "")] if owners else []),
                     *(MARK if i in marked else "" for i in range(len(periods)))])
    return [_caption(block, "추진 일정"), {"type": "table", "rows": rows}]


def _budget(block, where, warnings):
    unit = _unit(block, where)
    rows, total = [["항목", "산출 근거", "금액"]], Decimal(0)
    for index, item in enumerate(_items(block, where)):
        spot = f"{where}.items[{index}]"
        amount = _number(item.get("amount"), spot)
        basis = str(item.get("basis") or "").strip()
        expected = _basis_won(basis) if basis else None
        if not basis:
            warnings.append(f"{spot}: 산출 근거(basis)가 비어 있음 — 단가×수량을 적을 것")
        elif expected is not None and abs(expected - amount * UNITS[unit]) >= UNITS[unit]:
            warnings.append(f"{spot}: 산출 근거를 계산하면 {_money(expected / UNITS[unit])}{unit}인데 금액은 {_money(amount)}{unit} — 둘 중 하나를 고칠 것")
        total += amount
        rows.append([str(item.get("item") or ""), basis, _money(amount)])
    if block.get("total") not in (None, "") and _number(block["total"], where) != total:
        warnings.append(f"{where}: 항목 합계는 {_money(total)}{unit}인데 total은 {_money(_number(block['total'], where))}{unit} — 표에는 항목 합계를 적음")
    rows.append(["계", "", _money(total)])
    return [_caption(block, "소요 예산", unit), {"type": "table", "rows": rows}]


def _rate(spent, budget):
    return f"{(spent / budget * 100).quantize(Decimal('0.1'))}%" if budget else "-"


def _settlement(block, where, warnings):
    unit = _unit(block, where)
    rows, budgets, spents = [["항목", "예산액", "집행액", "집행률", "잔액"]], Decimal(0), Decimal(0)
    for index, item in enumerate(_items(block, where)):
        spot = f"{where}.items[{index}]"
        budget, spent = _number(item.get("budget"), f"{spot}.budget"), _number(item.get("spent"), f"{spot}.spent")
        if budget < 0 or spent < 0:
            raise ValueError(f"{spot}: 예산액과 집행액 금액은 0 이상이어야 함")
        if spent > budget:
            warnings.append(f"{spot}: 집행액이 예산액보다 많음 — 전용·변경 내용을 본문에 적을 것")
        budgets += budget
        spents += spent
        rows.append([str(item.get("item") or ""), _money(budget), _money(spent), _rate(spent, budget), _money(budget - spent)])
    rows.append(["계", _money(budgets), _money(spents), _rate(spents, budgets), _money(budgets - spents)])
    return [_caption(block, "예산 집행 내역", unit), {"type": "table", "rows": rows}]


def _photos(block, where, warnings):
    items = _items(block, where)
    if len(items) > MAX_PHOTOS:
        raise ValueError(f"{where}: 사진은 {MAX_PHOTOS}장까지")
    photos = []
    for index, item in enumerate(items):
        caption = str(item.get("caption") or "").strip()
        if not caption:
            warnings.append(f"{where}.items[{index}]: 사진 설명(caption)이 비어 있음")
        path = item.get("path")
        # 그림 경로 검사(structure_limits)가 보는 모양으로 바꾼다. 경로가 없으면 붙일 자리만 둔다.
        photos.append({"type": "image", "path": path, "caption": caption} if path else {"caption": caption})
    title = str(block.get("title") or "").strip()
    return ([{"type": "caption", "text": title}] if title else []) + [{"type": "photos", "items": photos}]


_EXPAND = {"schedule": _schedule, "budget": _budget, "settlement": _settlement, "photos": _photos}


def expand(structure):
    """schedule·budget·settlement 블록을 표 제목과 표로, photos 블록을 정리된 사진 칸으로 바꾼다.
    (바꾼 구조, 고칠 점, 쓴 블록 종류). 해당 블록이 없으면 받은 구조를 그대로 돌려준다."""
    used, warnings = set(), []

    def walk(blocks, where):
        if not isinstance(blocks, list):
            return blocks
        out = []
        for index, block in enumerate(blocks):
            kind = block.get("type") if isinstance(block, dict) else None
            if isinstance(kind, str) and kind in _EXPAND:
                used.add(kind)
                out.extend(_EXPAND[kind](block, f"{where}[{index}]", warnings))
            elif isinstance(block, dict) and isinstance(block.get("body"), list):
                out.append({**block, "body": walk(block["body"], f"{where}[{index}].body")})
            else:
                out.append(block)
        return out

    if not isinstance(structure, dict):
        return structure, warnings, used
    out = {**structure}
    if "body" in structure:
        out["body"] = walk(structure["body"], "body")
    if isinstance(structure.get("appendix"), list):
        out["appendix"] = [{**ap, "body": walk(ap["body"], f"appendix[{i}].body")} if isinstance(ap, dict) and "body" in ap else ap
                           for i, ap in enumerate(structure["appendix"])]
    return (out, warnings, used) if used else (structure, warnings, used)


def missing_sections(structure, kind, used):
    """그 문서 종류가 보통 갖추는 항목 가운데 소제목·□ 항목·전용 블록 어디에도 없는 것."""
    texts = [str(block.get("text") or "") for block in structure.get("body") or []
             if isinstance(block, dict) and block.get("type") in ("h", "l1", "caption")]
    texts += [str(ap.get("heading") or "") for ap in structure.get("appendix") or [] if isinstance(ap, dict)]
    have = {BLOCK_SECTION[block] for block in used if block in BLOCK_SECTION}
    joined = "\n".join(texts)
    return [f"{LABELS[kind]}에 '{name}' 항목이 보이지 않음 — 원고에 없으면 사용자에게 확인하고 지어내지 말 것"
            for name, words in SECTIONS[kind] if name not in have and not any(word in joined for word in words)]


BLOCK_GUIDE = """[계획서·결과보고 전용 블록] 표를 직접 만들지 말고 이 블록을 쓰면 서버가 합계·집행률·잔액을 셈하고 표로 그린다. body와 appendix 어디에나 쓸 수 있다.
- 일정표: {"type": "schedule", "periods": ["1월", "2월", "3월"], "items": [{"task": "교육 대상 확정", "owner": "담당 부서", "when": "1월~2월"}]}
  when은 periods의 이름 하나, "시작~끝", 또는 이름의 배열. owner는 생략할 수 있다.
- 예산표: {"type": "budget", "unit": "천원", "items": [{"item": "강사료", "basis": "300,000원×2명×3회", "amount": 1800}]}
  amount는 unit 기준 숫자. 합계는 적지 않는다. basis가 곱셈이면 금액과 맞는지 검산한다.
- 정산표: {"type": "settlement", "unit": "천원", "items": [{"item": "강사료", "budget": 1800, "spent": 1500}]}
- 사진: {"type": "photos", "title": "현장 사진", "items": [{"path": "사진 파일 경로", "caption": "개회식"}]}
  두 장씩 한 줄. path가 없으면 사진을 붙일 빈칸과 설명을 둔다."""

RULES = {
    "plan": """[계획서 — doc_type="plan"] 보고서 규칙을 그대로 따르고, 아래 순서로 쓴다(원고에 없는 항목은 빼고 사용자에게 확인).
- 첫 □에 무엇을·왜·언제·얼마로 하는지 한 문장으로 적는다(결재자가 이 문장만 읽고 정할 수 있게).
- Ⅰ. 추진 배경(근거 법령·상위 계획·지금 문제의 숫자) → Ⅱ. 추진 개요(일시·장소·대상·방법은 구분|내용 2열 표) → Ⅲ. 세부 추진 계획(과제마다 무엇·누가·언제) → Ⅳ. 추진 일정(schedule) → Ⅴ. 소요 예산(budget, 예산 과목) → Ⅵ. 행정 사항(부서별 할 일과 기한) 또는 기대 효과.
- 예산이 들지 않으면 '비예산'이라고 적는다. 기대 효과는 원고에 있는 숫자만 쓴다.
- 결재받을 계획이면 제목 끝에 '(안)'을 붙인다. 쪽 번호는 서버가 찍는다(빼려면 page_number: false).""",
    "result": """[결과보고 — doc_type="result"] 보고서 규칙을 그대로 따르고, 아래 순서로 쓴다(원고에 없는 항목은 빼고 사용자에게 확인).
- 첫 □에 언제·무엇을 해서 어떤 결과가 나왔는지 숫자와 함께 한 문장으로 적는다.
- Ⅰ. 개요(근거가 된 계획의 문서번호·날짜, 일시·장소·참석은 구분|내용 2열 표) → Ⅱ. 추진 결과(계획 대비 실적은 구분|계획|실적 표, 주요 의견은 ㅇ으로) → Ⅲ. 예산 집행(settlement) → Ⅳ. 평가와 개선 사항(잘된 점보다 다음에 고칠 점을 구체로) → Ⅴ. 향후 계획(할 일·담당·기한).
- 계획과 달라진 점은 까닭과 함께 적는다. 참석자 명단·설문 결과·사진(photos)은 붙임으로 뺀다.
- 만족도 같은 비율에는 응답 수를 함께 적는다(예: 응답 42명 중 38명).""",
}

EXAMPLES = {
    "plan": {
        "title": "민원 담당자 인공지능 활용 교육 실시계획(안)", "date": "", "dept": "○○과",
        "body": [
            {"type": "l1", "text": "민원 담당자 60명에게 **2027년 1~2월 3회** 인공지능 활용 교육을 실시하여 회신문 작성 시간을 줄이고자 함"},
            {"type": "h", "text": "Ⅰ. 추진 배경"},
            {"type": "l1", "text": "회신문 1건 작성에 **평균 95분**이 걸려 처리 지연의 주된 원인임"},
            {"type": "h", "text": "Ⅱ. 추진 개요"},
            {"type": "caption", "text": "교육 개요"},
            {"type": "table", "rows": [["구분", "내용"], ["대상", "민원 담당자 60명(회당 20명)"], ["장소", "본관 3층 대회의실"]]},
            {"type": "h", "text": "Ⅲ. 추진 일정"},
            {"type": "schedule", "title": "추진 일정", "periods": ["12월", "1월", "2월"],
             "items": [{"task": "대상자 확정·교재 준비", "owner": "○○과", "when": "12월"}, {"task": "교육 실시(3회)", "owner": "○○과", "when": "1월~2월"}]},
            {"type": "h", "text": "Ⅳ. 소요 예산"},
            {"type": "budget", "title": "소요 예산", "unit": "천원",
             "items": [{"item": "강사료", "basis": "300,000원×2명×3회", "amount": 1800}, {"item": "교재비", "basis": "10,000원×60명", "amount": 600}]},
            {"type": "ref", "text": "예산 과목: ○○○"}],
        "appendix": []},
    "result": {
        "title": "민원 담당자 인공지능 활용 교육 결과보고", "date": "", "dept": "○○과",
        "body": [
            {"type": "l1", "text": "민원 담당자 **58명이 3회 교육을 마쳤고**, 응답자 52명 중 47명이 업무에 도움이 된다고 답함"},
            {"type": "h", "text": "Ⅰ. 개요"},
            {"type": "caption", "text": "교육 개요"},
            {"type": "table", "rows": [["구분", "내용"], ["근거", "교육 실시계획(○○과-0000, 2026. 12. 1.)"], ["기간", "2027. 1. 20.~2. 17."]]},
            {"type": "h", "text": "Ⅱ. 추진 결과"},
            {"type": "caption", "text": "계획 대비 실적"},
            {"type": "table", "rows": [["구분", "계획", "실적"], ["교육 횟수", "3회", "3회"], ["수료 인원", "60명", "58명"]]},
            {"type": "h", "text": "Ⅲ. 예산 집행"},
            {"type": "settlement", "title": "예산 집행 내역", "unit": "천원",
             "items": [{"item": "강사료", "budget": 1800, "spent": 1800}, {"item": "교재비", "budget": 600, "spent": 580}]},
            {"type": "h", "text": "Ⅳ. 개선 사항과 향후 계획"},
            {"type": "l1", "text": "실습 시간이 짧다는 의견이 많아 다음 교육은 실습을 1시간에서 2시간으로 늘릴 예정임"}],
        "appendix": [{"title": "붙임 1", "heading": "현장 사진", "body": [
            {"type": "photos", "items": [{"caption": "1회차 교육"}, {"caption": "2회차 실습"}]}]}]},
}

SCHEMA = {
    "schedule": {"type": "schedule", "title": "str(선택)", "periods": "[str]", "items": "[{task, owner?, when: str|[str]}]"},
    "budget": {"type": "budget", "title": "str(선택)", "unit": "|".join(UNITS), "items": "[{item, basis, amount: 숫자}]"},
    "settlement": {"type": "settlement", "title": "str(선택)", "unit": "|".join(UNITS), "items": "[{item, budget: 숫자, spent: 숫자}]"},
    "photos": {"type": "photos", "title": "str(선택)", "items": "[{path?, caption}]"},
}
