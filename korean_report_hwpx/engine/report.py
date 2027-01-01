"""규칙 기반 개조식 보고서 생성기. 작성 Mia(윤승미)
보도자료 엔진(compose.Composer)의 공통부(빈 HWPX·글자/문단 모양·계층 문단·자간·표·상자·참고 표시)를 그대로 쓰고,
머리(표지·보도시점·담당 표) 대신 보고서 머리(제목 상자·작성일/작성부서 줄)와 붙임 쪽 머리만 바꾼다.
- 본문 규칙값: rules_report/<기관>.json — 보도자료 참고·붙임 구간 1,326건 실측(refs/보고서_서식_규칙.md)
- 기관 미지정·규칙 없음: rules_report/_공통.json(기관 간 최빈값). 기관 미지정이면 기관명 칸은 비운다.
- 본문은 항상 개조식(□ → ㅇ → - → *, ※), 소제목(Ⅰ. 추진 배경 등)은 "h".
- 간소화 모드(style="simplified"): 제목 상자 없음(일반 제목 문단), 표 머리 음영 없음, 번호 자동 부여, 표 병합 금지."""
import copy
import math
import re

from . import blank as B
from . import compose as C
from . import xml as X

ROOT = C.ROOT
COMMON = "공통"
STYLES = ("standard", "simplified")
REPORT_KINDS = ("standard", "internal")
# 장 제목(Ⅰ. Ⅱ. …, type "h") 모양 — structure.heading_style.
# plain: 지금까지와 같은 일반 문단(기본값, 기존 출력 그대로).
# box: 1행 1칸 표에 네 변 가는 선.
# band: 1행 3칸 띠 = 번호 칸(제목 상자 색 바탕·흰 글자) | 좁은 간격 칸 | 제목 칸(네 변 가는 선). 참고·붙임 쪽 머리 실측과 같은 꼴.
HEADING_STYLES = ("plain", "box", "band")
HEADING_SPACE_MAX = 40.0   # structure.heading_space_before(pt) 상한
_HEADING_NUMBER = re.compile(r"^\s*([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]{1,3}|X{1,3}(?:IX|IV|V?I{0,3})|(?:IX|IV|V?I{1,3}|V)|[1-9][0-9]?)\s*[.．]\s*(\S.*)$", re.S)  # 제목 안 줄바꿈도 제목 칸으로


def ministries():
    """보고서 규칙이 있는 기관(공통 제외)."""
    return sorted(p.stem for p in (ROOT / "rules_report").glob("*.json") if not p.stem.startswith("_"))


def _common():
    d = copy.deepcopy(B.load_json(ROOT / "rules_report/_공통.json"))
    r = d["pooled"]; it = d.get("items", {})
    v = lambda k, dft: (it.get(k) or {}).get("value", dft)
    # 제목 상자·표 머리는 기관별 최빈값의 기관 간 최빈값(일치율 표: refs/보고서_서식_규칙.md 2절)
    r["title_box"] = dict(r.get("title_box", {}), font=v("상자.font", "HY헤드라인M"), pt=v("상자.pt", 16.0), fill=v("상자.fill", "#000080"),
                          bold=v("상자.bold", False), bracket=v("상자.bracket", "plain"))
    r["table_head"] = dict(r.get("table_head", {}), font=v("표머리.font", "맑은 고딕"), pt=v("표머리.pt", 12.0), fill=v("표머리.fill", "#F2F2F2"),
                           bold=v("표머리.bold", True))
    r["table_head"]["fill"] = "#F2F2F2"   # 보고서 표 머리 행: #F2F2F2 (공무원 문서 실측 기준)
    return r


def resolve(org):
    """기관 이름 → (규칙 파일 이름, 표시할 기관명). 미지정·'공통' → 공통 규칙·기관명 없음, 규칙 없는 기관 → 공통 규칙·기관명 표시."""
    org = (org or "").strip()
    if not org or org in (COMMON, "_공통"): return COMMON, ""
    return (org if org in ministries() else COMMON), org


def load_rules(org):
    key, _ = resolve(org)
    base = _common()
    r = copy.deepcopy(B.load_json(ROOT / f"rules_report/{key}.json")) if key != COMMON else copy.deepcopy(base)
    r["_base"] = base
    r["style"] = "box"   # 보고서는 개조식(기관 보고서 구간이 문단식이어도 □ㅇ- 로)
    for k in ("title_box", "table_head"):
        r[k] = dict(base[k], **{a: b for a, b in (r.get(k) or {}).items() if b not in (None, "", "없음")})
    return r


