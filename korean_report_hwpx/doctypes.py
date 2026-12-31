"""문서 종류별 이름과 처리 규칙. 기관 공문형 항목은 현재 호출의 JSON으로 만든다."""

from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any, Literal

from . import document_checks as checks
from . import guide_content as G
from . import letter_forms, markdown_lines
from .document_dates import _normalize_official_dates, _today
from .engine import annex4, appeal, compose, minutes, official, pages, plans, report
from .errors import OUT_OF_SCOPE, ClassifiedValueError
from .structure_limits import validate_structure


def _common_ministry(ministry: str) -> None:
    if ministry and ministry != "공통" and ministry not in compose.ministries():
        raise ClassifiedValueError(f"지원하지 않는 기관: {ministry} (list_ministries 참고, 비우면 공통 서식)", kind=OUT_OF_SCOPE)


def _press_ministry(ministry: str) -> None:
    if ministry not in compose.ministries():
        if ministry:
            raise ClassifiedValueError(
                f"지원하지 않는 기관: {ministry} (list_ministries에서 기관을 하나 골라 주세요)", kind=OUT_OF_SCOPE
            )
        raise ValueError(
            f"보도자료는 기관 지정이 필요합니다(52개 중 하나, list_ministries 참고): {ministry or '(없음)'}"
        )


def _press_writing(doc: dict, ministry: str) -> list[str]:
    warnings = checks._press_release_checks(doc, ministry)
    if ministry:
        try:
            _press_ministry(ministry)
        except ValueError as exc:
            warnings.append(str(exc))
    return warnings


@dataclass(frozen=True, kw_only=True)
class Checks:
    normalize_document: Callable[[dict], dict] | None = None
    expand_blocks: Callable[[dict], tuple[dict, list[str], set[str]]] | None = None
    after_expand: Callable[[dict, set[str]], list[str]] | None = None
    deep_levels: tuple[str, ...] = ()
    outline_levels: tuple[str, ...] = ()
    style_levels: tuple[str, ...] = ()
    block_hint: str = "h·l1·l2·l3·note·ref·caption·table"
    appendix_word: str = "붙임"
    nominal_endings: bool = False
    table_grid: Callable[[list], object] | None = None
    fields: Callable[[dict], list[str]] | None = None
    blanks: Callable[[dict, list[dict]], list[dict]] | None = None
    approval: Callable[[dict, dict, str], list[str]] | None = None
    style_checks: bool = True
    writing: Callable[[dict, str], list[str]] | None = None


def _annex_structure(structure: dict) -> dict:
    validate_structure(structure)
    annex4.validate(structure)
    return deepcopy(structure)


@dataclass(frozen=True, kw_only=True)
class Guide:
    sections: tuple[str, ...]
    schema: dict
    example: Callable[[str], dict]
    intro: tuple[str, ...] = (G.CHOOSE, G.COMMON_RULES)
    common_ending: bool = True
    blocks: dict | None = None
    copy_schema: bool = False
    bare_schema: bool = False
    press_facts: bool = False
    prompt_example: Callable[[str], dict] | None = None
    auto_text: int = 0
    auto_schema: dict | None = None
    auto_manuscript: dict | None = None
    auto_example: int = 0
    aggregate: bool = False

    def string_field_errors(self, structure: dict) -> list[str]:
        """안내 스키마가 문자열로 지정한 최상위 칸만 검사한다."""
        errors = []
        for field, kind in self.schema.items():
            if not isinstance(kind, str) or kind.partition("(")[0].strip() != "str":
                continue
            value = structure.get(field)
            if isinstance(value, str) or not value:  # None·[]·{}·0·false는 지금처럼 빈칸
                continue
            name, example = _STRING_HINTS.get(field, (field, "예시 문구"))
            errors.append(f"{name} 칸은 글자로 넣어 주세요. 예: '{example}'")
        return errors


