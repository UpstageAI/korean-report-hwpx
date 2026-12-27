"""법정 불복 서식. 행 높이·열 너비와 칸 속 글자의 좌표는 원본 PDF의 포인트 단위다."""

import json
import re
from copy import deepcopy
from itertools import accumulate
from pathlib import Path

from ..document_dates import _normalize_official_dates, _정규화날짜
from ..markdown_lines import block_lines
from ..structure_limits import validate_structure
from . import blank, fit, xml
from .compose import _rid
from .official import OfficialComposer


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


def schema(form):
    result = {}
    for path, field in form["fields"].items():
        label = field["label"]
        if "choices" in field:
            label += " (" + " | ".join(field["choices"]) + ")"
        if field.get("type") == "boolean":
            label += " (신청 true, 미신청 false, 미정이면 생략)"
        if field.get("type") == "quantity":
            label += " (문자열 또는 정수)"
        _put(result, path, label)
    result["body"] = "[{type: l1|l2|l3|l4, text: str, body?: 블록 배열} | {type: table, rows: 문자열 행 배열}]"
    result["evidence"] = "[str] 이유서에 붙일 증거 목록"
    return result


def guidance(form, key, label):
    source = form["source"]
    return (
        f'{label} ({key}) · {source["law"]} {source["form"]} <개정 {source["revision"]}>\n'
        f'받는 곳은 {" / ".join(form["recipients"])} 귀하입니다. '
        "‘이의신청서’는 국세, ‘지방세 이의신청서’는 지방세 서식을 선택합니다.\n"
        "원고에 없는 사실·금액·신청 여부를 지어내지 마세요. 미정인 칸은 비우고 blanks를 사용자에게 알려 주세요. "
        "접수번호·접수일은 접수기관이 씁니다. 대리인이 있을 때만 agent를 입력하세요.\n"
        "날짜는 YYYY-MM-DD로 입력할 수 있습니다. 처분 내용은 disposition에 원문 설명이나 세부 금액을 적으세요. "
        "reason에 취지와 이유를 짧게 쓰면 앞쪽 칸에 들어갑니다. 칸을 넘거나 body에 번호 블록(l1~l4)·표를 주면 "
        "‘별지와 같음’을 적고 뒤쪽 다음에 이유서를 붙입니다. 이유서와 evidence 증거 목록은 법정 서식에 없는 "
        "별지이므로 기안문 본문 규칙으로 작성합니다.\n"
        "청구 기한(처분통지일부터 90일 등)은 세법 MCP tax_appeal_path로 확인"
    )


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
        if key in ("body", "evidence"):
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
            if kind == "quantity" and type(raw) is int:
                raw = str(raw)
            if not isinstance(raw, str):
                raise ValueError(f"{path}는 문자열로 입력하세요.")
            text = raw.strip()
            if not text:
                continue
            if kind == "choice" and text not in rule["choices"]:
                raise ValueError(f"{path} 선택지: {', '.join(rule['choices'])}")
            _put(doc, path, _정규화날짜(text) if kind == "date" else text)
    if "body" in structure:
        _validate_blocks(structure["body"])
        doc["body"] = deepcopy(structure["body"])
        _normalize_official_dates(doc)
    if "evidence" in structure:
        evidence = structure["evidence"]
        if not isinstance(evidence, list) or not all(isinstance(item, str) and item.strip() for item in evidence):
            raise ValueError("evidence는 증거 이름의 문자열 배열이어야 합니다.")
        doc["evidence"] = [item.strip() for item in evidence]
    return doc


def warnings(doc):
    required = (("claimant.name", "청구인 성명"), ("authority", "처분청"), ("notice_date", "처분통지일"),
                ("disposition", "처분 내용"), ("reason", "청구 이유"))
    result = [f"{label}({path}) 칸을 채워 주세요." for path, label in required
              if not _get(doc, path) and not (path == "reason" and doc.get("body"))]
    if bool(doc.get("objection_date")) != bool(doc.get("decision_date")):
        result.append("이의신청을 거쳤다면 이의신청을 한 날(objection_date)과 결정통지를 받은 날(decision_date)을 함께 확인하세요.")
    return result


def blanks(doc, *, form):
    return [{"위치": path, "자리표시": ""} for path in form["fields"]
            if _get(doc, path) is None and not (path == "reason" and doc.get("body"))
            and not (path.startswith("agent.") and not doc.get("agent"))]


