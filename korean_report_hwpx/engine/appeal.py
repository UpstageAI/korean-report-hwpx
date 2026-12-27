"""법정 불복 서식. 행 높이·열 너비와 칸 속 글자의 좌표는 원본 PDF의 포인트 단위다."""

import json
import re
from copy import deepcopy
from datetime import date
from itertools import accumulate
from pathlib import Path

from ..document_dates import _normalize_official_dates
from ..markdown_lines import block_lines
from ..structure_limits import validate_structure
from . import appeal_evidence, appeal_reason, blank, fit, xml
from .compose import _rid
from .official import OfficialComposer
from .pages import count_body_pages


def load(key):
    path = Path(__file__).resolve().parents[1] / "rules_appeal" / f"{key}.json"
    return json.loads(path.read_text("utf-8"))


def _get(doc, path):
    group, dot, field = path.partition(".")
    return doc.get(group, {}).get(field) if dot else doc.get(group)


def _put(doc, path, value):
    group, dot, field = path.partition(".")
    if dot:
        doc.setdefault(group, {})[field] = value
    else:
        doc[group] = value


def schema(form, *, overview=False):
    result = {}
    for path, field in form["fields"].items():
        label = field["label"]
        if "choices" in field:
            label += " (" + " | ".join(field["choices"]) + ")"
        if field.get("type") == "checks":
            label += " (해당하는 항목 한 개 또는 문자열 배열)"
        if field.get("type") == "boolean":
            label += " (신청 true, 미신청 false, 미정이면 생략)"
        if field.get("type") == "quantity":
            label += " (문자열 또는 정수)"
        _put(result, path, label)
    if form.get("kind", "petition") == "petition":
        result["body"] = "[{type: l1|l2|l3|l4, text: str, body?: 블록 배열} | {type: table, rows: 문자열 행 배열}]"
        if not overview:
            result.update(deepcopy(appeal_reason.SCHEMA))
    if overview:
        result["evidence"] = "[str] 이유서에 붙일 증거 목록"
    else:
        result["evidence"] = ["증거 이름(문자열)", appeal_evidence.COLUMNS.copy()]
    if not overview and form.get("evidence_attachment"):
        result["evidence_header"] = {"case_number": "청구번호 또는 접수번호", "submitter": "청구인 | 처분청", "date": "제출일"}
    return result


_INVENTORY_GUIDE = (
    "국세기본법 시행규칙 제27조의2에 따라 조세심판의 심판청구서·답변서·항변서를 낼 때는 "
    "별지 제36호의2서식의 증거목록을 함께 냅니다. 심사청구·이의신청·지방세 불복에서는 이 서식을 참고용으로 쓸 수 있습니다."
)