_STRING_HINTS = {
    "release": ("release(보도시점)", "2026. 10. 29.(목) 조간"),
    "distribute": ("distribute(배포 일시)", "2026. 10. 28.(수) 10:00"),
    "kind": ("kind(자료 종류)", "보도자료"),
    "title": ("title(제목)", "운영 계획 안내"),
    "date": ("date(작성일)", "2026. 10. 28."),
    "dept": ("dept(부서)", "운영지원과"),
    "org": ("org(기관명)", "행정안전부"),
    "to": ("to(수신)", "내부결재"),
    "via": ("via(경유)", "운영지원과장"),
    "sender": ("sender(발신 명의)", "행정안전부장관"),
    "meeting_name": ("meeting_name(회의명)", "정기 운영회의"),
    "held_at": ("held_at(일시)", "2026. 10. 28. 14:00"),
    "location": ("location(장소)", "본관 회의실"),
    "author": ("author(작성자)", "회의 담당자"),
}


def press_example(ministry: str) -> dict:
    examples = G.PRESS_GUIDE["examples"]
    return next((e for e in examples if e["ministry"] == ministry), examples[0])["structure"]


@dataclass(frozen=True, kw_only=True)
class Markdown:
    lines: Callable[[dict, "DocType", str], list[str]]
    table_rows: Callable[[list], list] | None = None
    outline: bool = False
    number_body: bool = False
    omit_single_top: bool = False
    use_rendered_body: bool = False
    dispatch_details: bool = False
    form_footer: bool = False


_ALL_OPTIONS = frozenset(
    {"polish", "logo_path", "slogan_path", "export_markdown", "style", "report_kind", "target_pages"}
)


@dataclass(frozen=True, kw_only=True)
class Build:
    compose: Callable[..., Any]
    compose_options: tuple[str, ...] = ("logo_path",)
    allowed_options: frozenset[str] = _ALL_OPTIONS
    option_error: str = ""
    prepare: Callable[[dict, str], Iterable[str]] | None = None
    render_body: Callable[[dict], dict] | None = None
    estimate: Callable[..., dict] | None = None
    default_date: Callable[[], str] | None = None
    filename_title: str = "title"
    filename_org: str = ""
    split_recipients: bool = False
    table_titles: bool = True

    def options(
        self, logo_path: str, slogan_path: str, placeholder_contact: bool, style: str, report_kind: str
    ) -> dict:
        available = dict(
            logo_path=logo_path or None,
            slogan_path=slogan_path or None,
            placeholder_contact=placeholder_contact,
            style=style,
            report_kind=report_kind,
        )
        return {name: available[name] for name in self.compose_options}


def _annex_compose(ministry: str, doc: dict, dst: Path) -> None:
    annex4.Annex4Composer(ministry).build(doc, dst)


def _letter_body(doc: dict) -> dict:
    inline_end = checks._civil_inline_end(doc)
    if inline_end is None:
        return doc
    body = doc["body"][:-1]
    if inline_end:
        body.append({**doc["body"][-1], "text": inline_end})
    return {**doc, "body": body}


def _prepare_form(doc: dict, ministry: str, *, civil: bool) -> list[str]:
    warnings = list(checks._civil_draft_warnings(doc)) if civil else []
    _normalize_official_dates(doc)
    return warnings


def _prepare_official(doc: dict, ministry: str) -> list[str]:
    _normalize_official_dates(doc)
    return checks._official_draft_warnings(doc)


def _prepare_press(doc: dict, ministry: str) -> list[str]:
    doc["kind"] = doc.get("kind") or "보도자료"
    cells = (compose.load_layout(ministry).get("release") or {}).get("cells") if ministry else None
    if doc.get("distribute") and cells and not any(c.get("role") == "distribute" for c in cells):
        return [
            f"{ministry} 서식에는 배포 일시 칸이 없어 distribute({doc['distribute']})를 넣지 않음 — 필요하면 보도시점에 함께 적을 것"
        ]
    return []


def _block_rules(ministry: str, *, load: Callable[[str], dict]) -> dict:
    rules = load(ministry)
    rules.pop("_base", None)
    return rules


def _report_rules(ministry: str) -> dict:
    rules = _block_rules(ministry, load=report.load_rules)
    rules["적용"] = "기관 규칙" if report.resolve(ministry)[0] != report.COMMON else "공통 규칙"
    return rules


