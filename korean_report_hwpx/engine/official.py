"""기안문(별지 제1호서식) 생성기. 작성 Mia(윤승미)·Claude 2026-10-14.
근거: 행정업무의 운영 및 혁신에 관한 규정 제7조④⑤⑥, 시행규칙 제2조·제4조·제6조(법제처 2026-01-01 시행본).
서식 값: rules_official/_공통.json에서만 읽는다(코드 상수 금지)."""
import copy, html, re

from .. import letter_forms
from . import blank as B
from . import compose as C
from . import xml as X
from .compose import Composer
from .report import _strip_existing_number  # 항목 번호 접두사 제거 — report.py 한 곳에서만 정의

ROOT = C.ROOT


def _common():
    return copy.deepcopy(B.load_json(ROOT / "rules_official" / "_공통.json"))


_HANGUL_ORDER = "가나다라마바사아자차카타파하"


_BOLD = re.compile(r"(?<!\*)\*\*(?!\*)(?=\S)([^\n]+?)(?<=\S)(?<!\*)\*\*(?!\*)")


def plain_body_text(text):
    return _BOLD.sub(r"\1", text)


def item_label(pat, c):
    """항목 번호 패턴(규칙 body.numbering의 "1." "가." "1)" "가)" "(1)" "(가)" "①" "㉮")과 순번 c(1부터)로 라벨 문자열(뒤 공백 포함). HWPX·마크다운 공통 (Claude 10-14)"""
    h = _HANGUL_ORDER[(c - 1) % len(_HANGUL_ORDER)]
    return {"1.": f"{c}. ", "가.": f"{h}. ", "1)": f"{c}) ", "가)": f"{h}) ", "(1)": f"({c}) ", "(가)": f"({h}) ",
            "①": f"{chr(0x2460 + c - 1)} ", "㉮": f"{chr(0x326E + c - 1)} "}.get(pat, f"{c}. ")