def guidance(form, key, label):
    source = form["source"]
    lines = [f'{label} ({key}) · {source["law"]} {source["form"]} <{source.get("action", "개정")} {source["revision"]}>']
    kind = form.get("kind", "petition")
    local = source["law"] == "지방세기본법 시행규칙"
    local_path = "지방세기본법 제90조(이의신청)·제91조(심판청구)에서 해당 절차를 확인하세요."
    if form["recipients"]:
        lines.append(f'받는 곳은 {" / ".join(form["recipients"])} 귀하입니다.')
    elif "recipient" in form["fields"]:
        lines.append("귀하 앞의 빈칸에 받을 기관(recipient)을 적으세요.")
    lines.append("원고에서 확인한 값만 입력하고, 필수 빈칸부터 사용자에게 물어보세요. "
                 "날짜는 YYYY-MM-DD, YYYY. M. D., YYYY년 M월 D일, YYYYMMDD 중 하나로 적으세요.")
    if kind == "inventory":
        lines.extend([_INVENTORY_GUIDE,
                      "1) 청구인, 처분청, 제출자와 제출일을 적으세요. 청구번호 또는 접수번호는 부여받은 뒤 적으세요.",
                      "2) evidence에 증거별 명칭·작성일·작성자·입증취지를 적으세요. 번호를 생략하면 제출자에 따라 차례로 붙습니다. "
                      "추가 제출은 첫 행의 number에 이어 쓸 번호를 적으세요.",
                      "3) check_structure로 빈칸과 날짜를 확인한 뒤 build_document로 증거목록을 만드세요."])
    elif kind == "statement":
        lines.extend(["1) 사건번호와 의견을 진술할 사람, 받을 기관을 확인하세요. 접수번호·접수일은 접수기관이 씁니다."
                      + (" " + local_path if local else ""),
                      "2) statement에 진술할 내용과 그 내용을 뒷받침하는 사실을 적으세요. 증빙이 있으면 evidence에 적으세요.",
                      "3) check_structure로 필수 빈칸을 확인한 뒤 build_document로 신청서를 만드세요."])
    else:
        lines.extend(["1) 세법 MCP tax_appeal_path로 불복 경로·청구 기한·접수처를 확인하세요. "
                      + (local_path if local else "1.0.1 이상은 국세기본법 제62조·제69조 원문과 접수처를 함께 제공합니다."),
                      f"2) 세법 MCP에서 근거 조문과 사례({'·'.join(appeal_reason.PRECEDENT_TYPES)})를 찾고 verify_citations로 실제 인용을 확인하세요.",
                      "3) reason에는 청구 취지를 적으세요. 이유서는 기안문 본문 규칙을 따릅니다. 실무 관행 구조는 "
                      "1. 청구 취지(reason) → 2. 처분 개요(disposition) → 3. 쟁점(issues) → 4. 청구 이유"
                      "(가. 관련 법령 grounds, 나. 청구인 주장 arguments, 다. 관련 사례 precedents(선택), 라. 처분청 의견에 대한 반론 rebuttal(선택)) "
                      "→ 5. 결론(conclusion) 순입니다. 기존 body의 번호 문단·표도 사용할 수 있습니다.",
                      "4) 증빙은 evidence에 문자열 또는 증거 객체로 넣거나 evidence_list 서식을 쓰세요. "
                      + ("증거가 있으면 이유서 다음에 별지 제36호의2서식을 붙입니다. 제출일 등은 evidence_header에 적으세요. "
                         "예시의 금액·날짜·사건번호는 작성 방법을 설명하기 위한 가상 값입니다."
                         if form.get("evidence_attachment") else "증거의 명칭과 입증취지는 이유서 끝에 적습니다.")
                      + " " + _INVENTORY_GUIDE,
                      "5) check_structure로 점검한 뒤 build_document로 작성하세요. 접수기관 칸은 비워 두고 대리인이 있을 때만 agent를 입력하세요."])
    return "\n".join(lines)


_DATE_PATTERNS = (r"(\d{4})-(\d{2})-(\d{2})", r"(\d{4})\.[ \t]*(\d{1,2})\.[ \t]*(\d{1,2})\.",
                  r"(\d{4})년[ \t]*(\d{1,2})월[ \t]*(\d{1,2})일", r"(\d{4})(\d{2})(\d{2})")


def _calendar(value):
    for pattern in _DATE_PATTERNS:
        match = re.fullmatch(pattern, value.strip())
        if match:
            try:
                return date(*map(int, match.groups()))
            except ValueError:
                return None
    return None


def _normalized_date(value):
    day = _calendar(value)
    return f"{day.year:04d}. {day.month}. {day.day}." if day else value


def _written_date(value):
    day = _calendar(value)
    return f"{day.year:04d}년 {day.month}월 {day.day}일" if day else value


def _validate_blocks(blocks):
    if not isinstance(blocks, list):
        raise ValueError("body는 이유서의 번호 문단·표 블록 배열이어야 합니다.")
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("body의 각 블록에는 type과 text 또는 rows가 필요합니다.")
        if block.get("type") == "table":
            rows = block.get("rows")
            if (block.keys() - {"type", "rows"} or not isinstance(rows, list) or not rows
                    or not isinstance(rows[0], list) or not rows[0]
                    or not all(isinstance(row, list) and len(row) == len(rows[0])
                               and all(isinstance(value, str) for value in row) for row in rows)):
                raise ValueError("이유서 table.rows는 열 수가 같은 문자열 행 배열이어야 합니다.")
        elif (block.get("type") not in ("l1", "l2", "l3", "l4") or block.keys() - {"type", "text", "body"}
              or not isinstance(block.get("text"), str) or not block["text"].strip()):
            raise ValueError("이유서 번호 블록에는 type(l1~l4)과 text를 입력하세요.")
        if "body" in block:
            _validate_blocks(block["body"])