class ReportComposer(C.Composer):
    LVMAP = {**C.Composer.LVMAP, "l4": "l4"}
    PRESS_SPACING = False   # 보고서: 문단 간격은 고정값, 보도자료용 _문단위간격.json·빈 줄 미적용

    def __init__(self, org, logo_path=None, style="standard", report_kind="standard",
                 line_spacing=None, para_space_before=None, **kw):
        if style not in STYLES:
            raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
        if report_kind not in REPORT_KINDS:
            raise ValueError(f"report_kind은 'standard' 또는 'internal': {report_kind}")
        self.rule_key, self.org_name = resolve(org)
        self.style = style
        self.report_kind = report_kind
        # 내부 결재 보고서: 본문 줄 간격 150%, 항목 문단 위 5pt (지시 2,3)
        # None일 때만 덮어써서 caller 명시값이 우선
        if report_kind == "internal":
            if line_spacing is None:
                line_spacing = 150
            if para_space_before is None:
                para_space_before = 5.0
        # 간격 옵션: line_spacing(%), para_space_before(pt) — None이면 규칙값/기본값 사용
        super().__init__(org, logo_path=logo_path, style=style,
                         line_spacing=line_spacing, para_space_before=para_space_before)
        th = self.R["table_head"]
        # 간소화 모드: 표 머리 음영 없음
        # 내부 결재 보고서: 표 머리 음영 없음 또는 회색
        if style == "simplified":
            fill = None
        elif report_kind == "internal":
            fill = "#E8E8E8"  # 회색 음영
        else:
            fill = th.get("fill")
        self.TH = {"fill": fill, "font": th.get("font") or "맑은 고딕", "pt": float(th.get("pt") or 12.0), "bold": bool(th.get("bold", True))}

    def load(self, org):
        return load_rules(org), {"page": B.page_settings(org)}

    def level(self, lv):
        out = super().level(lv)
        src = self.R["levels"].get(lv) or {}
        if lv == "l1" and src.get("font") == "HY헤드라인M":   # 보고서 □는 제목 서체를 쓰는 기관이 많음(9/31) — 그대로 둠
            out["font"], out["pt"] = "HY헤드라인M", src.get("pt") or out["pt"]
        # 14차 Fix: 줄 간격 150%를 standard를 포함한 모든 서식에 적용 (line_spacing 옵션 우선)
        if lv in ("l1", "l2", "l3", "p"):
            out["line"] = self.line_spacing if self.line_spacing is not None else 150
        return out

    # ── 보고서 머리 ──
    def title_box(self, doc):
        """제목 상자: 1행 1칸 표, 위·아래 굵은 선(기관 상자 색), 제목 서체(상자 라벨 서체) +4pt 가운데.
        간소화 모드(style="simplified"): 제목 상자 없이 일반 제목 문단으로 표시.
        내부 결재 보고서(report_kind="internal")도 같은 상자(라벨 칸 없음)."""
        if self.style == "simplified":
            return self._simplified_title(doc)
        tb = self.R["title_box"]; width = self.text_w - X.TEXT_PAD
        spec, lines = self.fit_title(doc.get("title") or "", {"font": tb.get("font") or "HY헤드라인M", "pt": float(tb.get("pt") or 16.0) + 4,
                                                             "bold": False, "spacing": -3}, width - 1700)
        cp = self.ch(spec)
        paras = "".join(self.p(self.para_pr("CENTER", 130), [(cp, ln)]) for ln in lines)
        h = int(len(lines) * spec["pt"] * 130 + 1700)
        bf = self.border_sides(("top", "bottom"), "0.5 mm", tb.get("fill") or "#000080")
        cell = self.cell(0, 0, width, h, paras, bf, margin=(850, 850, 700, 700))
        return self.tbl_para([cell], 1, 1, width, h, self.border(None, "NONE"))

    def _simplified_title(self, doc):
        """간소화 모드: 제목 상자 없이 일반 제목 문단(중앙 정렬, HY헤드라인M, +4pt)."""
        tb = self.R["title_box"]
        width = self.text_w
        spec, lines = self.fit_title(doc.get("title") or "", {"font": tb.get("font") or "HY헤드라인M", "pt": float(tb.get("pt") or 16.0) + 4,
                                                             "bold": False, "spacing": -3}, width)
        cp = self.ch(spec)
        return "".join(self.p(self.para_pr("CENTER", 130), [(cp, ln)]) for ln in lines)

    def byline(self, doc):
        """작성일·작성부서 줄(오른쪽 정렬).
        내부 결재 보고서(report_kind="internal"): "'26. 10. 8.(목) / 과·팀명" 형식(기관명 없음).
        표준 보고서: "2026. 10. 8.  부서명" 형식."""
        date = doc.get("date") or ""
        dept = doc.get("dept") or ""
        if not date.strip() and not dept.strip(): return None

        if self.report_kind == "internal":
            # 내부 결재: "'26. 10. 8.(목) / 과·팀명" 형식
            # 날짜 형식 변환: "2026. 10. 8." → "'26. 10. 8.(목)"
            date_str = self._format_internal_date(date)
            parts = [date_str, dept.strip()]
            txt = "  /  ".join(p for p in parts if p.strip())
        else:
            # 표준: "2026. 10. 8.  부서명  기관명" 형식
            parts = [date, self.org_name, dept]
            txt = "  ".join(p.strip() for p in parts if p.strip())

        if not txt.strip(): return None
        L_ = self.level("l2")
        return self.p(self.para_pr("RIGHT", 130), [(self.char(L_["font"], 12.0, -2), txt)])

    def approval_block(self, approval):
        """기안자·검토자·결재권자 순서로 직위 아래에 성명 또는 빈 서명 칸을 둔다."""
        roles = [approval["drafter"], *approval.get("reviewers", []), approval["approver"]]
        font, pt = self.TH["font"], self.TH["pt"]
        metrics = C.WIDTHS.get(font) or C.WIDTHS["바탕"]
        labels = [[role.get(field) or "" for role in roles] for field in ("title", "name")]
        measured = [[C.F.width(text, pt, 0, w=metrics) for text in row] for row in labels]
        # 성명이 비어도 손으로 서명할 폭을 확보하고, 칸이 많으면 본문 폭에 맞춘다.
        padding = 2 * X.CELL_MARGIN
        widths = self.fit_widths([
            max(20 * C.HU_MM, min(self.text_w, math.ceil(max(title, name)) + padding))
            for title, name in zip(*measured)
        ])
        border = self.border()
        char, para = self.char(font, pt), self.para_pr("CENTER", 130)
        line_height = int(pt * X.PT * 1.3)
        rows, heights = [], []
        for r, (texts, lengths) in enumerate(zip(labels, measured)):
            lines = max(math.ceil(length / max(1, width - padding)) for length, width in zip(lengths, widths))
            # 서명 행은 내용이 없어도 두 줄 높이를 둔다.
            height = padding + max(1 if r == 0 else 2, lines) * line_height
            heights.append(height)
            rows.append("".join(self.cell(c, r, width, height, self.p(para, [(char, text)]), border)
                                for c, (text, width) in enumerate(zip(texts, widths))))
        return self.tbl_para(rows, len(rows), len(roles), sum(widths), sum(heights), border, align="RIGHT")

    def _format_internal_date(self, date_str):
        """내부 결재용 날짜 형식 변환: '2026. 10. 8.' -> "'26. 10. 8.(목)'"."""
        import datetime, re
        m = re.match(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?", date_str)
        if not m: return date_str
        year, month, day = m.group(1), m.group(2), m.group(3)
        short_year = year[2:]
        # 요일: datetime.date.weekday() 사용 (월=0 → "월화수목금토일")
        wd = datetime.date(int(year), int(month), int(day)).weekday()
        weekday = ["월", "화", "수", "목", "금", "토", "일"][wd]
        return f"'{short_year}. {month}. {day}.({weekday})"

    def heading(self, text, prev=None):
        """소제목(Ⅰ. 추진 배경 등): 상자 서체, □ 크기 +1pt, 다음 문단과 같은 쪽.
        prev 지정 시 해당 문단 위(prev) 값을 사용. 본문 조립(blocks)은 늘 10pt(1000)를 넘긴다.
        prev 미지정(직접 호출) 시 간소화 모드는 10pt(1000), 표준은 0 — 기존 값 그대로.
        structure.heading_space_before가 있으면 그 값(pt)이 prev보다 앞선다."""
        L_ = self.level("l1"); tb = self.R["title_box"]
        hc = self.char(tb.get("font") or "HY헤드라인M", L_["pt"] + 1, -2, bool(tb.get("bold")))
        # 간소화 모드: 소제목 문단 위 10pt(prev=1000) 적용 (첫 소제목 포함)
        # Fix 2: 표 다음 소제목은 prev 파라미터로 지정된 값 사용, 그 외는 기본 간소화/표준 값
        if prev is None:
            prev = 1000 if self.style == "simplified" else 0
        space = getattr(self, "heading_space_before", None)
        if space is not None:   # structure.heading_space_before(pt)가 있으면 모든 장 제목 위 간격을 그 값으로
            prev = int(round(space * 100))
        text = text.strip("* ")
        shape = getattr(self, "heading_style", "plain")
        if shape != "plain":
            return self._heading_table(text, prev, hc, L_["pt"] + 1, shape)
        # 간소화 모드: 개요 수준 지정 안 함 (6차 수정)
        return self.p(self.para_pr("JUSTIFY", L_["line"], keep=True, prev=prev, heading_level=None),
                      [(hc, text)], outline_level=None)

    def _heading_table(self, text, prev, hc, pt, shape):
        """장 제목을 표로 감싼다(heading_style box·band). 표를 담은 문단에 위 간격(prev)과 '다음 문단과 같은 쪽'을 준다.
        band는 'Ⅰ. 추진 배경'을 번호 칸 'Ⅰ'과 제목 칸 '추진 배경'으로 나눈다. 번호가 없으면 box로 그린다."""
        tb = self.R["title_box"]
        tw = self.text_w - X.TEXT_PAD
        h = int(pt * X.PT * 1.25 + 800)
        thin = "0.12 mm"
        m = _HEADING_NUMBER.match(text) if shape == "band" else None
        if m:
            label, title = m.group(1), m.group(2).strip()
            fill = tb.get("fill") or "#000080"
            font = tb.get("font") or "HY헤드라인M"
            wd = C.WIDTHS.get(font) or C.WIDTHS["바탕"]
            w1 = max(int(tw * 0.08), int(C.F.width(label, pt, 0, 100, wd) * 1.15 + 600))
            w2 = max(400, int(tw * 0.016)); w3 = tw - w1 - w2
            lab = self.char(font, pt, 0, bool(tb.get("bold")), "#FFFFFF")
            c1 = self.cell(0, 0, w1, h, self.p(self.para_pr("CENTER", 100), [(lab, label)]),
                           self.border_sides({s: thin for s in X.SIDES}, color=fill, fill=fill))
            c2 = self.cell(1, 0, w2, h, self.p(self.para_pr("CENTER", 100), [(self.char("바탕", 10.0), "")]),
                           self.border(None, "NONE"), margin=X.NO_MARGIN)
            c3 = self.cell(2, 0, w3, h, self.p(self.para_pr("LEFT", 100), [(hc, title)]),
                           self.border_sides({s: thin for s in X.SIDES}), margin=(566, 141, 141, 141))
            rows, ncol = [c1 + c2 + c3], 3
        else:
            c1 = self.cell(0, 0, tw, h, self.p(self.para_pr("LEFT", 100), [(hc, text)]),
                           self.border_sides({s: thin for s in X.SIDES}), margin=(566, 566, 141, 141))
            rows, ncol = [c1], 1
        tbl = X.tbl_xml(C._rid(), self.border(None, "NONE"), 1, ncol, int(tw), h,
                        "".join(f"<hp:tr>{r}</hp:tr>" for r in rows), align="LEFT")
        return self.p_raw(self.para_pr("LEFT", 100, prev=prev, keep=True), self.char("바탕", 10.0), tbl) + self._heading_gap()

    def _heading_gap(self):
        """표로 그린 장 제목 뒤 4pt 빈 문단(다음 문단과 같은 쪽) — 표 바로 아래 □가 표 선에 붙지 않게."""
        return self.p(self.para_pr("JUSTIFY", 100, prev=0, nxt=0, keep=True), [(self.char("바탕", 4.0), "")])

    def item(self, lv, text, *, heading_level=None):
        if heading_level is not None:
            text = _strip_existing_number(text)
        return super().item(lv, text, heading_level=heading_level)

    # ── 조립 ──
    def render(self, doc):
        """문서를 조립해 self.section(본문 XML)·self.preview를 채운다. 저장은 save() — 분량 예측이 저장 전 XML을 그대로 쓴다."""
        self.heading_style, self.heading_space_before = heading_options(doc)
        outline = doc.get("outline_numbering") is True
        if outline:
            self.header = B.with_body_outline(self.header)
        elif self.style == "standard":
            doc = _simplify_numbers(doc, l4_only=True)
        out = []
        if self.logo_path:   # 사용자가 준 로고(선택): 제목 상자 위 가운데, 높이 12mm 안
            bid, pw, ph = self.add_image(self.logo_path)
            out.append(self.p_raw(self.para_pr("CENTER", 100), self.char("바탕", 10.0), self.picture(bid, pw, ph, 40 * C.HU_MM, 12 * C.HU_MM)))
        out.append(self.title_box(doc))
        bl = self.byline(doc)
        out += [self.spacer(4.0), bl] if bl else []
        if self.report_kind == "internal" and doc.get("approval"):
            out.append(self.approval_block(doc["approval"]))
        out.append(self.title_gap())
        controls = B.section_controls(self.L.get("page", {}), page_number=self.report_kind == "internal" or doc.get("page_number") is True,
                                      outline=outline)
        out[0] = re.sub(r"(<hp:p\b[^>]*>)", lambda m: m.group(1) + controls, out[0], count=1)
        self.blocks(doc.get("body", []), out, outline=outline)
        for k, a in enumerate(doc.get("appendix", []), 1):   # 붙임·참고: 새 쪽
            heading = {"type": "appx_h", "text": a.get("title") or f"붙임 {k}", "heading": a.get("heading", "")}
            self.blocks([heading] + a.get("body", []), out, outline=outline)
        out = [o for o in out if o]
        section = B.section_xml(out)
        prv = "\n".join(t for t in (re.sub(r"<[^>]+>", "", x.replace("<hp:nbSpace/>", " ")) for x in re.findall(r"<hp:t>(.*?)</hp:t>", section)) if t.strip())
        import html
        self.section, self.preview = section, html.unescape(prv)[:1000]
        return self

    def save(self, dst):
        B.save(dst, self.header, self.section, self.images, self.preview, "보고서"); return dst

    def build(self, doc, dst):
        return self.render(doc).save(dst)

    def table(self, rows, head=None):
        """보고서 표: 위·아래 굵은 선(0.5mm), 머리 아래 이중선(DOUBLE_SLIM 0.7mm), 안쪽 선(0.12mm),
        좌우 바깥선 없음, 머리 행만 #F2F2F2 음영. compose.py 부모 table()로 기본 XML을 만든 뒤
        셀별 borderFillIDRef를 새 규칙에 맞게 다시 매긴다."""
        spans = {}
        if any(isinstance(cell, dict) for row in rows for cell in row):
            rows, spans = normalize_table_grid(rows)
        tbl_xml = super().table(rows, head=head, spans=spans)
        nrow = len(rows)
        if not nrow:
            return tbl_xml
        is_head_row = [False] * nrow
        if self.TH.get("fill"):
            is_head_row[0] = True
        elif head:
            is_head_row[0] = True
        _bf_cache = {}
        def _bf(top, bottom, left, right, fill):
            key = (top, bottom, left, right, fill)
            if key in _bf_cache:
                return _bf_cache[key]
            btype = lambda t: t if t in ("NONE",) else ("DOUBLE_SLIM" if t == "HEADER_BOTTOM" else "SOLID")   # HWPX 이중선 이름
            bwidth = lambda t: {"HEADER_BOTTOM": "0.7 mm", "OUTER_TOP": "0.5 mm", "OUTER_BOTTOM": "0.5 mm"}.get(t, "0.12 mm")
            t_def = (btype(top), bwidth(top)) if top != "NONE" else ("NONE", "0.1 mm")
            b_def = (btype(bottom), bwidth(bottom)) if bottom != "NONE" else ("NONE", "0.1 mm")
            l_def = (btype(left), bwidth(left)) if left != "NONE" else ("NONE", "0.1 mm")
            r_def = (btype(right), bwidth(right)) if right != "NONE" else ("NONE", "0.1 mm")
            el = X.border_xml([(*d, "#000000") for d in (l_def, r_def, t_def, b_def)], fill)
            _bf_cache[key] = self._add("borderFills", "borderFill", el)
            return _bf_cache[key]
        OUTER_TOP = "OUTER_TOP"; OUTER_BOTTOM = "OUTER_BOTTOM"; HEADER_BOTTOM = "HEADER_BOTTOM"
        tbl = re.sub(r'<hp:tbl\b[^>]*>.*?</hp:tbl>', lambda m: self._rebuild_table(m.group(0), rows, spans, is_head_row, _bf, OUTER_TOP, OUTER_BOTTOM, HEADER_BOTTOM), tbl_xml, count=1, flags=re.S)
        return tbl

    def _rebuild_table(self, tbl_xml, rows, spans, is_head_row, _bf, OUTER_TOP, OUTER_BOTTOM, HEADER_BOTTOM):
        ncol = max(len(r) for r in rows)
        nrow = len(rows)

        def cell_repl(m):
            tc_xml = m.group(0)
            addr = re.search(r'<hp:cellAddr\b[^>]*/>', tc_xml)
            if not addr:
                return tc_xml
            ra = re.search(r'rowAddr="(\d+)"', addr.group(0))
            ca = re.search(r'colAddr="(\d+)"', addr.group(0))
            if not ra or not ca:
                return tc_xml
            ri, ci = int(ra.group(1)), int(ca.group(1))
            rowspan, colspan = spans.get((ri, ci), (1, 1))
            last_row = ri + rowspan - 1
            top = OUTER_TOP if ri == 0 else (HEADER_BOTTOM if is_head_row[ri - 1] else "INNER")
            if spans and last_row == nrow - 1:
                bottom = OUTER_BOTTOM
            elif is_head_row[last_row]:
                bottom = HEADER_BOTTOM
            else:
                bottom = OUTER_BOTTOM if last_row == nrow - 1 else "INNER"
            left = "NONE" if ci == 0 else "INNER"
            right = "NONE" if ci + colspan == ncol else "INNER"
            fill = self.TH.get("fill") if is_head_row[ri] else None
            bf = _bf(top, bottom, left, right, fill)
            return re.sub(r'borderFillIDRef="[^"]*"', f'borderFillIDRef="{bf}"', tc_xml, count=1)
        return re.sub(r'<hp:tc\b[^>]*>.*?</hp:tc>', cell_repl, tbl_xml, flags=re.S)


def heading_options(doc):
    """structure의 장 제목 선택지 → (heading_style, heading_space_before pt 또는 None). 잘못된 값은 ValueError."""
    shape = doc.get("heading_style")
    shape = "plain" if shape in (None, "") else shape
    if shape not in HEADING_STYLES:
        raise ValueError(f"heading_style은 {' · '.join(HEADING_STYLES)} 중 하나: {shape!r}")
    space = doc.get("heading_space_before")
    if space is not None:
        if isinstance(space, bool) or not isinstance(space, (int, float)) or not 0 <= space <= HEADING_SPACE_MAX:
            raise ValueError(f"heading_space_before는 0~{HEADING_SPACE_MAX:g} 사이 숫자(pt): {space!r}")
        space = float(space)
    return shape, space


# 기존 번호 접두사 제거용 정규식: 텍스트 앞에 이미 붙은 번호(Ⅰ. 1. 가. 1) 가) 등)를 제거
_EXISTING_NUMBER_RE = re.compile(
    r"^\s*"  # 선행 공백
    r"(?:"  # 번호 패턴 그룹 시작
    r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]\."  # 로마 숫자: Ⅰ. Ⅱ. ... Ⅹ. Ⅺ. Ⅻ.
    r"|(?:X{1,3}|XL|LX{0,3})(?:IX|IV|V?I{0,3})\.(?=\s)"  # ASCII 로마 숫자: XIII. XIV. … (13번째 이후). 약어(IT. DX.)는 지우지 않음
    r"|[1-9][0-9]?\."  # 아라비아 숫자: 1. 2. 10. 등
    r"|[가-힣]\."  # 한글 자음: 가. 나. ... 하. 거. ... 허. 고. ... 호.
    r"|[1-9][0-9]?\)"  # 괄호 숫자: 1) 2) 등
    r"|[가-힣]\)"  # 괄호 한글: 가) 나) ... 하) 거) ... 허) 고) ... 호.)
    r")"
    r"\s*"  # 번호 뒤 공백
)