class OfficialComposer(Composer):
    """기안문(별지 제1호서식)composer. compose.Composer를 상속하고 규칙·조립을 overrides."""
    DOCUMENT_LABEL = "기안문"
    CIVIL_REPLY = False
    PRESS_SPACING = False   # 기안문: 문단 간격은 고정값(gap_pt=6.0), 보도자료용 _문단위간격.json·빈 줄 미적용

    def __init__(self, org, doc, logo_path=None):
        self.org = org
        body = blank_below_body(doc)
        self.blank_below = body is not None     # 표 중간까지만 작성: "이하 빈칸"을 넣고 "끝"은 쓰지 않는다(제4조⑤2호)
        self.doc = {**doc, "body": body} if self.blank_below else doc
        self.logo_path = logo_path
        self.R = _common()          # rules_official/_공통.json
        self.L = {"page": B.page_settings("")}   # A4 페이지 정보 (blank.page_settings default)
        self.cache = {}
        self.images = []
        self.outline = not self.CIVIL_REPLY and doc.get("outline_numbering") is True
        self.header = B.header_xml()
        if self.outline:
            self.header = B.with_body_outline(self.header)
        self.base_para = "0"
        self.base_char = "0"
        self._seq = 7000000
        pg = self.L["page"]
        self.text_w = pg.get("width", 59528) - pg.get("left", 5669) - pg.get("right", 5669)
        # 규칙 속기
        self._org_r = self.R["org"]
        self._hl = self.R["head_line"]
        self._body = self.R["body"]
        self._att = self.R["attachments"]
        self._end = self.R["end_mark"]
        self._rec = self.R["recipients"]
        self._appr = self.R["approval_table"]
        self._foot = self.R["footer_lines"]

    # ── 규칙값 (공식 문서 전용) ──

    def level(self, lv):
        """항목 level(l1~l6) → 글꼴·크기·들여쓰기. 규칙은 _공통.json body.*."""
        base = self._body
        pt = float(base.get("pt", 15.0))
        font = base.get("font", "휴먼명조")
        line = int(base.get("line", 160))
        return {"mark": "", "lead": 0, "gap": 1, "font": font, "pt": pt, "line": line}

    def gap_pt(self, a, b):
        return 6.0

    # ── 조립 ──

    def build(self, dst):
        out = []

        # 로고(선택): 두문 여백 위 가운데
        if self.logo_path:
            bid, pw, ph = self.add_image(self.logo_path)
            out.append(self.p_raw(self.para_pr("CENTER", 100), self.char("바탕", 10.0),
                                  self.picture(bid, pw, ph, 40 * C.HU_MM, 12 * C.HU_MM)))

        # ── 두문 ──
        out.extend(self._두문())

        # ── 본문 (항목 번호 자동 부여) ──
        body_out = self._본문()
        out.extend(body_out)

        # ── 붙임 (마지막 줄에 "끝." 포함) ──
        atts = self.doc.get("attachments") or []
        if atts:
            att_out, 끝표시_포함 = self._붙임(atts)
            out.extend(att_out)
        else:
            끝표시_포함 = False

        # ── "끝." 표시 ──
        # - 붙임이 있으면: 마지막 붙임 줄에 이미 "끝." 포함 → 별도 줄 없음
        # - 붙임이 없고 본문이 table로 끝나면: 표 아래 왼쪽 기본선에서 한 글자 띄운 "끝." 줄
        # - 붙임이 없고 본문이 text로 끝나면: 별도 "끝." 줄 (또는 마지막 text 줄에 붙일 수도 있으나,
        #   현재 구조상 별도 줄로 처리)
        body_ended_table = self._본문끝사항(body_out) if not atts else False
        if not 끝표시_포함 and not self.blank_below:
            if self.CIVIL_REPLY and not any(body_out):
                out.extend(self._끝표시(False, False))
            elif body_ended_table:
                out.extend(self._끝표시(True, False))
            else:
                # 제4조⑤1호: 본문 마지막 글자에서 한 글자 띄우고 "끝." — 마지막 글 문단 끝에 붙인다 (Claude 10-14)
                gap = self._end.get("gap", "  "); txt = self._end.get("text", "끝.")
                for i in range(len(out) - 1, -1, -1):
                    if isinstance(out[i], str) and "</hp:t>" in out[i] and "<hp:tbl" not in out[i]:
                        k = out[i].rfind("</hp:t>")
                        out[i] = out[i][:k] + X.escape(gap + txt, quote=True) + out[i][k:]
                        break

        # ── 다른 의견(영 제9조③④): 본문의 마지막에 표시. 시행문에는 싣지 않는다 ──
        out.extend(self._다른의견())

        # ── 결문 ──
        out.append(self._빈줄(12.0))
        out.extend(self._결문())

        out = [o for o in out if o]
        footer = ""
        if self.doc.get("page_number_format") == "total":
            # 중요 문서: 전체 쪽수-일련번호(영 제19조, 시행규칙 제18조제1호)
            rule = self.R.get("page_number", {})
            footer = B.total_page_footer(self.para_pr("CENTER", 100), self.char(rule.get("font", "맑은 고딕"), float(rule.get("pt", 10.0))),
                                         self.text_w, rule.get("total_sep", "-"))
        controls = B.section_controls(self.L.get("page", {}), page_number=True, outline=self.outline, footer=footer)
        out[0] = re.sub(r"(<hp:p\b[^>]*>)", lambda m: m.group(1) + controls, out[0], count=1)
        section = B.section_xml(out)
        prv = "\n".join(t for t in (re.sub(r"<[^>]+>", "", x.replace("<hp:nbSpace/>", " ")) for x in re.findall(r"<hp:t>(.*?)</hp:t>", section)) if t.strip())
        B.save(dst, self.header, section, self.images, html.unescape(prv)[:1000], self.DOCUMENT_LABEL)
        return dst

    # ── 두문 ──

    def _두문(self):
        out = []
        org = self.doc.get("org", "")

        # org 가운데 정렬 큰 글씨
        o = self._org_r
        cp = self.ch({"font": o.get("font"), "pt": float(o.get("pt")), "bold": False})
        pp = self.para_pr("CENTER", 100)
        out.append(self.p(pp, [(cp, org)]))
        out.append(self._빈줄(float(o.get("after_pt", 10.0))))

        # 수신  {to}
        to = self.doc.get("to", "")
        lbl = self._hl.get("labels", {}).get("to", "수신")
        gap = self._hl.get("label_gap", "  ")
        L = self._hl
        cp = self.ch({"font": L.get("font"), "pt": float(L.get("pt")), "bold": False})
        # 이름표 두 글자 + 빈칸 두 타만큼 내어써서, 길어서 넘어간 줄을 내용의 첫 글자에 맞춘다.
        hang = int(float(L.get("pt")) * X.PT) * 3
        pp = self.para_pr("JUSTIFY", int(L.get("line", 160)), indent=-hang)
        out.append(self.p(pp, [(cp, f"{lbl}{gap}{to}")]))

        # (경유)  {via} — 별지 제1호서식의 고정 이름표. 경유기관이 없으면 이름표만 두고 빈칸으로 둔다(행정업무운영 편람 '경유의 표시').
        via = self.doc.get("via", "")
        vlbl = self._hl.get("labels", {}).get("via", "(경유)")
        pp2 = self.para_pr("JUSTIFY", int(L.get("line", 160)), indent=-hang * 4 // 3)
        out.append(self.p(pp2, [(cp, f"{vlbl}{gap}{via}" if via else vlbl)]))

        # 제목  {title}
        title = self.doc.get("title", "")
        tlbl = self._hl.get("labels", {}).get("title", "제목")
        out.append(self.p(pp, [(cp, f"{tlbl}{gap}{C.bind_units(title)}")]))
        out.append(self._가로선())     # 별지 제1호서식: 두문 아래 가로선
        out.append(self._빈줄(6.0))   # 두문 → 본문 간격
        return out

    # ── 본문 ──

    def _body_segments(self, text, normal, font, pt, spacing=0, *, keep_tail=False):
        text = C.bind_units(text)
        parts = _BOLD.split(text)
        if len(parts) == 1:
            return [(normal, text)]
        bold = self.char(font, pt, spacing, bold=True)
        # 마지막 본문에 덧붙이는 "끝."은 일반 글자 속성을 사용한다.
        return [(bold if i % 2 else normal, part) for i, part in enumerate(parts)
                if part or (keep_tail and i == len(parts) - 1)]

    def _body_paragraph(self, pp, text, font, pt, spacing=0, bold=False):
        cp = self.char(font, pt, spacing, bold=bold)
        return self.p(pp, self._body_segments(text, cp, font, pt, spacing, keep_tail=True))

    def _본문(self):
        """body 블록을 렌더링. 금액 한글 병기 경고는 server.build_document가 _check_amount_needed로 낸다."""
        out = []
        table_indices = []
        numbering = self._body.get("numbering", ["1.", "가.", "1)", "가)", "(1)", "(가)", "①", "㉮"])
        counters = [0] * len(numbering)   # 각 번호 수준별 카운터
        indent = int(self._body.get("indent_per_level", 2))
        pt = float(self._body.get("pt", 15.0))
        char_w = int(pt * X.PT)             # 한 글자 폭(HWPUNIT)
        H = 2 * char_w                      # 항목 내어쓰기 거리(HWPUNIT): 한글 2자
        font = self._body.get("font", "휴먼명조")
        line = int(self._body.get("line", 160))

        def _번호(level):
            """level에 번호 부여 후 문자열 반환. 상위 레벨 등장 시 하위 카운터 리셋.
            numbering 패턴의 형태(숫자/한글/동그라미/괄호)를 읽어 카운터 순차값을 생성.
            한글 음절은 실제 Unicode 값을 사용한다."""
            if level < 0 or level >= len(counters):
                return ""
            for i in range(level + 1, len(counters)):
                counters[i] = 0
            counters[level] += 1
            c = counters[level]
            pat = numbering[level]
            return item_label(pat, c)

        def _왼쪽들여쓰기(level):
            """항목기호 시작 위치(공문서 작성 관행·행정업무규정 시행규칙 제2조): 첫째 항목은 왼쪽 기본선에서 바로,
            둘째 항목부터 상위 항목기호 위치에서 오른쪽으로 indent_per_level타(2타 = 한글 1자)씩."""
            if level <= 0:
                return 0
            return int(level * (indent / 2.0) * pt * X.PT)   # 2타 = 한글 1자 = pt×100 HWPUNIT

        single_top = not self.CIVIL_REPLY and sum(1 for b in (self.doc.get("body") or []) if b.get("type") == "l1") == 1

        levels = B.OUTLINE_LEVELS

        def _process(blocks):
            for i, b in enumerate(blocks):
                typ = b.get("type")
                if typ in levels:
                    lvl = levels[typ]
                    text = _strip_existing_number(b.get("text", ""))
                    numbered = lvl != 0 or not single_top
                    prefix = _번호(lvl) if numbered and not self.outline else ""
                    left = _왼쪽들여쓰기(lvl)
                    next_type = blocks[i + 1].get("type") if i + 1 < len(blocks) else None
                    # 번호가 있는 짧은 제목 다음의 하위 항목 또는 설명을 같은 쪽에 둔다.
                    short_heading = len(plain_body_text(text)) <= 35 and not text.rstrip().endswith((".", "?", "!"))
                    has_explanation = next_type in ("p", "plain", "lines", "table") or levels.get(next_type, -1) > lvl
                    keep = bool(b.get("body")) or (short_heading and has_explanation)
                    if prefix:
                        # 번호 뒤 탭 + 내어쓰기 H = 2C(한글 2자)로 둘째 줄을 항목 내용 첫 글자에 맞춤
                        # <hp:tab>은 <hp:t> 자식 요소로 raw 삽입(esc 시 &lt;로 깨짐)
                        prefix_no_space = prefix.rstrip()              # "1. " → "1."
                        num_width = int(pt * X.PT * (0.55 * sum(1 for ch in prefix_no_space if ord(ch) < 0x3000) + 1.0 * sum(1 for ch in prefix_no_space if ord(ch) >= 0x3000)))
                        tab_w = max(100, H - num_width)
                        tab_xml = f'<hp:tab width="{tab_w}" leader="0" type="1"/>'
                        prefix_xml = prefix_no_space + tab_xml
                        tab_id = self._tabs_pr([H])
                        pp = self.para_pr("JUSTIFY", line, indent=-H, left=left, keep=keep, tab_ids=[tab_id])
                    else:
                        prefix_xml = ""
                        native_level = lvl if self.outline and numbered else None
                        pp = self.para_pr("JUSTIFY", line, left=left if native_level is not None else 0,
                                          keep=keep, heading_level=native_level)
                    cp = self.char(font, pt)
                    segments = self._body_segments(text.lstrip(), cp, font, pt, keep_tail=True)
                    if prefix_xml and segments[0][0] != cp:
                        segments.insert(0, (cp, ""))
                    runs = []
                    for cid, part in segments:
                        runs.append(X.run_xml(cid, f"<hp:t>{prefix_xml}{C.esc(part)}</hp:t>"))
                        prefix_xml = ""
                    out.append(X.para_xml(pp, "".join(runs)))
                elif typ == "table":
                    table = self._표(b)
                    if table:
                        table_indices.append(len(out))
                        out.append(table)
                elif typ == "lines":
                    out.extend(self._줄们(b.get("lines", [])))
                elif typ == "note":
                    txt = b.get("text", "")
                    pp = self.para_pr("JUSTIFY", line)
                    out.append(self._body_paragraph(pp, f"* {txt}", font, pt))
                elif typ == "ref":
                    txt = b.get("text", "")
                    pp = self.para_pr("JUSTIFY", line)
                    out.append(self._body_paragraph(pp, f"※ {txt}", font, pt))
                elif typ == "caption":
                    cap = b.get("text", "")
                    pp = self.para_pr("CENTER", line)
                    out.append(self._body_paragraph(pp, f"< {cap} >", "맑은 고딕", min(13.0, pt), -2, bold=True))
                elif typ == "h":
                    txt = b.get("text", "")
                    pp = self.para_pr("JUSTIFY", line, keep=True)
                    out.append(self._body_paragraph(pp, txt, font, pt, bold=True))
                elif typ in ("p", "plain"):
                    txt = b.get("text", "")
                    pp = self.para_pr("JUSTIFY", line)
                    out.append(self._body_paragraph(pp, txt, font, pt))
                # 하위 body 재귀
                if "body" in b:
                    _process(b["body"])

        _process(self.doc.get("body", []))
        # 본문 중간의 표 간격은 유지하고, 마지막 표 바로 뒤에는 붙임이나 끝 표시를 둔다.
        for index in reversed(table_indices):
            if index < len(out) - 1:
                out.insert(index + 1, self._tiny_gap())
        return out

    def _표(self, block):
        """table 블록 렌더링 (Composer.table 재사용)."""
        rows = block.get("rows", [])
        if not rows:
            return ""
        return self.table(rows, plain_text=plain_body_text, cell_segments=self._body_segments, gap_after=False)

    def _줄们(self, lines):
        """lines 블록 렌더링: 각 줄을 별도 문단."""
        out = []
        pt = float(self._body.get("pt", 15.0))
        font = self._body.get("font", "휴먼명조")
        line = int(self._body.get("line", 160))
        pp = self.para_pr("JUSTIFY", line)
        for ln in lines:
            out.append(self._body_paragraph(pp, ln, font, pt))
        return out

    def _본문끝사항(self, body_out):
        """본문 마지막 요소가 table인지 확인. body_out이 비어있으면 False."""
        if not body_out:
            return False
        # 마지막 out 요소가 표 문단인지 확인 (간단한 휴리스틱: <hp:tbl 포함)
        last = body_out[-1]
        return "<hp:tbl" in last if isinstance(last, str) else False

    # ── 붙임 ──

    def _붙임(self, atts):
        """붙임 번호와 명칭의 시작 위치를 각각 맞추고 마지막 줄에 끝을 붙인다."""
        out = []
        label = self._att.get("label", "붙임")
        gap = self._att.get("label_gap", "  ")
        numbered_from = int(self._att.get("numbered_from", 2))
        first_num = max(1, numbered_from - 1)
        pt = float(self._body.get("pt", 15.0))
        char_w = int(pt * X.PT)
        font = self._body.get("font", "휴먼명조")
        line = int(self._body.get("line", 160))
        cp = self.char(font, pt)
        end_gap = self._end.get("gap", "  ")
        end_txt = self._end.get("text", "끝.")

        def _글자폭(t):
            return int(pt * X.PT * (0.5 * sum(1 for ch in t if ord(ch) < 0x3000) + 1.0 * sum(1 for ch in t if ord(ch) >= 0x3000)))

        if len(atts) == 1:
            # 탭 없음, 내어쓰기 −3char_w(붙임 라벨 2자 + 띄움 1자 = 3char_w 지점)
            pp = self.para_pr("JUSTIFY", line, indent=-3 * char_w, left=0)
            txt = f"{label}{gap}{atts[0]}{end_gap}{end_txt}"
            out.append(self.p(pp, [(cp, txt)]))
            끝표시_포함 = True
        else:
            label_text = f"{label}{gap}"
            number_x = _글자폭(label_text)
            last_num = numbered_from + len(atts) - 2
            number_space = max(2 * char_w, _글자폭(f"{last_num}. "))
            name_x = number_x + number_space
            first_pp = self.para_pr("JUSTIFY", line, indent=-name_x, tab_ids=[self._tabs_pr([name_x])])
            next_pp = self.para_pr("JUSTIFY", line, indent=-number_space, left=number_x,
                                   tab_ids=[self._tabs_pr([number_space])])
            for idx, attachment in enumerate(atts):
                num = f"{first_num if idx == 0 else numbered_from + idx - 1}."
                prefix = C.esc(label_text) if idx == 0 else ""
                tab = f'<hp:tab width="{number_space - _글자폭(num)}" leader="0" type="1"/>'
                tail = end_gap + end_txt if idx == len(atts) - 1 else ""
                out.append(X.para_xml(first_pp if idx == 0 else next_pp,
                                      X.run_xml(cp, f"<hp:t>{prefix}{num}{tab}{C.esc(attachment + tail)}</hp:t>")))
            끝표시_포함 = True
        return out, 끝표시_포함

    # ── 끝 표시 ──

    def _끝표시(self, body_ended_table, has_attachments):
        """끝 표시:
        - 본문이 table로 끝나고 붙임이 없으면: 표 아래 왼쪽 기본선에서 한 글자(2타) 띄운 "끝."
        - 그 외: 본문/붙임 마지막 글자에서 한 글자(2타) 띄운 "끝." (별도 문단)
        문서 전체에서 "끝."은 정확히 한 번."""
        gap = self._end.get("gap", "  ")
        txt = self._end.get("text", "끝.")
        pt = float(self._body.get("pt", 15.0))
        font = self._body.get("font", "휴먼명조")
        line = int(self._body.get("line", 160))
        cp = self.char(font, pt)

        if body_ended_table and not has_attachments:
            # 표 아래 왼쪽 기본선(왼쪽=0)에서 2타 띄운 "끝."
            pp = self.para_pr("JUSTIFY", line, left=0)
            return [self.p(pp, [(cp, f"{gap}{txt}")])]
        else:
            pp = self.para_pr("JUSTIFY", line)
            return [self.p(pp, [(cp, f"{gap}{txt}")])]

    # ── 다른 의견 ──

    def _다른의견(self):
        lines = opinion_lines(self.doc, self.R.get("opinions", {}))
        if not lines or self.CIVIL_REPLY:
            return []
        pt = float(self._body.get("pt", 15.0))
        font = self._body.get("font", "휴먼명조")
        pp = self.para_pr("JUSTIFY", int(self._body.get("line", 160)), left=int(pt * X.PT))
        cp = self.char(font, pt)
        return [self._빈줄(pt)] + [self.p(pp, [(cp, line)]) if line else self._빈줄(pt / 2) for line in lines]

    # ── 결문 ──

    def _결문(self):
        sender_paras = []
        sender = self.doc.get("sender", "")
        to = self.doc.get("to", "")
        recipients = self.doc.get("recipients") or []
        approval = self.doc.get("approval") or {}
        doc_no = self.doc.get("doc_no") or {}
        contact = self.doc.get("contact") or {}

        # 1. sender 가운데 정렬 큰 글씨
        # 실제 sender 규칙: _공통.json의 sender 키
        snd = self.R.get("sender", self._org_r)
        sender_pt = float(snd["pt"])
        before = int(snd.get("before_pt", 20.0) * X.PT)
        after = 0
        cp = self.ch({"font": snd.get("font"), "pt": sender_pt, "bold": False})
        pp = self.para_pr("CENTER", 100, prev=before, keep=True)
        mark = "" if self.CIVIL_REPLY else (self.doc.get("seal_omission") or "")
        if internal_without_sender(self.doc) and not self.CIVIL_REPLY:
            # 발신할 필요가 없는 내부결재문서: 발신 명의를 표시하지 않는다(영 제13조③)
            return [self._결문표(approval, doc_no, contact, "", 0)]
        acting = {} if self.CIVIL_REPLY else sender_acting(self.doc)
        if acting.get("title"):
            # 행정기관의 장의 권한대행·직무대리: 발신 명의와 표시, 그 아래 직위, 오른쪽에 성명(시행규칙 제10조)
            sender_xml, name_height = self._대행명의(pp, sender, sender_pt, mark, acting)
            sender_paras.append(sender_xml)
            below = int(float(self.R.get("seal_omission", {}).get("below_mm", 1.5)) * C.HU_MM)
            sender_height = before + name_height + below
        elif mark:
            sender = acting_sender_line(sender, acting)
            sender_xml, name_height = self._생략표시(pp, cp, sender, sender_pt, mark)
            sender_paras.append(sender_xml)
            # 상자 아랫변이 바로 아래 구분선에 붙지 않게 띄운다.
            sender_height = before + name_height + int(float(self.R.get("seal_omission", {}).get("below_mm", 1.5)) * C.HU_MM)
        else:
            # 발신 명의 글자가 바로 아래 수신자란이나 구분선에 닿지 않게 규칙의 after_pt만큼 띄운다.
            after = int(snd.get("after_pt", 10.0) * X.PT)
            pp = self.para_pr("CENTER", 100, prev=before, nxt=after, keep=True)
            sender_paras.append(self.p(pp, [(cp, acting_sender_line(sender, acting))]))
            sender_height = before + int(sender_pt * X.PT) + after

        # 2. to가 "수신자 참조"면 수신자란
        if to == "수신자 참조":
            lbl = self._rec.get("label", "수신자")
            g = self._rec.get("label_gap", "  ")
            sep = self._rec.get("sep", ", ")
            txt = f"{lbl}{g}{sep.join(recipients)}"
            pt = float(self._body.get("pt", 15.0))
            font = self._body.get("font", "휴먼명조")
            line = int(self._body.get("line", 160))
            pp2 = self.para_pr("JUSTIFY", line, keep=True)
            sender_paras.append(self.p(pp2, [(self.char(font, pt), txt)]))
            cell_width = int(self.text_w - X.TEXT_PAD)
            widths = C.WIDTHS.get(font) or C.WIDTHS["바탕"]
            line_count = sum(
                max(1, len(C.F.wrap(part, pt, 0, cell_width, cell_width, w=widths)))
                for part in txt.splitlines()
            )
            # 수신자란이 있으면 문단 모양의 default 분기에서도 두 문단이 들어갈 높이를 확보한다.
            sender_height += (before + after) * (C.PARA_DEFAULT_MARGIN_SCALE - 1)
            sender_height += line_count * int(pt * X.PT * line / 100)

        return [self._결문표(approval, doc_no, contact, "".join(sender_paras), sender_height)]

    def _생략표시(self, pp, cp, sender, sender_pt, mark):
        """발신 명의 오른쪽의 관인생략·서명생략 표시(시행규칙 제11조④, 별표 1: 가로 3㎝·세로 1㎝ 테두리 상자).
        발신 명의는 가운데에 그대로 두고, 같은 줄 오른쪽 칸에 상자를 놓는다. 값은 rules_official의 seal_omission."""
        rule = self.R.get("seal_omission", {})
        box_w = int(float(rule.get("width_mm", 30)) * C.HU_MM)
        box_h = int(float(rule.get("height_mm", 10)) * C.HU_MM)
        gap = int(float(rule.get("gap_mm", 3)) * C.HU_MM)
        W = int(self.text_w - X.TEXT_PAD)
        none = self.border_sides(())
        box = self.border_sides(X.SIDES, width=rule.get("border", "0.12 mm"))
        mark_cp = self.char(rule.get("font", "맑은 고딕"), float(rule.get("pt", 11.0)))
        widths = C.WIDTHS.get(self.R.get("sender", {}).get("font")) or C.WIDTHS["바탕"]
        name_w = C.F.width(sender, sender_pt, 0, 100, widths)
        side = box_w + gap
        # 명의가 길어 양쪽에 상자 폭을 둘 수 없으면 왼쪽 빈 칸을 없애고 남는 폭 가운데에 명의를 둔다.
        left = side if name_w <= W - 2 * side else 0
        height = max(box_h, int(sender_pt * X.PT * 1.2))
        center = self.para_pr("CENTER", 100)
        cols = [(left, "", none, cp)] if left else []
        cols += [(W - left - side, sender, none, cp), (gap, "", none, cp), (box_w, mark, box, mark_cp)]
        cells = "".join(self.cell(i, 0, w, height, self.p(center, [(c, text)]), bf, margin=X.NO_MARGIN)
                        for i, (w, text, bf, c) in enumerate(cols))
        from .compose import _rid
        tbl = X.tbl_xml(_rid(), none, 1, len(cols), W, height, f"<hp:tr>{cells}</hp:tr>",
                        page_break="NONE", in_margin=X.NO_MARGIN)
        return X.para_xml(pp, X.run_xml(cp, f"{tbl}<hp:t/>")), height

    def _대행명의(self, pp, sender, sender_pt, mark, acting):
        """권한대행·직무대리의 발신 명의(시행규칙 제10조 예시): 첫 줄 "{발신 명의} 권한대행|직무대리", 둘째 줄에 대행하는
        사람의 직위를 첫 줄 폭에 고르게 펴고, 두 줄의 오른쪽에 성명을 둔다. 관인생략·서명생략 상자는 그 오른쪽 끝(제11조④)."""
        rule = self.R.get("sender_acting", {})
        seal = self.R.get("seal_omission", {})
        font = self.R.get("sender", {}).get("font")
        widths = C.WIDTHS.get(font) or C.WIDTHS["바탕"]
        W = int(self.text_w - X.TEXT_PAD)
        gap = int(float(rule.get("gap_mm", 5)) * C.HU_MM)
        side = int(float(seal.get("width_mm", 30)) * C.HU_MM) + int(float(seal.get("gap_mm", 3)) * C.HU_MM) if mark else 0
        first = f"{sender} {acting['type']}"
        name = acting.get("name") or ""
        blank = float(rule.get("blank_name_chars", 3)) * sender_pt * X.PT      # 성명을 비우면 서명 자리만 둔다
        slack = int(float(rule.get("slack_mm", 1)) * C.HU_MM)                  # 폭 계산 오차로 줄이 넘어가지 않게

        def measure(ratio):
            block = int(max(C.F.width(first, sender_pt, 0, ratio, widths), C.F.width(acting["title"], sender_pt, 0, ratio, widths))) + slack
            signer = int(C.F.width(name, sender_pt, 0, ratio, widths)) + slack if name else int(blank)
            return block, signer

        room = W - side
        ratio = 100
        block_w, name_w = measure(ratio)
        while block_w + gap + name_w > room and ratio > int(rule.get("min_ratio", 60)):
            # 명의가 길어 한 줄에 안 들어가면 줄을 나누는 대신 장평을 줄인다.
            ratio = max(int(rule.get("min_ratio", 60)), ratio - 5)
            block_w, name_w = measure(ratio)
        if block_w + gap + name_w > room:
            # 가장 좁은 장평으로도 넘치면 남는 폭을 나눠 쓴다(칸 폭은 늘 0보다 크다).
            name_w = min(name_w, (room - gap) // 2)
            block_w = room - gap - name_w
        group = block_w + gap + name_w
        left = side if group <= W - 2 * side else 0          # 상자가 있어도 명의는 본문 폭 가운데
        pad = max(0, (W - left - side - group) // 2)
        cp = self.char(font, sender_pt, ratio=ratio)
        none = self.border_sides(())
        line = int(rule.get("line", 130))
        height = 2 * int(sender_pt * X.PT * line / 100)
        spread, center = self.para_pr("DISTRIBUTE", line), self.para_pr("CENTER", 100)
        text = lambda para, value: self.p(para, [(cp, value)])
        from .compose import _rid
        cols = []
        if left + pad:
            cols.append((left + pad, text(center, "")))
        cols += [(block_w, text(spread, first) + text(spread, acting["title"])), (gap, text(center, "")), (name_w, text(center, name))]
        rest = W - left - pad - group - side
        if not mark and rest:
            cols.append((rest, text(center, "")))
        if mark:
            # 상자는 별표 1의 크기(가로 3㎝·세로 1㎝) 그대로: 두 줄 높이의 칸 안에 작은 표로 넣는다.
            box_w = int(float(seal.get("width_mm", 30)) * C.HU_MM)
            box_h = int(float(seal.get("height_mm", 10)) * C.HU_MM)
            height = max(height, box_h)
            mark_cp = self.char(seal.get("font", "맑은 고딕"), float(seal.get("pt", 11.0)))
            box_bf = self.border_sides(X.SIDES, width=seal.get("border", "0.12 mm"))
            box_cell = self.cell(0, 0, box_w, box_h, self.p(center, [(mark_cp, mark)]), box_bf, margin=X.NO_MARGIN)
            box = X.tbl_xml(_rid(), box_bf, 1, 1, box_w, box_h, f"<hp:tr>{box_cell}</hp:tr>", page_break="NONE", in_margin=X.NO_MARGIN)
            cols += [(rest + side - box_w, text(center, "")), (box_w, X.para_xml(center, X.run_xml(mark_cp, f"{box}<hp:t/>")))]
        cells = "".join(self.cell(i, 0, w, height, paras, none, margin=X.NO_MARGIN) for i, (w, paras) in enumerate(cols))
        tbl = X.tbl_xml(_rid(), none, 1, len(cols), W, height, f"<hp:tr>{cells}</hp:tr>",
                        page_break="NONE", in_margin=X.NO_MARGIN)
        return X.para_xml(pp, X.run_xml(cp, f"{tbl}<hp:t/>")), height

    def _가로선(self, width="0.12 mm", height=80):
        """가로선 한 줄(아래 변만 있는 1칸 표). 별지 제1호서식의 두문 아래·결문 아래 선."""
        bf = self.border_sides(("bottom",), width=width)
        W = int(self.text_w - X.TEXT_PAD)
        cell = self.cell(0, 0, W, height, self.p(self.para_pr("LEFT", 100), [(self.char("바탕", 2.0), "")]), bf, margin=X.NO_MARGIN)
        return self._표블록([cell], 1, 1, W, height, bf)

    def _결문표(self, approval, doc_no, contact, sender_paras, sender_height):
        """별지 제1호서식 결문: 발신명의 → 회색 구분선 → 기안자·검토자·결재권자(직위·서명) 한 줄 → 협조자 → 시행 | 접수 → 우 주소 / 홈페이지 →
        전화번호 팩스번호 / 전자우편 / 공개 구분 → 아래 가로선. 격자 없이 줄글(칸 선 없음), 값은 rules_official."""
        fl, ap = self._foot, self._appr
        cp = self.char(fl.get("font", "맑은 고딕"), float(fl.get("pt", 11.0)))
        cpa = self.char(ap.get("font", "맑은 고딕"), float(ap.get("pt", 11.0)))
        none = self.border_sides(())                                   # 선 없음
        bottom = self.border_sides(("bottom",), width="0.12 mm")      # 마지막 줄 아래 가로선
        W = int(self.text_w - X.TEXT_PAD)
        def para(text, cpx=cp, align="LEFT"):
            return self.p(self.para_pr(align, 130), [(cpx, text)])
        drafter = approval.get("drafter", {}); reviewers = approval.get("reviewers", []); approver = approval.get("approver", {})
        opinion = ap.get("opinion_text", "(의견 있음)")
        titles = [f"{drafter.get('mark', '')}{drafter.get('title', '')}"] + \
                 [f"{r.get('title', '')}{opinion if r.get('opinion') else ''}" for r in reviewers] + [approver.get("title", "")]
        if self.CIVIL_REPLY:
            titles[0] = titles[0] or "기안자"
            titles[-1] = titles[-1] or "결재권자"
            if not reviewers:
                titles.insert(1, "검토자")
        # 검토를 생략한 검토자의 서명란에는 출장 등 사유를 적는다(영 제9조①, 시행규칙 제6조④)
        names = [drafter.get("name", "") or ""] + [reviewer_sign(r) for r in reviewers] + [approver.get("name", "") or ""]
        if self.CIVIL_REPLY and not reviewers:
            names.insert(1, "")
        # 전결·대결 표시와 서명 날짜(시행규칙 제7조①~④): 결재한 사람의 서명란 위 줄에 적는다.
        marks = [""] * (len(titles) - 1) + [approval_mark(approver)]
        absent = approval.get("absent_approver") or {}
        if absent.get("title"):
            # 위임전결 사항을 대결: 전결권자 서명란에는 "전결"만, 대결한 사람 서명란에 "대결"과 서명(제7조③)
            titles.insert(-1, absent["title"]); names.insert(-1, ""); marks.insert(-1, ap.get("decision_values", ["전결"])[0])
        k = len(titles)
        approval_pt = float(ap.get("pt", 11.0))
        font_widths = C.WIDTHS.get(ap.get("font", "맑은 고딕")) or C.WIDTHS["바탕"]
        labels = [f"{t}  {n}".strip() for t, n in zip(titles, names)]
        # 발의자·보고자 표시(★·⊙)는 한글 한 글자 폭으로 찍히는데 폭 표에는 문장부호 폭으로 잡혀 있어 그 차이를 더한다.
        wide = lambda text, ratio: sum(text.count(ch) for ch in "★⊙◉") * approval_pt * X.PT * 0.65 * ratio / 100
        need = lambda ratio: [max(C.F.width(text, approval_pt, 0, ratio, font_widths) + wide(text, ratio) for text in pair)
                              + 2 * X.CELL_MARGIN for pair in zip(labels, marks)]
        needs = need(100)
        cpr = cpa
        if any(marks) and sum(needs) > W:
            # 전결·대결 칸이 더해져 한 줄에 다 못 들어가면 줄을 나누는 대신 장평을 줄인다(직위와 표시가 어긋나지 않게).
            text_w = sum(needs) - 2 * X.CELL_MARGIN * k
            ratio = max(int(ap.get("min_ratio", 70)), int(97 * (W - 2 * X.CELL_MARGIN * k) / text_w))
            cpr = self.char(ap.get("font", "맑은 고딕"), approval_pt, ratio=ratio)
            needs = need(ratio)
        if sum(needs) <= W:
            widths = [int(need + (W - sum(needs)) / k) for need in needs]
        else:
            widths = [int(W * need / sum(needs)) for need in needs]
        widths[-1] += W - sum(widths)
        h1 = int(float(fl.get("pt", 11.0)) * X.PT * 1.5) + 200
        # 발신명의·수신자 참조까지 같은 표에 넣어 쪽 경계에서 결문과 분리되지 않게 한다.
        rows, H, r = [], 0, 0
        if sender_paras:
            rows.append(self.cell(0, 0, W, sender_height, sender_paras, none, colspan=k, margin=X.NO_MARGIN))
            H, r = sender_height, 1
        # 회색 구분선(서식의 굵은 회색 띠)
        bar_h = int(2.2 * C.HU_MM)
        rows.append(self.cell(0, r, W, bar_h, self.p(self.para_pr("LEFT", 100), [(self.char("바탕", 2.0), "")]), self.border_sides((), fill="#BFBFBF"), colspan=k, margin=X.NO_MARGIN)); H += bar_h; r += 1
        # 기안자·검토자·결재권자: 직위 (서명은 성명이 있으면 뒤에)
        if any(marks):
            h2 = 2 * h1 - 200
            rows.append("".join(self.cell(i, r, width, h2, para(mark, cpr) + para(label, cpr), none)
                                for i, (width, label, mark) in enumerate(zip(widths, labels, marks)))); H += h2; r += 1
        else:
            rows.append("".join(self.cell(i, r, width, h1, para(label, cpa), none) for i, (width, label) in enumerate(zip(widths, labels)))); H += h1; r += 1
        coords = approval.get("coordinators", [])
        coord_titles = [f"{c.get('title', '')}{opinion}" if c.get("opinion") and c.get("title") and not self.CIVIL_REPLY else c.get("title", "") for c in coords]
        if self.CIVIL_REPLY:
            coord_titles = [title.strip() for title in coord_titles if title and title.strip()]
        txt = f"{ap.get('coordinator_label', '협조자')}{ap.get('label_gap', '  ')}{' / '.join(coord_titles)}" if coord_titles else ap.get("coordinator_label", "협조자")
        rows.append(self.cell(0, r, W, h1, para(txt, cpa), none, colspan=k)); H += h1; r += 1
        if self.CIVIL_REPLY:
            issue, recv, addr, staff, cnt = civil_reply_footer(doc_no, contact, fl)
        else:
            issue = f"{fl.get('issue', '시행')}  {doc_no.get('issue', '')} ({_정규화날짜(doc_no.get('issue_date', ''))})"
            recv = f"{fl.get('receive', '접수')}  {doc_no['receive']} ({_정규화날짜(doc_no.get('receive_date', ''))})" if doc_no.get("receive") else ""
            addr = f"{fl.get('zip', '우')} {contact.get('zip', '')}  {contact.get('address', '')}{fl.get('sep', '  /  ')}{contact.get('homepage', '')}"
            cnt = (f"{fl.get('phone', '전화번호')} {contact.get('phone', '')}  {fl.get('fax', '팩스번호')} {contact.get('fax', '')}"
                   f"{fl.get('sep', '  /  ')}{contact.get('email', '')}{fl.get('sep', '  /  ')}{contact.get('disclosure', '')}")
        if recv:
            split = min(k - 1, (k + 1) // 2) if self.CIVIL_REPLY else k // 2
            issue_width = sum(widths[:split])
            rows.append(self.cell(0, r, issue_width, h1, para(issue), none, colspan=split)
                        + self.cell(split, r, W - issue_width, h1, para(recv), none, colspan=k - split))
        else:
            rows.append(self.cell(0, r, W, h1, para(issue), none, colspan=k))
        H += h1; r += 1
        rows.append(self.cell(0, r, W, h1, para(addr), none, colspan=k)); H += h1; r += 1
        if self.CIVIL_REPLY:
            rows.append(self.cell(0, r, W, h1, para(staff), none, colspan=k))
            H += h1
            r += 1
        rows.append(self.cell(0, r, W, h1, para(cnt), bottom, colspan=k)); H += h1; r += 1
        return self._표블록(rows, r, k, W, H, none, page_break="NONE")

    def _표블록(self, rows, nrow, ncol, W, H, bf, page_break="CELL"):
        """결문 표는 글자처럼 취급하고 표 높이를 줄 높이에 반영한다."""
        from .compose import _rid
        inline = int(page_break == "NONE")
        tbl = X.tbl_xml(_rid(), bf, nrow, ncol, int(W), int(H),
                        "".join(f"<hp:tr>{r}</hp:tr>" for r in rows),
                        page_break=page_break, treat_as_char=inline,
                        in_margin=X.TBL_MARGIN, affect_line_spacing=inline)
        return X.para_xml(self.para_pr("CENTER", 100, nxt=0), X.run_xml(self.char("맑은 고딕", 11.0), f"{tbl}<hp:t/>"))

    def _빈줄(self, pt):
        """고정 pt 간격 빈 문단."""
        return self.p(self.para_pr("JUSTIFY", 100), [(self.char("바탕", pt), "")])


def _정규화날짜(s):
    """YYYY-MM-DD / YYYY.MM.DD → YYYY. MM. DD. 이미 온점 형식이면 그대로."""
    if not s:
        return ""
    s = s.strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return f"{m.group(1)}. {int(m.group(2))}. {int(m.group(3))}."
    m = re.match(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})$", s)
    if m:
        return f"{m.group(1)}. {int(m.group(2))}. {int(m.group(3))}."
    return s


def blank_below_body(doc):
    """본문이 표로 끝나고 그 표가 중간까지만 작성됐으면, 마지막으로 작성된 칸의 다음 칸에 "이하 빈칸"을 넣은
    body 사본을 돌려준다(시행규칙 제4조⑤2호 — 이때 "끝" 표시는 하지 않는다). 해당 없으면 None.
    붙임이 있으면 끝 표시는 붙임 뒤에 오므로 해당 없음. 칸 순서는 format_check의 점검과 같이 행 → 열.
    자동으로 넣는 것은 마지막으로 작성된 행 아래에 통째로 빈 행이 남은 경우다. 빈 행 없이 마지막 행의 뒤쪽 칸만
    빈 경우(비고 칸 등)는 적을 내용이 없는 칸인지 알 수 없으므로 표 블록에 blank_below=True일 때만 넣는다.
    blank_below=False면 손대지 않는다. 원고에 이미 적힌 "이하 빈칸"은 지우고 규정 위치 한 곳에만 다시 적는다."""
    text = (_common().get("end_mark") or {}).get("blank_below", "이하 빈칸")
    if doc.get("attachments"):
        return None
    body = copy.deepcopy(doc.get("body") or [])
    block, blocks = None, body
    while blocks:                       # 마지막 블록(하위 body가 있으면 그 안의 마지막)
        block = blocks[-1]
        blocks = block.get("body") if isinstance(block, dict) else None
    if not isinstance(block, dict) or block.get("type") != "table" or block.get("blank_below") is False:
        return None
    rows = block.get("rows") or []
    if not rows or not all(isinstance(row, list) for row in rows):
        return None
    ncol = max(len(row) for row in rows)
    if not ncol:
        return None
    for row in rows:
        row.extend([""] * (ncol - len(row)))
    cells = [(r, c) for r in range(len(rows)) for c in range(ncol)]
    value = lambda pos: str(rows[pos[0]][pos[1]] if rows[pos[0]][pos[1]] is not None else "").strip()
    marked = [pos for pos in cells if value(pos) == text]
    for r, c in marked:
        rows[r][c] = ""
    written = [i for i, pos in enumerate(cells) if value(pos)]
    if not written or written[-1] == len(cells) - 1:
        return None
    empty_row_left = cells[written[-1]][0] < len(rows) - 1
    if not (empty_row_left or marked or block.get("blank_below") is True):
        return None
    r, c = cells[written[-1] + 1]
    rows[r][c] = text
    return body


def internal_without_sender(doc):
    """수신란이 "내부결재"(시행규칙 제4조②2호가목)이고 sender를 비운 문서 — 발신 명의를 표시하지 않는다(영 제13조③)."""
    return str(doc.get("to") or "").strip() == "내부결재" and not str(doc.get("sender") or "").strip()


def reviewer_sign(reviewer):
    """검토자 서명란: 성명, 검토를 생략했으면 그 사유("출장" 등 — 영 제9조①)."""
    name = str(reviewer.get("name") or "")
    return name if name.strip() else str(reviewer.get("absent_reason") or "").strip() or name


def opinion_lines(doc, rule=None):
    """본문의 마지막에 적는 다른 의견 줄(영 제9조③④, 편람 '다른 의견의 표시' 예시): 의견마다 머리 줄, "1. 의견 내용",
    "2. 의견을 낸 사람의 소속·직위·성명". 시행문(as_dispatch)에는 그 내용을 표시하지 않으므로 빈 목록."""
    rule = rule if rule is not None else _common().get("opinions", {})
    opinions = doc.get("opinions") or []
    if not opinions or doc.get("as_dispatch") is True:
        return []
    lines = []
    for opinion in opinions:
        if lines:
            lines.append("")
        lines += [rule.get("heading", "(본문내용에 대한 의견 있음)"), f"1. {opinion['text'].strip()}", f"2. {opinion['by'].strip()}"]
    return lines


def sender_acting(doc):
    """발신 명의의 권한대행·직무대리 표시 입력({type, title, name}). 없으면 빈 dict."""
    acting = doc.get("sender_acting")
    if not isinstance(acting, dict) or not str(acting.get("type") or "").strip():
        return {}
    return {key: str(acting.get(key) or "").strip() for key in ("type", "title", "name")}


def acting_sender_line(sender, acting):
    """보조기관·보좌기관의 직무를 대리하는 사람의 발신 명의 한 줄: 서명(성명) 앞에 "직무대리"(시행규칙 제11조③).
    예: "정보공개과장 직무대리 ○○○". 표시가 없으면 발신 명의 그대로."""
    if not acting:
        return sender
    return " ".join(filter(None, (sender, acting["type"], acting.get("name"))))


def approval_mark(approver):
    """결재권자 서명란 위 줄: "전결"|"대결" 표시와 서명 날짜(시행규칙 제7조①②③). 둘 다 없으면 빈 문자열."""
    approver = approver or {}
    return "  ".join(filter(None, (str(approver.get("decision") or "").strip(), _정규화날짜(str(approver.get("date") or "")))))


def civil_reply_footer(doc_no, contact, labels=None):
    labels = labels or {}
    sep = labels.get("sep", "  /  ")

    def value(fields, key):
        return str(fields.get(key) or "").strip()

    def join(*parts, gap="  "):
        return gap.join(filter(None, parts))

    def number(key, label):
        date = _정규화날짜(value(doc_no, f"{key}_date"))
        details = join(value(doc_no, key), f"({date})" if date else "", gap=" ")
        return join(labels.get(key, label), details)

    address = join(join(labels.get("zip", "우"), value(contact, "zip"), gap=" "),
                   value(contact, "address"))
    address = join(address, value(contact, "homepage"), gap=sep)
    staff = join("담당 부서", value(contact, "dept"), "담당자", value(contact, "name"))
    phone = join(labels.get("phone", "전화번호"), value(contact, "phone"), gap=" ")
    fax = join(labels.get("fax", "팩스번호"), value(contact, "fax"), gap=" ")
    contacts = join(join(phone, fax), value(contact, "email"), value(contact, "disclosure"), gap=sep)
    issue = number("issue", "시행")
    receive = number("receive", "접수")
    if issue != labels.get("issue", "시행") and receive == labels.get("receive", "접수"):
        receive = ""
    return issue, receive, address, staff, contacts


def _check_amount_needed(text):
    """금액 표기 점검: 금\\d 또는 \\d{1,3}(,\\d{3})+원 형태 뒤에 (금…원) 한글 병기가 없으면 True.
    제2조②: 금액에는 한글 병기를 붙여야 함."""
    if not text:
        return False
    # 패턴: 금\d 또는 \d{1,3}(,\d{3})+원
    amt_re = re.compile(r"금\d|\d{1,3}(?:,\d{3})+원")
    m = amt_re.search(text)
    if not m:
        return False
    # 이미 (금…원) 형태가 뒤에 있는지 확인
    # 예: "금5,000,000원(금오백만원)" → 병기 있음 → False
    korean_re = re.compile(r"\(금[^\)]+원\)")
    if korean_re.search(text):
        return False
    return True


def compose(org, doc, dst, logo_path=None):
    c = OfficialComposer(org, doc, logo_path=logo_path)
    c.build(dst)
    return c


_DRAFT_BLANK = "○○○"
_EVIDENCE_BLANKS = ("", _DRAFT_BLANK)
_EVIDENCE_LABELS = {
    "source": "출처",
    "as_of": "기준일",
    "status": "전달된 확인 범위",
    "reviewer": "확인 담당자",
    "question": "담당자 확인 질문",
}


def _basis_blocks(blocks):
    for block in blocks:
        if block.get("role") == "basis":
            yield block
        yield from _basis_blocks(block.get("body") or [])


def _with_draft_footer(doc):
    """확인란이 있는 기안의 결재·연락 칸에만 자리표시를 넣는다."""
    def with_blanks(fields, *keys):
        fields = dict(fields or {})
        for key in keys:
            if not str(fields.get(key) or "").strip():
                fields[key] = _DRAFT_BLANK
        return fields

    approval = dict(doc.get("approval") or {})
    for role in ("drafter", "approver"):
        approval[role] = with_blanks(approval.get(role), "name")
    reviewers = approval.get("reviewers") or [{"title": "검토자"}]
    approval["reviewers"] = [with_blanks(person, "name") for person in reviewers]
    return {
        **with_blanks(doc, "sender"),
        "approval": approval,
        "doc_no": with_blanks(doc.get("doc_no"), "issue"),
        "contact": with_blanks(doc.get("contact"), "dept", "name", "zip", "phone", "fax"),
    }


def _review_basis(doc, label):
    basis = list(_basis_blocks(doc.get("body") or []))
    if not any("evidence" in block for block in basis):
        return []
    if label is not None:
        # 서버가 같은 함수에 다른 공문형 서식의 표시 이름도 전달한다.
        kinds = {kind for kind, form in letter_forms.current().items() if form["label"] == label}
        if kinds and "civil_reply" not in kinds:
            return []
        if len(kinds) > 1:
            raise ValueError("민원 회신과 다른 서식의 이름이 같아 내부 근거 확인란을 구분할 수 없습니다.")
    return basis


def _evidence_fields(block, index):
    evidence = block.get("evidence")
    if evidence is None:
        evidence = {}
    if not isinstance(evidence, dict):
        raise ValueError(f"근거 {index}의 evidence는 객체여야 합니다.")

    fields = {}
    for key in ("citation", *_EVIDENCE_LABELS):
        text = evidence.get(key)
        if text is not None and not isinstance(text, str):
            raise ValueError(f"근거 {index}의 evidence.{key}는 문자열이어야 합니다.")
        fields[key] = (text or "").strip()
    if not fields["citation"]:
        fields["citation"] = plain_body_text(block.get("text") or "").strip()
    return fields


def _evidence_action(fields):
    """담당자 질문이 없을 때 내부 확인란에 덧붙일 대조 방법."""
    if fields["question"] not in _EVIDENCE_BLANKS:
        return ""
    if all(fields[key] in _EVIDENCE_BLANKS for key in ("source", "as_of", "status")):
        return ""

    when = "적힌 기준일에"
    if fields["as_of"] in _EVIDENCE_BLANKS:
        when = "적용 기준일을 확인한 뒤 그날"
    status = fields["status"]
    if "편람" in status:
        return (f"{when} 적용되는 편람의 판과 쪽·행을 찾아 인용 문구를 대조하세요. "
                "법령도 인용했다면 그날 시행 중인 조문을 원문에서 확인하세요.")
    if status == "본문 확인" or any(term in status for term in ("기준일 본문 확인", "법령", "조문")):
        return f"{when} 시행 중인 법령 원문에서 인용한 조·항과 회신 문구를 대조하세요."
    return f"{when} 적용되는 자료 원문에서 인용 위치(조·항이나 쪽·행)를 찾아 회신 문구와 대조하세요."


class CivilReplyComposer(OfficialComposer):
    DOCUMENT_LABEL = "민원 회신문"
    CIVIL_REPLY = True

    def __init__(self, org, doc, logo_path=None, *, label=None):
        self.review_basis = _review_basis(doc, label)
        if label is not None:
            self.DOCUMENT_LABEL = label
        super().__init__(org, _with_draft_footer(doc) if self.review_basis else doc, logo_path)

    def _결문(self):
        closing = super()._결문()
        if not self.review_basis:
            return closing

        font = self._body["font"]
        pt = self._foot["pt"]
        heading = self.char(font, self._body["pt"], bold=True)
        label = self.char(font, pt, bold=True)
        value = self.char(font, pt)
        line = self._body["line"]
        keep = self.para_pr("LEFT", line, keep=True)
        detail = self.para_pr("LEFT", line)
        title = X.run_xml(heading, "<hp:t>근거 확인란 (내부 검토용)</hp:t>")
        closing.append(X.para_xml(keep, title, page_break=1))
        for index, block in enumerate(self.review_basis, 1):
            fields = _evidence_fields(block, index)
            citation = fields["citation"] or _DRAFT_BLANK
            closing.append(self.p(keep, [(label, f"근거 {index}  {citation}")]))
            for key, name in _EVIDENCE_LABELS.items():
                closing.append(self.p(detail, [(label, name + "  "), (value, fields[key] or _DRAFT_BLANK)]))
            if fields["source"] in _EVIDENCE_BLANKS:
                closing.append(self.p(detail, [(label, "출처 미입력 · 재확인 필요")]))
            action = _evidence_action(fields)
            if action:
                closing.append(self.p(detail, [(label, "확인할 일  "), (value, action)]))
        return closing


def compose_civil_reply(org, doc, dst, logo_path=None, label=None):
    composer = CivilReplyComposer(org, doc, logo_path=logo_path, label=label)
    composer.build(dst)
    return composer