def normalize(structure, *, form):
    validate_structure(structure)
    fields = form["fields"]
    doc = {}
    for key, value in structure.items():
        if key in appeal_reason.SCHEMA and form.get("kind", "petition") == "petition":
            doc[key] = appeal_reason.normalize(key, value)
            continue
        if key == "evidence_header" and form.get("evidence_attachment"):
            if not isinstance(value, dict) or value.keys() - {"case_number", "submitter", "date"}:
                raise ValueError("evidence_header에 청구번호, 제출자, 제출일을 입력하세요.")
            doc[key] = normalize(value, form=load(form["evidence_attachment"]))
            continue
        if key == "body" and form.get("kind", "petition") == "petition":
            continue
        if key == "evidence":
            continue
        if any(p.startswith(key + ".") for p in fields):
            if value is None:
                continue
            if not isinstance(value, dict):
                raise ValueError(f"{key}는 입력 칸을 담은 객체여야 합니다.")
            paths = [(f"{key}.{name}", child) for name, child in value.items()]
        else:
            paths = [(key, value)]
        for path, raw in paths:
            if path not in fields:
                raise ValueError(f"{form['title']} 입력 칸을 확인하세요: {path}")
            rule = fields[path]
            if raw is None or raw == "":
                continue
            kind = rule.get("type")
            if kind == "boolean":
                if not isinstance(raw, bool):
                    raise ValueError(f"{path}는 true 또는 false로 입력하세요.")
                _put(doc, path, raw)
                continue
            if kind == "checks" and isinstance(raw, list):
                if any(not isinstance(item, str) or item.strip() not in rule["choices"] for item in raw):
                    raise ValueError(f"{path} 선택지: {', '.join(rule['choices'])}")
                if raw:
                    _put(doc, path, list(dict.fromkeys(item.strip() for item in raw)))
                continue
            if kind == "quantity" and type(raw) is int:
                raw = str(raw)
            if not isinstance(raw, str):
                raise ValueError(f"{path}는 문자열로 입력하세요.")
            text = raw.strip()
            if not text:
                continue
            if (path == "disposition.tax" and not text.endswith("세")
                    and re.fullmatch("[가-힣]+(?:[·ㆍ][가-힣]+)*", text)):
                text += "세"
            if kind in ("choice", "checks") and text not in rule["choices"]:
                raise ValueError(f"{path} 선택지: {', '.join(rule['choices'])}")
            _put(doc, path, _normalized_date(raw) if kind == "date" else text)
    if "body" in structure:
        _validate_blocks(structure["body"])
        doc["body"] = deepcopy(structure["body"])
        _normalize_official_dates(doc)
    if structure.get("evidence") is not None:
        doc["evidence"] = appeal_evidence.normalize(structure["evidence"])
    return doc


def _missing(doc, path):
    return not _get(doc, path) and not (path == "reason" and doc.get("body"))


def warnings(doc, *, form):
    labels = {"claimant.name": "청구인 성명", "authority": "처분청", "notice_date": "처분통지일",
              "disposition": "처분 내용", "disposition.amount": "처분 세액", "reason": "청구 이유", "evidence": "증거 명칭"}
    result = []
    for path in form["required"]:
        if _missing(doc, path):
            label = form["fields"].get(path, {}).get("label", labels.get(path, path))
            if "kind" not in form:
                label = labels.get(path, label)
            result.append(f"{label}({path}) 칸을 채워 주세요.")
    dates = [(path, rule["label"], _get(doc, path)) for path, rule in form["fields"].items() if rule.get("type") == "date"]
    dates.extend((f"evidence[{i}].date", "작성일", item.get("date")) for i, item in enumerate(doc.get("evidence", []))
                 if isinstance(item, dict))
    if "evidence_header" in doc:
        dates.append(("evidence_header.date", "제출일", doc["evidence_header"].get("date")))
    for i, item in enumerate(doc.get("precedents", [])):
        dates.append((f"precedents[{i}].date", "사례 날짜", item.get("date")))
        if not item.get("number", "").strip():
            result.append(f"사례 번호(precedents[{i}].number)를 입력한 뒤 verify_citations로 인용을 확인하세요.")
    for path, label, value in dates:
        if value and not _calendar(value):
            result.append(f"{label}({path})의 날짜를 확인하세요. 실제 날짜를 YYYY-MM-DD, YYYY. M. D., YYYY년 M월 D일 또는 YYYYMMDD로 입력하세요.")
    if bool(doc.get("objection_date")) != bool(doc.get("decision_date")):
        result.append("이의신청을 거쳤다면 이의신청을 한 날(objection_date)과 결정통지를 받은 날(decision_date)을 함께 확인하세요.")
    result.extend(appeal_reason.warnings(doc))
    return result