def _letter_rules(ministry: str) -> dict:
    rules = official._common()
    rules.pop("_설명", None)
    return rules


@dataclass(frozen=True, kw_only=True)
class DocType:
    key: str
    label: str
    build: Build
    load_rules: Callable[[str], dict]
    checks: Checks
    markdown: Markdown
    guide: Guide
    family: Literal["blocks", "letter", "minutes", "pages"]
    infer_fields: tuple[str, ...] = ()
    infer_priority: int = 0
    auto_fields: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    infer: Callable[[dict], "DocType"] | None = None
    disposition: bool = False
    variant_of: str = ""
    ministry_status: Callable[[str, bool], str] | None = None
    check_rules_ministry: bool = True
    check_ministry: Callable[[str], None] = _common_ministry

    def __post_init__(self) -> None:
        for field in ("key", "label", "family", "guide", "checks", "build", "markdown"):
            if not getattr(self, field):
                raise ValueError(f"문서 종류 {self.key!r}: {field} 칸이 비어 있습니다.")
        for field, fn in (
            ("build.compose", self.build.compose),
            ("markdown.lines", self.markdown.lines),
            ("guide.example", self.guide.example),
            ("load_rules", self.load_rules),
            ("check_ministry", self.check_ministry),
        ):
            if not callable(fn):
                raise ValueError(f"문서 종류 {self.key!r}: {field} 칸에 함수를 지정하세요.")
        if not self.guide.schema:
            raise ValueError(f"문서 종류 {self.key!r}: guide.schema 칸이 비어 있습니다.")

    def rules(self, ministry: str) -> dict:
        if self.check_rules_ministry:
            self.check_ministry(ministry)
        return self.load_rules(ministry)

    @property
    def document_key(self) -> str:
        return self.variant_of or self.key