class UnnumberedText(str):
    """항목 번호가 없는 원고. '1.5%' 같은 본문 첫 글자까지 그대로 쓴다."""


def _strip_existing_number(text):
    """텍스트 앞에 이미 붙은 번호 접두사(Ⅰ. 1. 가. 1) 가) 등)를 제거.
    간소화 모드에서 자동 번호 부여 시 중복을 방지하기 위해 사용."""
    if not text or isinstance(text, UnnumberedText):
        return text
    return _EXISTING_NUMBER_RE.sub("", text, count=1)


def _int_to_roman(n):
    """13 이상의 정수를 ASCII 로마 숫자 문자열로 변환 (XIII, XIV, ...)."""
    vals = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
            (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = []
    for v, sym in vals:
        while n >= v:
            out.append(sym); n -= v
    return "".join(out)


# 간소화 모드 번호 목록 — 소제목(로마 숫자), 대항목(1.), 중항목(가.), 소항목(1)), 그 아래(가))
_ROMAN_UNICODE = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ", "Ⅶ", "Ⅷ", "Ⅸ", "Ⅹ"]  # 1~10
_ROMAN_UNICODE_EXTENDED = ["Ⅺ", "Ⅻ"]  # 11~12
_GAJJA_ROUND1 = ["가", "나", "다", "라", "마", "바", "사", "아", "자", "차", "카", "타", "파", "하"]  # 1~14
_GAJJA_ROUND2 = ["거", "너", "더", "러", "머", "버", "서", "어", "저", "처", "커", "터", "퍼", "허"]  # 15~28
_GAJJA_ROUND3 = ["고", "노", "도", "로", "모", "보", "소", "오", "조", "초", "코", "토", "포", "호"]  # 29~42


def _gajja_for(i):
    """i번째(1-based) 중항목·소항목 아래 번호 글자. 42개 넘으면 반복."""
    i = (i - 1) % 42
    if i < 14: return _GAJJA_ROUND1[i]
    if i < 28: return _GAJJA_ROUND2[i - 14]
    return _GAJJA_ROUND3[i - 28]


def _simplify_numbers(s, *, l4_only=False, outline=False):
    """구조 JSON의 body와 appendix에 간소화 모드 번호(Ⅰ. 1. 가. 1) 가))를 자동 부여.
    level은 h=0, l1=1, l2=2, l3=3, 그 아래는 4(가)로 처리. 사용자가 번호를 직접 쓰지 않음.
    텍스트에 이미 붙은 번호 접두사는 정규화로 제거한 후 자동 번호를 부여한다.
    표준 모드(l4_only)는 l4에만, 개요 모드(outline)는 소제목(h)에만 텍스트 번호를 붙인다."""
    counters = [0, 0, 0, 0, 0]  # Ⅰ., 1., 가., 1), 가) 카운터

    def _number_for_level(level):
        """수준에 따른 번호 문자열 반환. 리셋은 _process_body에서 처리."""
        if level == 0:  # h (소제목)
            counters[0] += 1
            n = counters[0]
            if n <= 10:
                roman = _ROMAN_UNICODE[n - 1]
            elif n <= 12:
                roman = _ROMAN_UNICODE_EXTENDED[n - 11]
            else:
                roman = _int_to_roman(n)  # XIII, XIV, ...
            return f"{roman}. "
        elif level == 1:  # l1
            counters[1] += 1
            return f"{counters[1]}. "
        elif level == 2:  # l2
            counters[2] += 1
            return f"{_gajja_for(counters[2])}. "
        elif level == 3:  # l3
            counters[3] += 1
            return f"{counters[3]}) "
        else:  # level >= 4: 가)
            counters[4] += 1
            return f"{_gajja_for(counters[4])}) "

    levels = {"h": 0, "l1": 1, "l2": 2, "l3": 3, "l4": 4}

    def _process_body(body):
        result = []
        for b in body:
            typ = b.get("type")
            new_b = dict(b)
            if typ in levels and (not outline or typ == "h"):
                level = levels[typ]
                counters[level + 1:] = [0] * (4 - level)
                if typ == "l4" or not l4_only:
                    text = b.get("text", "")
                    text = C.L4_NUMBER.sub("", text, count=1) if typ == "l4" else _strip_existing_number(text)
                    new_b["text"] = _number_for_level(level) + text
            if "body" in b:
                new_b["body"] = _process_body(b["body"])
            result.append(new_b)
        return result

    s = dict(s)
    s["body"] = _process_body(s.get("body") or [])
    # 붙임(appendix)마다 번호 카운터 초기화: 각 붙임마다 1. 가. 1) 체계로 1부터 시작
    orig_appendix = s.get("appendix") or []
    s["appendix"] = []
    for a in orig_appendix:
        counters[0] = 0; counters[1] = 0; counters[2] = 0; counters[3] = 0; counters[4] = 0
        s["appendix"].append(dict(a, body=_process_body(a.get("body") or [])))
    return s


def _add_table_numbers(s):
    """간소화 모드: caption 앞에 〈표 N〉 형식 자동 번호 부여."""
    table_counter = [0]

    def _process_body(body):
        result = []
        for b in body:
            new_b = dict(b)
            if b.get("type") == "caption":
                table_counter[0] += 1
                new_b["text"] = f"〈표 {table_counter[0]}〉 " + b.get("text", "")
            if "body" in b:
                new_b["body"] = _process_body(b["body"])
            result.append(new_b)
        return result

    s = dict(s)
    s["body"] = _process_body(s.get("body") or [])
    s["appendix"] = [dict(a, body=_process_body(a.get("body") or [])) for a in s.get("appendix") or []]
    return s


# server.build_document·pages._build_temp_hwpx 공용 — 표 제목 키를 caption 블록으로
def _convert_table_titles(s):
    """table 블록의 title/caption 키를 caption 블록으로 변환.
    table.title 또는 table.caption이 있으면 표 바로 앞에 caption 블록을 삽입하고
    table 블록에서는 해당 키를 제거한다. 모든 스타일(standard·internal·simplified)에서
    표 제목이 자동으로 출력되도록 한다."""
    def _process_body(body):
        result = []
        for block in body:
            b = dict(block)
            if b.get("type") == "table" and (b.get("title") or b.get("caption")):
                title = b.pop("title", None) or b.pop("caption", "")
                result.append({"type": "caption", "text": title})
            if "body" in b:
                b["body"] = _process_body(b["body"])
            result.append(b)
        return result

    s = dict(s)
    s["body"] = _process_body(s.get("body") or [])
    s["appendix"] = [dict(a, body=_process_body(a.get("body") or [])) for a in s.get("appendix") or []]
    return s


def normalize_table_grid(rows):
    """좌상단 기준 표 좌표를 검증하고 (텍스트 격자, 병합 범위)를 반환한다.

    입력의 열 인덱스는 병합 여부와 관계없이 고정이다. 덮인 칸은 비워 두며,
    반환 격자에서는 None으로 표시한다. 병합 범위는 (행 수, 열 수) 순서다.
    """
    nrows = len(rows)
    ncols = max(map(len, rows), default=0)
    grid = [[""] * ncols for _ in rows]
    spans = {}
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            where = f"rows[{ri}][{ci}]"
            value = cell.get("text", "") if isinstance(cell, dict) else cell
            value = "" if value is None else str(value)
            has_merge = isinstance(cell, dict) and "merge" in cell
            if grid[ri][ci] is None:
                if has_merge:
                    raise ValueError(f"{where}: 병합 범위가 겹침")
                if value:
                    raise ValueError(f"{where}: 병합으로 덮인 칸에 값이 있음")
                continue
            # 셀 높이 계산과 HWPX 문단 생성이 같은 줄 경계를 사용한다.
            grid[ri][ci] = value.replace("\r\n", "\n").replace("\r", "\n")
            if not has_merge:
                continue
            merge = cell["merge"]
            if not isinstance(merge, dict):
                raise ValueError(f"{where}: merge는 row·col을 담은 객체여야 함")
            rowspan, colspan = merge.get("row", 1), merge.get("col", 1)
            if any(type(span) is not int or span < 1 for span in (rowspan, colspan)):
                raise ValueError(f"{where}: merge.row·merge.col은 1 이상의 정수여야 함")
            if ri + rowspan > nrows or ci + colspan > ncols:
                raise ValueError(f"{where}: 병합 범위가 표를 벗어남")
            if (rowspan, colspan) == (1, 1):
                continue
            spans[ri, ci] = rowspan, colspan
            for r in range(ri, ri + rowspan):
                for c in range(ci, ci + colspan):
                    if (r, c) == (ri, ci):
                        continue
                    if grid[r][c] is None:
                        raise ValueError(f"{where}: rows[{r}][{c}]에서 병합 범위가 겹침")
                    grid[r][c] = None
    return grid, spans


def expand_table_merges(rows):
    """병합 범위에 시작 칸의 값을 반복한다."""
    if not any(isinstance(cell, dict) for row in rows for cell in row):
        return rows
    grid, spans = normalize_table_grid(rows)
    for (ri, ci), (rowspan, colspan) in spans.items():
        for r in range(ri, ri + rowspan):
            grid[r][ci:ci + colspan] = [grid[ri][ci]] * colspan
    return grid


def _unroll_table_merges(rows):
    """보고서 이외 문서의 간소화 마크다운 호환 처리: 표 셀 병합이 있으면 같은 값을 행마다 반복하도록 풀어 쓴다.
    병합 셀은 {'text': '값', 'merge': {'row': N, 'col': M}} 형식.
    row=N은 세로 병합 행 수, col=M은 가로 병합 열 수."""
    if not rows: return rows
    nrows = len(rows)
    ncol = max(len(r) for r in rows)
    # 병합 정보: (ri, ci) -> (rowspan, colspan, text)
    merges = {}

    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            if isinstance(cell, dict) and cell.get("merge"):
                merge = cell["merge"]
                rowspan = merge.get("row", 1)
                colspan = merge.get("col", 1)
                text = cell.get("text", "")
                merges[(ri, ci)] = (rowspan, colspan, text)

    # 병합을 풀어서 각 행에 값 채우기
    result = []
    for ri in range(nrows):
        row_data = rows[ri]
        new_row = []
        for ci in range(ncol):
            cell = row_data[ci] if ci < len(row_data) else ""
            if isinstance(cell, dict) and cell.get("merge"):
                # 병합 시작 위치: 해당 텍스트 사용
                new_row.append(cell.get("text", ""))
            elif isinstance(cell, dict):
                new_row.append(cell.get("text", ""))
            else:
                # 일반 셀 또는 병합 대상 위치
                val = str(cell) if cell or type(cell) in (int, float) else ""
                if not val:
                    # 위쪽 병합 확인
                    for look_ri in range(ri - 1, -1, -1):
                        if (look_ri, ci) in merges:
                            rowspan, colspan, text = merges[(look_ri, ci)]
                            if ri < look_ri + rowspan:
                                val = text
                                break
                        # 중간에 일반 값이 있으면 중단
                        if look_ri < len(rows) and ci < len(rows[look_ri]):
                            c = rows[look_ri][ci]
                            if not (isinstance(c, dict) and c.get("merge")):
                                if isinstance(c, dict):
                                    if c.get("text"): break
                                elif str(c) if c else "": break
                if not val:
                    # 왼쪽 병합 확인
                    for look_ci in range(ci - 1, -1, -1):
                        if (ri, look_ci) in merges:
                            rowspan, colspan, text = merges[(ri, look_ci)]
                            if ci < look_ci + colspan:
                                val = text
                                break
                        if look_ci < len(row_data):
                            c = row_data[look_ci]
                            if not (isinstance(c, dict) and c.get("merge")):
                                if isinstance(c, dict):
                                    if c.get("text"): break
                                elif str(c) if c else "": break
                new_row.append(val)
        result.append(new_row)
    return result


def compose(org, doc, dst, override=None, logo_path=None, style="standard", report_kind="standard", **kw):
    if style not in STYLES:
        raise ValueError(f"style은 'standard' 또는 'simplified': {style}")
    if report_kind not in REPORT_KINDS:
        raise ValueError(f"report_kind은 'standard' 또는 'internal': {report_kind}")
    c = ReportComposer(org, logo_path=logo_path, style=style, report_kind=report_kind, **kw); c.override = override or {}
    # 간소화 모드: 번호 부여, 표 제목 번호, 표 병합 풀어쓰기
    if style == "simplified":
        doc = _simplify_numbers(doc, outline=doc.get("outline_numbering") is True)
        doc = _add_table_numbers(doc)
        def expand_tables(blocks):
            return [dict(b, rows=expand_table_merges(b.get("rows", []))) if b.get("type") == "table" else b
                    for b in blocks]

        doc = dict(doc, body=expand_tables(doc.get("body", [])))
        doc["appendix"] = [dict(a, body=expand_tables(a.get("body", []))) for a in doc.get("appendix", [])]
    c.render(doc)
    if dst: c.save(dst)   # dst 없으면 조립만(header·section) — 분량 예측 뒤 c.save(dst)
    return c