def _inventory_fields(doc, form):
    prefix = ""
    if doc.get("evidence") and form.get("evidence_attachment"):
        form = load(form["evidence_attachment"])
        prefix = "evidence_header."
    if "evidence_grid" not in form:
        return
    for field in ("case_number", "date"):
        path = prefix + field
        yield path, form["fields"][field]["label"], _get(doc, path)
    for i, row in enumerate(appeal_evidence.items(doc)):
        for field in ("date", "author"):
            yield f"evidence[{i}].{field}", appeal_evidence.COLUMNS[field], row.get(field, "").strip() or None


def blanks(doc, placeholders=(), *, form):
    required = form["required"]
    fields = {path: _get(doc, path) for path in form["fields"]}
    labels = {}
    for path, label, value in _inventory_fields(doc, form):
        fields[path] = value
        labels[path] = label
    result = [slot.copy() for slot in placeholders]
    for path, value in fields.items():
        if (path.startswith("agent.") and not doc.get("agent") or value is not None
                or path == "reason" and doc.get("body")):
            continue
        result.append({"위치": path, "자리표시": ""})
    # 처분 내용(disposition)이나 증거 목록처럼 개별 칸 밖의 필수 항목도 검사한다.
    for path in required:
        if path not in form["fields"] and _missing(doc, path):
            result.append({"위치": path, "자리표시": ""})
    for slot in result:
        path = slot["위치"]
        slot["필수"] = path in required
        if path in labels:
            slot["이름표"] = labels[path]
    return result


def _separate_reason(doc, form):
    if doc.get("body") or appeal_reason.structured(doc):
        return True
    if not doc.get("reason") or "reason_width" not in form:
        return False
    width = form["reason_width"] * xml.PT
    lines = sum(max(1, len(fit.wrap(line, 10, 0, width, width))) for line in doc.get("reason", "").splitlines())
    return lines > form["reason_lines"]


def _visible(run, doc):
    """원문의 글자에 입력을 결합한다. 미입력과 명시적인 미신청(false)을 구별한다."""
    text = run.get("symbol", run.get("text", ""))
    if "field" not in run:
        return text
    value = _get(doc, run["field"])
    if value is None:
        return text
    if run.get("blank_only"):
        return ""
    if "square" in run:
        selected = run["square"] in value if isinstance(value, list) else value == run["square"]
        return text.replace("□", "☑", 1) if selected else text
    if "check" in run:
        return re.sub(r"\[\s*\]", "[√]", text, count=1) if value == run["check"] else text
    mode = run.get("format")
    if mode == "details":
        details = [("부과연월", value.get("month")), ("세목", value.get("tax")),
                   ("세액", appeal_reason.with_unit(value.get("amount", ""), "원"))]
        labeled = ", ".join(f"{label}: {v}" for label, v in details if v)
        body = value.get("text") or ""
        return f"{body}({labeled})" if body and labeled else body or labeled
    if mode == "date_after":
        return f"{text} {_written_date(value)}"
    if mode in ("date_part", "written_date"):
        if mode == "date_part" and run["component"] != 0:
            return ""
        return _written_date(value)
    if mode == "postal":
        return f"(㉾ {value})"
    if mode == "after":
        return f"{text} {value}"
    if mode == "before_unit":
        suffix = text[len(run["unit"]):] if value.endswith(run["unit"]) else text
        return value + suffix
    return value


# 돋움체 입력값을 줄바꿈할 때 영숫자·괄호는 반각, 기타 기호는 전각까지 잡는다.
_VALUE_WIDTHS = {**fit.W, "upper": 0.5, "narrow": 0.5, "middot": 1, "punct": 1}