def _separate_reason(doc, form):
    if doc.get("body"):
        return True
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
    if "check" in run:
        return re.sub(r"\[\s*\]", "[√]", text, count=1) if value == run["check"] else text
    mode = run.get("format")
    if mode == "details":
        return "  ".join(value[k] for k in ("text", "month", "tax", "amount") if k in value)
    if mode in ("date_part", "written_date"):
        match = re.fullmatch(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.", value)
        if mode == "written_date":
            return "{}년 {}월 {}일".format(*match.groups()) if match else value
        if match:
            return match.groups()[run["component"]] + text
        return value if run["component"] == 0 else ""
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
    for row in page["rows"]:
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
            yield run, value, "\n".join(wrapped), occupied > round(row["height"] * xml.PT)


def _front_and_blocks(doc, form):
    front = dict(doc)
    blocks = []
    separate_reason = None
    for run, value, wrapped, overflow in _bounded_values(doc, form["pages"][0]):
        field = run["field"]
        details = run.get("format") == "details"
        if field == "reason":
            separate_reason = overflow or bool(doc.get("body"))
        elif overflow:
            label = form["fields"][field + ".text" if details else field]["label"]
            blocks.append({"type": "h", "text": label})
            blocks.extend({"type": "p", "text": part} for part in value.splitlines())
        if value:
            shown = "별지와 같음" if overflow else wrapped
            front[field] = {"text": shown} if details else shown
    if separate_reason is None:
        separate_reason = _separate_reason(doc, form)
    if separate_reason:
        front["reason"] = "별지와 같음"
        if blocks:
            blocks.append({"type": "h", "text": form["fields"]["reason"]["label"]})
        blocks.extend({"type": "p", "text": line} for line in doc.get("reason", "").splitlines())
        blocks.extend(doc.get("body", []))
    if doc.get("evidence"):
        blocks.append({"type": "h", "text": "증거 목록"})
        blocks.extend({"type": "p", "text": f"{i}. {name}"} for i, name in enumerate(doc["evidence"], 1))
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
    if "width" in run and text == run.get("text"):
        # 전각 한글·반각 영숫자에서 원문 잉크 폭에 해당하는 장평을 구한다.
        measured = pt * xml.PT * sum(0.5 if c.isascii() else 1 for c in text)
        return text, measured, round(100 * run["width"] * xml.PT / measured)
    measured = max(1, fit.width(text, pt, 0))
    ratio = max(78, min(100, int(100 * max(1, available - 45) / measured)))
    return text, measured, ratio


def markdown(doc, spec, title, *, form):
    front, blocks = _front_and_blocks(doc, form)
    # GFM에 없는 행·열 병합은 HTML 표로 보존한다. 원고의 HTML 특수문자는 그대로 읽히게 한다.
    result = [f'# {form["title"]}', ""]
    for page in form["pages"]:
        result.append("<table>")
        for row in page["rows"]:
            result.append("<tr>")
            for cell in row["cells"]:
                spans = "".join(f' {attr}="{cell[attr]}"' for attr in ("rowspan", "colspan") if attr in cell)
                lines = [_line_text(line, front) for line in cell.get("lines", [])]
                content = "<br>".join(xml.escape(line).replace("\n", "<br>") for line in lines if line)
                result.append(f"<td{spans}>{content}</td>")
            result.append("</tr>")
        result.extend(["</table>", ""])
    if blocks:
        result.extend([f'## {form["reason_title"]}', "", *block_lines(blocks, spec)])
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
                extra = fit.width(text, pt, 0) - fit.width(run["text"].strip(), pt, 0)
                x = max(cursor, x - max(0, round(extra)))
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

    def build_form(self, doc, form, dst):
        front, blocks = _front_and_blocks(doc, form)
        pages = form["pages"]
        left = round(min(page["left"] for page in pages) * xml.PT)
        right_edge = max(page["left"] + sum(page["columns"]) for page in pages)
        settings = dict(width=59528, height=84189, top=round(pages[0]["top"] * xml.PT), bottom=2000,
                        left=left, right=59528 - round(right_edge * xml.PT), header=0, footer=0, gutter=0)
        self.text_w = settings["width"] - settings["left"] - settings["right"]
        controls = blank.sec_pr(settings)
        out = []
        for i, page in enumerate(pages):
            table = self._page_table(page, front)
            pp = self.para_pr("LEFT", 100, left=round(page["left"] * xml.PT) - left)
            out.append(self.p_raw(pp, self.char("돋움", 1), controls + table, page_break=i > 0))
            controls = ""
        if blocks:
            cp = self.char("돋움", 16, bold=True)
            out.append(self.p_raw(self.para_pr("CENTER", 140, nxt=700), cp,
                                  f'<hp:t>{xml.escape(form["reason_title"])}</hp:t>', page_break=True))
            self.doc = {"body": blocks}
            out.extend(self._본문())
        blank.save(dst, self.header, blank.section_xml(out), title=form["title"], preview=form["title"])


def compose(ministry, doc, dst, *, form):
    # 기안문 결문의 “이하 빈칸”을 이유서 표의 원고에 덧붙이지 않는다.
    AppealComposer(ministry, {}).build_form(doc, form, dst)
