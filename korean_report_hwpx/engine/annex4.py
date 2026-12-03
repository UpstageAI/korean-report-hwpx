"""행정업무의 운영 및 혁신에 관한 규정 시행규칙 별표 4의 일반 서식 모양."""

import re

from . import blank as B
from . import compose as C
from . import xml as X

DOC_TYPE = "annex4"
LABEL = "법정 서식(별표 4)"
PAGE_WARNING = "쪽 표시는 pages 배열 기준입니다. 편집 후 각 묶음이 한 쪽에 들어가는지 확인하세요."


def _hu(mm):
    return round(mm * 7200 / 25.4)


def load_rules():
    return {
        "page": {
            "width": _hu(210), "height": _hu(297),
            # 별표 4 제2호(용지 여백): 상·좌·우 20 mm, 하 10 mm.
            "top": _hu(20), "left": _hu(20), "right": _hu(20), "bottom": _hu(10),
            "header": 0, "footer": 0, "gutter": 0,
        },
        # 별표 4 제8호(글자): 서식 명칭 16 pt, 기본 10 pt, 괄호 안 9 pt.
        "title": {"font": "견고딕", "pt": 16, "bold": True},
        "body": {"font": "돋움", "pt": 10},
        "parenthetical_pt": 9,
        # 별표 4 제8호에 장평·자간 수치가 없어 엔진에서 97%, -7%를 적용한다.
        "ratio": 97, "spacing": -7,
        # 별표 4 제7호(칸): 한 칸의 높이는 8.5 mm가 원칙이다.
        "table": {"row_mm": 8.5, "gap_mm": 1, "line_mm": 0.12, "inner_color": "#808080",
                  "outer_color": "#000000", "header_fill": "#D9D9D9"},
    }


def validate(structure):
    title = structure.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("별표 4 서식의 title에 서식 명칭을 입력하세요.")
    if structure.keys() - {"title", "pages"}:
        raise ValueError("별표 4 서식 구조에는 title과 pages를 사용하세요.")
    pages = structure.get("pages")
    if not isinstance(pages, list) or not pages or len(pages) > 500:
        raise ValueError("pages는 1~500개의 쪽 객체 배열이어야 합니다.")
    for page in pages:
        if not isinstance(page, dict) or page.keys() != {"body"} or not isinstance(page["body"], list):
            raise ValueError("각 pages 항목은 body 블록 배열을 가진 객체여야 합니다.")
        for block in page["body"]:
            if not isinstance(block, dict):
                raise ValueError("body 항목은 p 또는 table 블록 객체여야 합니다.")
            if block.get("type") == "p" and block.keys() == {"type", "text"} and isinstance(block["text"], str):
                continue
            if block.get("type") == "table" and not block.keys() - {"type", "rows", "head"}:
                rows = block.get("rows")
                if (isinstance(rows, list) and rows and isinstance(rows[0], list) and rows[0]
                        and all(isinstance(row, list) and len(row) == len(rows[0])
                                and all(isinstance(cell, str) for cell in row) for row in rows)
                        and type(block.get("head", False)) is bool):
                    continue
                raise ValueError("table.rows는 열 수가 같은 문자열 배열의 배열이며 head는 불리언입니다.")
            raise ValueError("별표 4 본문은 p(text)와 table(rows, head 선택) 블록을 지원합니다.")


class Annex4Composer(C.Composer):
    PRESS_SPACING = False

    def load(self, org):
        rules = load_rules()
        return rules, {"page": rules["page"]}

    def _form_char(self, role="body", pt=None):
        spec = self.R[role]
        return self.char(spec["font"], spec["pt"] if pt is None else pt,
                         spacing=self.R["spacing"], ratio=self.R["ratio"], bold=spec.get("bold", False))

    def _body_paragraph(self, text, align="LEFT"):
        segments = [
            (self._form_char(pt=self.R["parenthetical_pt"] if i % 2 else None), part)
            for i, part in enumerate(re.split(r"(\([^()]*\))", text)) if part
        ]
        return self.p(self.para_pr(align, 100), segments or [(self._form_char(), "")])

    def table(self, rows, head=None, *, gap_after=False):
        spec = self.R["table"]
        width = self.text_w - X.TEXT_PAD
        ncol = len(rows[0])
        row_height = _hu(spec["row_mm"])
        line_width = f'{spec["line_mm"]} mm'
        inner = (line_width, spec["inner_color"])
        outer = (line_width, spec["outer_color"])
        cells = []
        for ri, row in enumerate(rows):
            headings = head and ri == 0
            borders = {"top": outer if ri == 0 else inner,
                       "bottom": outer if ri == len(rows) - 1 else inner}
            row_cells = []
            for ci, value in enumerate(row):
                sides = dict(borders)
                if ci > 0:
                    sides["left"] = inner
                if ci < ncol - 1:
                    sides["right"] = inner
                bf = self.border_sides(sides, fill=spec["header_fill"] if headings else None)
                cell_width = (ci + 1) * width // ncol - ci * width // ncol
                para = self._body_paragraph(value, "CENTER" if headings else "LEFT")
                row_cells.append(self.cell(ci, ri, cell_width, row_height, para, bf))
            cells.append("<hp:tr>" + "".join(row_cells) + "</hp:tr>")
        tbl = X.tbl_xml(C._rid(), self.border_sides(()), len(rows), ncol, width,
                        row_height * len(rows), "".join(cells),
                        out_bottom=_hu(spec["gap_mm"]) if gap_after else 0)
        return self.p_raw(self.para_pr("CENTER", 100), self._form_char(), tbl)

    def build(self, doc, dst):
        pages = doc["pages"]
        out = []
        body_char = self._form_char()
        for number, page in enumerate(pages, 1):
            controls = X.run_xml(body_char, B.sec_pr(self.R["page"])) if number == 1 else ""
            if len(pages) > 1:
                # 별표 4 제3호(쪽)의 두 번째 쪽 구분 표시 예시를 적용한다.
                label = f"({len(pages)}쪽 중 {number}쪽)"
                runs = controls + X.run_xml(self._form_char(pt=self.R["parenthetical_pt"]), f"<hp:t>{label}</hp:t>")
                out.append(X.para_xml(self.para_pr("RIGHT", 100, keep=True), runs, int(number > 1)))
                controls = ""
            if number == 1:
                title = X.escape(doc["title"])
                runs = controls + X.run_xml(self._form_char("title"), f"<hp:t>{title}</hp:t>")
                out.append(X.para_xml(self.para_pr("CENTER", 100, keep=True), runs))
            blocks = page["body"]
            for index, block in enumerate(blocks):
                if block["type"] == "table":
                    next_is_table = index + 1 < len(blocks) and blocks[index + 1]["type"] == "table"
                    out.append(self.table(block["rows"], block.get("head"), gap_after=next_is_table))
                else:
                    out.append(self._body_paragraph(block["text"]))
        B.save(dst, self.header, B.section_xml(out), preview=doc["title"], title=LABEL)
        return dst