def _bounded_values(doc, page):
    """값을 둘째 줄에 쓰는 칸만 좌우 여백과 아래선 위 2pt를 제외하고 잰다."""
    for ri, row in enumerate(page["rows"]):
        for cell in row["cells"]:
            lines = cell.get("lines", [])
            if not lines or "value_pitch" not in lines[-1]:
                continue
            line = lines[-1]
            run = line["runs"][0]
            value = _visible(run, doc)
            col = cell["col"]
            width = sum(page["columns"][col:col + cell.get("colspan", 1)])
            inner = round((width - 2 * run["x"]) * xml.PT)
            wrapped = [part for paragraph in value.splitlines()
                       for part in (fit.wrap(paragraph, line["pt"], 0, inner, inner, w=_VALUE_WIDTHS) or [""])]
            occupied = round((line["y"] + len(wrapped) * line["value_pitch"] + 2) * xml.PT)
            height = sum(r["height"] for r in page["rows"][ri:ri + cell.get("rowspan", 1)])
            yield run, value, "\n".join(wrapped), occupied > round(height * xml.PT)


def _single_line_overflows(doc, form):
    """라벨·서명과 같은 줄을 쓰는 새 서식 입력값에 허용된 가로 폭을 잰다."""
    for page in form["pages"]:
        for row in page["rows"]:
            for cell in row["cells"]:
                col = cell["col"]
                width = sum(page["columns"][col:col + cell.get("colspan", 1)])
                for line in cell.get("lines", []):
                    if "value_pitch" in line:
                        continue
                    runs = line["runs"]
                    for i, run in enumerate(runs):
                        field = run.get("field")
                        if not field or run.get("format") not in (None, "after") or (
                            "square" in run or "check" in run or run.get("blank_only")
                        ):
                            continue
                        value = _get(doc, field)
                        if not value:
                            continue
                        right = runs[i + 1]["x"] if i + 1 < len(runs) else width
                        available = (right - run["x"]) * xml.PT - 45
                        visible = _visible(run, doc)
                        if "\n" in value or fit.width(visible, run.get("pt", line["pt"]), 0, ratio=78) > available:
                            yield field


def _front_and_blocks(doc, form):
    front = deepcopy(doc)
    blocks = []
    structured = appeal_reason.structured(doc)
    if form.get("kind"):
        for field in dict.fromkeys(_single_line_overflows(doc, form)):
            blocks.append({"type": "h", "text": form["fields"][field]["label"]})
            blocks.extend({"type": "p", "text": line} for line in _get(doc, field).splitlines())
            _put(front, field, "별지와 같음")
    separate_reason = None
    for run, value, wrapped, overflow in _bounded_values(doc, form["pages"][0]):
        field = run["field"]
        details = run.get("format") == "details"
        if field == "reason":
            separate_reason = overflow or bool(doc.get("body")) or structured
        elif overflow:
            label = form["fields"][field + ".text" if details else field]["label"]
            blocks.append({"type": "h", "text": label})
            blocks.extend({"type": "p", "text": part} for part in value.splitlines())
        if value:
            shown = "별지와 같음" if overflow else wrapped
            front[field] = {"text": shown} if details else shown
    if separate_reason is None:
        separate_reason = _separate_reason(doc, form)
    if separate_reason or (doc.get("reason") and form.get("evidence_attachment") and doc.get("evidence")):
        front["reason"] = "별지와 같음"
        if blocks:
            blocks.append({"type": "h", "text": form["fields"]["reason"]["label"]})
        if structured:
            blocks.extend(appeal_reason.blocks(doc, form["fields"], _normalized_date))
        else:
            blocks.extend({"type": "p", "text": line} for line in doc.get("reason", "").splitlines())
            blocks.extend(doc.get("body", []))
    if doc.get("evidence") and not form.get("evidence_attachment") and "evidence_grid" not in form:
        blocks.append({"type": "h", "text": "증거 목록"})
        for i, item in enumerate(doc["evidence"], 1):
            name = item
            if isinstance(item, dict):
                name = item["name"]
                if structured and item.get("date", "").strip():
                    name += f'({_normalized_date(item["date"])})'
                name = " — ".join(filter(None, (name, item.get("purpose"))))
            blocks.append({"type": "p", "text": f"{i}. {name}"})
    return front, blocks


def _line_text(line, doc):
    parts = []
    for run in line["runs"]:
        text = _visible(run, doc)
        if text:
            parts.append((run.get("join", " ") if parts else "") + text)
    return "".join(parts)