REPORT = DocType(
    key="report",
    label="보고서",
    aliases=("보고서",),
    family="blocks",
    build=Build(
        compose=report.compose,
        compose_options=("logo_path", "style", "report_kind"),
        estimate=pages.estimate,
        default_date=_today,
    ),
    load_rules=_report_rules,
    ministry_status=lambda agency, has_rules: "기관 규칙" if has_rules else "공통 규칙",
    markdown=Markdown(lines=markdown_lines.report_lines, table_rows=report.expand_table_merges, outline=True),
    checks=Checks(
        expand_blocks=plans.expand,
        deep_levels=("l4",),
        outline_levels=("l4", "l5", "l6"),
        style_levels=("l4",),
        block_hint="h·l1·l2·l3·l4·note·ref·caption·table",
        nominal_endings=True,
        table_grid=report.normalize_table_grid,
        approval=checks.internal_approval,
    ),
    guide=Guide(
        sections=(G.REPORT_RULES, G.ONE_PAGE_RULES, G.INTERNAL_REPORT, G.OUTLINE_GUIDANCE),
        schema=G.REPORT_SCHEMA,
        blocks=G.BLOCK_SCHEMA,
        example=lambda ministry: G.EXAMPLE_REPORT,
        auto_text=1,
        auto_example=2,
    ),
)
PRESS = DocType(
    infer_fields=("release", "subtitles", "distribute"),
    infer_priority=2,
    auto_fields=("release", "contact", "subtitles"),
    key="press_release",
    label="보도자료",
    aliases=("보도자료", "press"),
    family="blocks",
    check_ministry=_press_ministry,
    build=Build(
        compose=compose.compose,
        compose_options=("logo_path", "slogan_path", "placeholder_contact"),
        prepare=_prepare_press,
    ),
    load_rules=partial(_block_rules, load=compose.load_rules),
    ministry_status=lambda agency, has_rules: "지원" if agency else "미지원(기관 지정 필요)",
    markdown=Markdown(lines=markdown_lines.report_lines),
    checks=Checks(
        expand_blocks=plans.expand,
        appendix_word="참고",
        fields=checks.press_fields,
        writing=_press_writing,
    ),
    guide=Guide(
        sections=(G.PRESS_RULES, "\n".join(G.PRESS_GUIDE["guide"]), G.PRESS_BUILD),
        schema=G.PRESS_SCHEMA,
        blocks=G.BLOCK_SCHEMA,
        example=press_example,
        press_facts=True,
        auto_text=2,
        auto_example=3,
    ),
)
OFFICIAL = DocType(
    infer_fields=("to", "sender", "recipients"),
    infer_priority=3,
    key="official",
    label="기안문",
    aliases=("기안문", "시행문"),
    family="letter",
    ministry_status=lambda agency, has_rules: "공통 서식",
    build=Build(compose=official.compose, prepare=_prepare_official, split_recipients=True),
    load_rules=_letter_rules,
    markdown=Markdown(
        lines=markdown_lines.letter_lines, number_body=True, omit_single_top=True, dispatch_details=True
    ),
    checks=Checks(
        deep_levels=("l4", "l5", "l6"),
        outline_levels=("l4", "l5", "l6"),
        block_hint="l1~l6(1.·가.·1)·가)·(1)·(가) 자동 번호)·table·lines",
        approval=partial(checks.letter_approval, required=True),
    ),
    guide=Guide(
        intro=(G.OFFICIAL_COMMON,),
        sections=(G.OFFICIAL_RULES, G.OUTLINE_GUIDANCE),
        schema=G.OFFICIAL_SCHEMA,
        bare_schema=True,
        example=lambda ministry: G.OFFICIAL_EXAMPLE,
    ),
)
OFFICIAL_HWPX_TITLES = frozenset((*OFFICIAL.aliases, official.CivilReplyComposer.DOCUMENT_LABEL))
MINUTES = DocType(
    key="minutes",
    label=minutes.LABEL,
    aliases=("회의록",),
    family="minutes",
    build=Build(
        compose=minutes.compose,
        compose_options=("logo_path", "style"),
        render_body=minutes.document,
        filename_title="meeting_name",
    ),
    load_rules=partial(_block_rules, load=report.load_rules),
    markdown=Markdown(lines=markdown_lines.minutes_lines, use_rendered_body=True),
    checks=Checks(normalize_document=minutes.normalize),
    guide=Guide(
        sections=(G.MINUTES_GUIDE,),
        schema=minutes.SCHEMA,
        example=lambda ministry: deepcopy(minutes.EXAMPLE),
        auto_text=3,
        auto_example=4,
    ),
)
ANNEX = DocType(
    key=annex4.DOC_TYPE,
    label=annex4.LABEL,
    family="pages",
    build=Build(
        compose=_annex_compose,
        compose_options=(),
        allowed_options=frozenset(),
        table_titles=False,
        option_error="별표 4 서식에는 기관 서식용 부가 옵션을 사용할 수 없습니다.",
        prepare=lambda doc, ministry: [annex4.PAGE_WARNING] if len(doc["pages"]) > 1 else [],
    ),
    load_rules=lambda ministry: annex4.load_rules(),
    check_rules_ministry=False,
    markdown=Markdown(lines=markdown_lines.report_lines),
    checks=Checks(normalize_document=_annex_structure),
    guide=Guide(
        intro=(),
        sections=(G.ANNEX4_GUIDE,),
        common_ending=False,
        schema=G.ANNEX4_SCHEMA,
        copy_schema=True,
        example=lambda ministry: deepcopy(G.ANNEX4_EXAMPLE),
        auto_text=4,
        auto_example=1,
    ),
)


def _appeal(key: str, label: str, *aliases: str, auto_example: int = 0) -> DocType:
    form = appeal.load(key)
    return DocType(
        key=key, label=label, aliases=(label, *aliases), family="pages",
        build=Build(compose=partial(appeal.compose, form=form), compose_options=(), table_titles=False,
                    estimate=partial(appeal.estimate, form=form),
                    allowed_options=frozenset({"export_markdown"}),
                    option_error="불복 청구서에는 법정 서식과 export_markdown 옵션을 사용하세요."),
        checks=Checks(normalize_document=partial(appeal.normalize, form=form), fields=partial(appeal.warnings, form=form),
                      blanks=partial(appeal.blanks, form=form)),
        markdown=Markdown(lines=partial(appeal.markdown, form=form)),
        load_rules=lambda ministry: deepcopy(form),
        guide=Guide(intro=(), sections=(appeal.guidance(form, key, label),), common_ending=False,
                    schema=appeal.schema(form), copy_schema=True, example=lambda ministry: deepcopy(form["example"]),
                    auto_example=auto_example, auto_schema=appeal.schema(form, overview=True) if auto_example else None,
                    auto_manuscript=form.get("auto_example")),
    )