def _measure_run(run, text, pt, available):
    """원문 폭이 있는 문구는 실측 폭에, 입력값은 칸의 남은 폭에 맞춘다."""
    if "width" in run and (text == run.get("text") or "square" in run):
        # 전각 한글·반각 영숫자에서 원문 잉크 폭에 해당하는 장평을 구한다.
        measured = pt * xml.PT * sum(0.5 if c.isascii() else 1 for c in text)
        return text, measured, round(100 * run["width"] * xml.PT / measured)
    measured = max(1, fit.width(text, pt, 0))
    ratio = max(78, min(100, int(100 * max(1, available - 45) / measured)))
    return text, measured, ratio


def _document_parts(doc, form):
    """HWPX와 마크다운이 원문 쪽, 이유서, 증거목록을 같은 순서로 사용한다."""
    front, blocks = _front_and_blocks(doc, form)
    pages = appeal_evidence.pages(doc, form, _written_date) if "evidence_grid" in form else form["pages"]
    for page in pages:
        yield "page", page, front
    if blocks:
        yield "body", blocks, form["reason_title"]
    if doc.get("evidence") and form.get("evidence_attachment"):
        header = {k: doc[k] for k in ("claimant", "authority", "evidence") if k in doc}
        header.update(doc.get("evidence_header", {}))
        yield from _document_parts(header, load(form["evidence_attachment"]))


def markdown(doc, spec, title, *, form):
    # GFM에 없는 행·열 병합은 HTML 표로 보존한다.
    result = [f'# {form["title"]}', ""]
    for kind, part, values in _document_parts(doc, form):
        if kind == "body":
            from ..markdown_export import _number_official_body_for_md
            numbered = _number_official_body_for_md({"body": part}, omit_single_top=True)
            result.extend([f"## {values}", "", *block_lines(numbered["body"], spec), ""])
            continue
        result.append("<table>")
        for row in part["rows"]:
            result.append("<tr>")
            for cell in row["cells"]:
                spans = "".join(f' {attr}="{cell[attr]}"' for attr in ("rowspan", "colspan") if attr in cell)
                lines = [_line_text(line, values) for line in cell.get("lines", [])]
                content = "<br>".join(xml.escape(line).replace("\n", "<br>") for line in lines if line)
                result.append(f"<td{spans}>{content}</td>")
            result.append("</tr>")
        result.extend(["</table>", ""])
    return result


class AppealComposer(OfficialComposer):
    """앞·뒤는 실측한 병합 표, 이유서만 기안문 번호 문단과 표로 조립한다."""

    def _edges(self, cell):
        edges = cell.get("edges", {})
        fill = cell.get("fill")
        key = ("form_edges", tuple(edges.items()), fill)
        if key not in self.cache:
            sides = []
            for side in xml.SIDES:
                weight = edges.get(side, 0)
                style = "DOT" if weight < 0 else ("SOLID" if weight else "NONE")
                # HWPX에서 지원하는 선 굵기 중 원본 포인트값에 가장 가까운 것을 쓴다.
                mm = min((0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7),
                         key=lambda n: abs(n - abs(weight) * 25.4 / 72))
                sides.append((style, f"{mm} mm", "#666666" if abs(weight) < 1.1 else "#333333"))
            self.cache[key] = self._add("borderFills", "borderFill", xml.border_xml(sides, fill))
        return self.cache[key]

    def _underline(self, cp):
        key = ("form_underline", cp)
        if key not in self.cache:
            char = re.search(rf'<hh:charPr id="{cp}".*?</hh:charPr>', self.header, re.S).group()
            char = char.replace('underline type="NONE"', 'underline type="BOTTOM"', 1)
            self.cache[key] = self._add("charProperties", "charPr", char)
        return self.cache[key]

    def _checkbox(self, run, text, pt, gap):
        # 두 반각 괄호와 전각 한 칸(√ 또는 공백 둘)을 두고, 남은 폭은 양옆에 나눈다.
        cp = self.char("돋움체", pt)
        padding = round(run["width"] - 2 * pt, 2)
        space = ""
        if padding > 0:
            size = min(padding, pt)
            sp = self.char("돋움체", size, ratio=round(100 * padding / size))
            space = xml.run_xml(sp, "<hp:t><hp:nbSpace/></hp:t>")
        mark = "√" if "√" in text else "  "
        return (xml.run_xml(cp, f"<hp:t>{gap}[</hp:t>")
                + space + xml.run_xml(cp, f"<hp:t>{mark}</hp:t>") + space + xml.run_xml(cp, "<hp:t>]</hp:t>"))

    def _line(self, line, doc, width, before):
        if "flow" in line:
            flow = line["flow"]
            left = line["runs"][0]["x"]
            pp = self.para_pr("JUSTIFY", round(100 * flow["pitch"] / line["pt"]),
                              left=round(left * xml.PT), indent=round((left - flow["next_x"]) * xml.PT),
                              prev=before)
            cp = self.char(line.get("font", "돋움"), line["pt"], ratio=flow["ratio"])
            return self.p(pp, [(cp, _line_text(line, doc))])

        if "value_pitch" in line:
            run = line["runs"][0]
            value = _visible(run, doc)
            if not value:
                return ""
            left = round(run["x"] * xml.PT)
            pp = self.para_pr("LEFT", round(100 * line["value_pitch"] / line["pt"]),
                              left=left, right=left, prev=before)
            content = "<hp:lineBreak/>".join(xml.escape(part) for part in value.split("\n"))
            return xml.para_xml(pp, xml.run_xml(self.char("돋움체", line["pt"]), f"<hp:t>{content}</hp:t>"))

        visible = [(round(run["x"] * xml.PT), _visible(run, doc), run) for run in line["runs"]]
        visible = [(x, text, run) for x, text, run in visible if text]
        if not visible:
            return ""
        segments = []
        tabs = []
        cursor = 0
        first = 0
        # 체크 줄은 첫 글자도 칸 왼쪽 기준 탭으로 놓아 모든 선택지가 같은 원점을 쓴다.
        check_line = any("check" in run for _, _, run in visible)
        for i, (x, text, run) in enumerate(visible):
            pt = run.get("pt", line["pt"])
            underlined = ""
            end = visible[i + 1][0] if i + 1 < len(visible) else width
            # 날짜와 금액은 빈칸 뒤에 인쇄된 '년', '원' 앞의 공간부터 채운다.
            if "underline_pt" in run:
                length = round(run["underline_pt"] * xml.PT)
                prefix = text.removesuffix(run["text"])
                spaces = max(0, round((length - fit.width(prefix, pt, 0)) / fit.width(" ", pt, 0)))
                underlined = " " * spaces + prefix
                text = underlined + run["text"]
                x -= length
            elif run.get("format") == "date_part" and _get(doc, run["field"]):
                # 첫 번째 날짜 칸에 세 부분을 한 run으로 놓는다.
                x = max(cursor, x - round(fit.width("0000", pt, 0)))
            if "end_x" in run:
                x = round(run["end_x"] * xml.PT - fit.width(text, pt, 0))
            x = cursor if i and run.get("join") == "" else max(cursor, x)
            gap = ""
            if i == 0 and not check_line:
                first = x
            elif x > cursor:
                tabs.append(x - first)
                gap = f'<hp:tab width="{x - cursor}" leader="0" type="1"/>'
            else:
                gap = run.get("join", " ")
            if "check" in run:
                segments.append(self._checkbox(run, text, pt, gap))
                cursor = x + round(run["width"] * xml.PT)
                continue
            available = width if line.get("align") == "RIGHT" else end - x
            text, measured, ratio = _measure_run(run, text, pt, available)
            cp = self.char(run.get("font", line.get("font", "돋움")), pt, ratio=ratio, bold=run.get("bold", pt >= 13),
                           color=run.get("color", "#000000"))
            if run.get("underline"):
                cp = self._underline(cp)
            if underlined:
                segments.append(xml.run_xml(self._underline(cp), f"<hp:t>{gap}{xml.escape(underlined)}</hp:t>"))
                text = run["text"]
                gap = ""
            content = "<hp:lineBreak/>".join(xml.escape(s) for s in text.split("\n"))
            segments.append(xml.run_xml(cp, f"<hp:t>{gap}{content}</hp:t>"))
            cursor = x + round(measured * ratio / 100)
        stop = self._tabs_pr(tabs) if tabs else None
        align = line.get("align", "LEFT")
        right = 0
        if align == "RIGHT":
            # 오른쪽 끝을 원문과 맞추고, 긴 작성일과 서명란은 왼쪽의 빈 공간을 쓸 수 있게 한다.
            anchor = line["runs"][-1]
            right = max(0, width - round((anchor["x"] + anchor["width"]) * xml.PT))
        pp = self.para_pr(align, 100, left=first if align == "LEFT" else 0, right=right,
                          prev=before, tab_ids=[stop] if stop else None)
        return xml.para_xml(pp, "".join(segments))

    def _page_table(self, page, doc):
        widths = [round(w * xml.PT) for w in page["columns"]]
        heights = [round(row["height"] * xml.PT) for row in page["rows"]]
        ys = [0, *accumulate(heights)]
        rows = []
        for ri, row in enumerate(page["rows"]):
            cells = []
            for cell in row["cells"]:
                col, cs, rs = cell["col"], cell.get("colspan", 1), cell.get("rowspan", 1)
                width = sum(widths[col:col + cs])
                height = ys[ri + rs] - ys[ri]
                paras = []
                bottom = 0
                for line in cell.get("lines", []):
                    y = round(line["y"] * xml.PT)
                    para = self._line(line, doc, width, max(0, y - bottom))
                    if para:
                        paras.append(para)
                        flow = line.get("flow", {})
                        if cell.get("source_spacing"):
                            # 마지막 줄도 한 줄 간격을 차지하므로 다음 문단 앞 여백에서 뺀다.
                            last = flow.get("pitch", line["pt"])
                        elif "value_pitch" in cell["lines"][-1]:
                            last = line["pt"]
                        else:
                            last = line["pt"] * 1.12
                        extent = last + (len(line["runs"]) - 1) * flow.get("pitch", 0)
                        bottom = y + round(extent * xml.PT)
                if not paras:
                    paras.append(self.p(self.para_pr("LEFT", 100), [(self.char("돋움", 1), "")]))
                tc = self.cell(col, ri, width, height, "".join(paras), self._edges(cell), cs, rs, xml.NO_MARGIN)
                cells.append(tc.replace('vertAlign="CENTER"', 'vertAlign="TOP"', 1))
            rows.append("<hp:tr>" + "".join(cells) + "</hp:tr>")
        return xml.tbl_xml(_rid(), self.border_sides(()), len(rows), len(widths), sum(widths), sum(heights),
                           "".join(rows), align="LEFT", in_margin=xml.NO_MARGIN)

    def build_form(self, doc, form, dst, *, count_only=False):
        pages = form["pages"]
        if doc.get("evidence") and form.get("evidence_attachment"):
            pages = [*pages, *load(form["evidence_attachment"])["pages"]]
        left = round(min(page["left"] for page in pages) * xml.PT)
        right_edge = max(page["left"] + sum(page["columns"]) for page in pages)
        settings = dict(width=59528, height=84189, top=round(pages[0]["top"] * xml.PT), bottom=2000,
                        left=left, right=59528 - round(right_edge * xml.PT), header=0, footer=0, gutter=0)
        self.text_w = settings["width"] - settings["left"] - settings["right"]
        controls = blank.sec_pr(settings)
        out = []
        self.page_count = 0
        for i, (kind, part, values) in enumerate(_document_parts(doc, form)):
            if kind == "body":
                cp = self.char("돋움", 16, bold=True)
                title = self.p_raw(self.para_pr("CENTER", 140, nxt=700), cp,
                                   f"<hp:t>{xml.escape(values)}</hp:t>", page_break=True)
                self.doc = {"body": part}
                paragraphs = [title, *self._본문()]
                self.page_count += count_body_pages(self.header, paragraphs, settings)
                out.extend(paragraphs)
            else:
                self.page_count += 1
                if count_only:
                    continue
                table = self._page_table(part, values)
                pp = self.para_pr("LEFT", 100, left=round(part["left"] * xml.PT) - left)
                out.append(self.p_raw(pp, self.char("돋움", 1), controls + table, page_break=i > 0))
                controls = ""
        if not count_only:
            self.section = blank.section_xml(out)
            self.title = form["title"]
            if dst is not None:
                self.save(dst)

    def save(self, dst):
        blank.save(dst, self.header, self.section, title=self.title, preview=self.title)


def compose(ministry, doc, dst, *, form):
    # 기안문 결문의 “이하 빈칸”을 이유서 표의 원고에 덧붙이지 않는다.
    composer = AppealComposer(ministry, {})
    composer.build_form(doc, form, dst)
    return composer


def estimate(doc, *, form, ministry="", composed=None, **options):
    if composed is None:
        composed = AppealComposer(ministry, {})
        composed.build_form(doc, form, None, count_only=True)
    return {"전체_쪽수": composed.page_count}