APPEALS = (
    _appeal("objection", "이의신청서(국세)", "이의신청서", "국세 이의신청서", auto_example=5),
    _appeal("review_request", "심사청구서", "심사청구서(국세)", "국세 심사청구서", auto_example=5),
    _appeal("tax_tribunal", "조세심판청구서", "국세 심판청구서", auto_example=5),
    _appeal("local_objection", "이의신청서(지방세)", "지방세 이의신청서", auto_example=5),
    _appeal("local_tribunal", "심판청구서(지방세)", "심판청구서", "지방세 심판청구서", auto_example=5),
    _appeal("evidence_list", "증거목록"),
    _appeal("pre_assessment_review", "과세전적부심사청구서", "국세 과세전적부심사청구서"),
    _appeal("pre_assessment_review_nts", "과세전적부심사청구서(국세청용)", "국세청용 과세전적부심사청구서"),
    _appeal("opinion_statement", "의견진술신청서", "국세 의견진술신청서", "의견진술 신청서"),
    _appeal("local_pre_assessment_review", "과세전적부심사청구서(지방세)", "지방세 과세전적부심사청구서"),
    _appeal("local_opinion_statement", "의견진술 신청서(지방세)", "의견진술신청서(지방세)", "지방세 의견진술신청서", "지방세 의견진술 신청서"),
)


def _auto_document(structure: dict) -> DocType:
    return next((spec for spec in BUILTINS.values() if any(k in structure for k in spec.auto_fields)), REPORT)


SCHEMA = {
    REPORT.key: G.REPORT_SCHEMA,
    PRESS.key: G.PRESS_SCHEMA,
    "블록": G.BLOCK_SCHEMA,
    "civil_reply": G.CIVIL_SCHEMA,
}
AUTO = replace(
    REPORT,
    key="auto",
    label="자동",
    aliases=("자동",),
    infer=_auto_document,
    ministry_status=None,
    guide=replace(REPORT.guide, sections=(), schema=SCHEMA, aggregate=True, auto_text=0, auto_example=0),
)
BUILTINS = {spec.key: spec for spec in (AUTO, REPORT, PRESS, OFFICIAL, MINUTES, ANNEX, *APPEALS)}


def _plan_sections(s: dict, used: set[str], *, key: str) -> list[str]:
    warnings = plans.missing_sections(s, key, used)
    s.setdefault("page_number", True)
    return warnings


def _variant(key: str, label: str) -> DocType:
    guide = replace(
        REPORT.guide,
        sections=(G.REPORT_RULES, plans.RULES[key], plans.BLOCK_GUIDE, G.INTERNAL_REPORT, G.OUTLINE_GUIDANCE),
        blocks={**G.BLOCK_SCHEMA, **plans.SCHEMA},
        example=lambda ministry: deepcopy(plans.EXAMPLES[key]),
        prompt_example=REPORT.guide.example,
    )
    return replace(
        REPORT,
        key=key,
        label=label,
        variant_of=REPORT.key,
        guide=guide,
        ministry_status=None,
        checks=replace(REPORT.checks, after_expand=partial(_plan_sections, key=key)),
    )


VARIANTS = {key: _variant(key, label) for key, label in plans.LABELS.items()}
LABEL = {spec.key: spec.label for spec in BUILTINS.values() if spec is not AUTO}


def _letter(key: str, form: dict) -> DocType:
    civil = key == "civil_reply"
    heading = f'[{form["label"]} — doc_type="{key}"]'
    lines = [heading if civil else f"{heading} 근거: {form['basis']}", *("- " + line for line in form["guide"])]
    schema = G.CIVIL_SCHEMA
    if not civil:
        schema = {k: v for k, v in schema.items() if k not in ("is_disposition", "is_refusal")}
        roles = form["required_roles"]
        schema["body"] = "[{type: l1~l6|p|table|lines, text|rows|lines, role?: str}]"
        if roles:
            schema["body"] += " (필수 role: " + "|".join(item["role"] for item in roles) + ")"
            required = ", ".join(f"{item['label']}(role={item['role']})" for item in roles)
            lines.append(f"- 필수 본문 블록: {required}")
    return replace(
        OFFICIAL,
        key=key,
        label=form["label"],
        disposition=civil,
        ministry_status=None,
        infer_fields=("is_disposition", "is_refusal", "end_mark") if civil else (),
        infer_priority=1,
        build=Build(
            compose=partial(official.compose_civil_reply, label=form["label"], review_form_id="civil_reply"),
            filename_org="org",
            render_body=_letter_body,
            prepare=partial(_prepare_form, civil=civil),
        ),
        markdown=Markdown(
            lines=markdown_lines.letter_lines, number_body=True, use_rendered_body=True, form_footer=True
        ),
        checks=replace(
            OFFICIAL.checks,
            approval=partial(checks.letter_approval, required=False),
            style_checks=False,
            writing=lambda s, ministry: checks.letter_form_checks(s, form, civil=civil),
        ),
        aliases=tuple(form.get("aliases", [])),
        guide=Guide(
            sections=("\n".join(lines),), schema=schema, example=lambda ministry: deepcopy(form["example"])
        ),
        check_ministry=lambda ministry: None,
    )


def is_letter(key: str) -> bool:
    spec = BUILTINS.get(key)
    return spec.family == "letter" if spec else key in letter_forms.current()


def label(key: str | DocType) -> str:
    if isinstance(key, DocType):
        return key.label
    if key in BUILTINS and BUILTINS[key] is not AUTO:
        return BUILTINS[key].label
    return letter_forms.current()[key]["label"]


def additional_choices() -> str:
    return "[세금 불복 서식] " + " · ".join(f"{spec.key}({spec.label})" for spec in APPEALS)


def auto_form_list() -> str:
    return "[공문형 서식] doc_type을 명시하여 작성 안내와 예시를 확인하세요.\n" + "\n".join(
        f"- {key}({form['label']}): {form['when']}"
        for key, form in letter_forms.current().items()
        if key != "civil_reply"
    ) + "\n" + additional_choices()


def get(name: str | DocType) -> DocType:
    """보고서 변형, 내장 별칭, 정확한 ID, 기관 서식의 이름·별칭 순으로 푼다."""
    if isinstance(name, DocType):
        return name
    key = letter_forms.normalize_name(name or "auto")
    if plans.variant(key):
        # 기존에는 대문자 PLAN 등도 report로 풀지만 변형 전용 안내는 원래 이름으로 골랐다.
        return VARIANTS.get(plans.variant(name), REPORT)
    for spec in BUILTINS.values():
        if name in spec.aliases:
            return spec
    if name in ("민원 회신문", "민원회신문"):
        key = "civil_reply"
    if key == letter_forms.normalize_name(ANNEX.label):
        return ANNEX
    if key in BUILTINS:
        return BUILTINS[key]
    forms = letter_forms.current()
    if key in forms:
        return _letter(key, forms[key])
    for form_key, form in forms.items():
        if key in map(letter_forms.normalize_name, (form["label"], *form.get("aliases", []))):
            return _letter(form_key, form)
    choices = "·".join(repr(kind) for kind in (*BUILTINS, *forms))
    raise ValueError(f"doc_type은 {choices} 중 하나: {name}")


def registered() -> Iterable[DocType]:
    """오류 문구의 내장 순서, 보고서 변형, 현재 호출의 JSON 서식 순서."""
    yield from BUILTINS.values()
    yield from VARIANTS.values()
    for key, form in letter_forms.current().items():
        yield _letter(key, form)


def infer_from_fields(structure: dict) -> str:
    if isinstance(structure, dict):
        candidates = sorted((s for s in registered() if s.infer_fields), key=lambda s: s.infer_priority)
        for spec in candidates:
            if any(field in structure for field in spec.infer_fields):
                return spec.key
    return REPORT.key
