# Contributing to korean-report-hwpx

Thank you for helping improve these Korean official-document (HWPX) tools. 기여해 주셔서 감사합니다. 이슈와 PR은 한국어·영어 모두 환영합니다.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately as described in [SECURITY.md](SECURITY.md).

## Reporting a wrong output or format rule (서식·출력 오류 제보)

Open an issue with the "Wrong result or format rule" form and include:

- **Tool name** (e.g. `build_document`, `check_structure`)
- **Inputs** you passed: the structure JSON, `doc_type`, `ministry` (remove any personal or internal data)
- **Actual result** and **expected result**, with the basis: the official guideline or regulation (name, article or section, and its effective date or edition)
- **Version** (`pip show korean-report-hwpx`), OS, and the viewer you opened the file with (e.g. Hancom Office version)

Do not attach original agency documents; describe the format difference in numbers (font, size, spacing, margins) instead.

## Code map (코드 지도)

| Where | What |
|---|---|
| `korean_report_hwpx/server.py` | MCP tool registration and `build_document` (도구 등록, 문서 만들기) |
| `korean_report_hwpx/doctypes.py` | 문서 종류 등록표. 이름·안내·점검·그리기·내보내기 규칙을 연결한다. |
| `korean_report_hwpx/doctype.py` | 조사와 기존 import 이름 |
| `korean_report_hwpx/guide.py` | writing rules, schemas, examples returned by `get_writing_guide` (작성 규칙 글) |
| `korean_report_hwpx/structure_check.py` | structure checks and normalization behind `check_structure` (구조 점검) |
| `korean_report_hwpx/format_check.py` | read-only format checks of a finished HWPX package (완성 파일 서식 점검) |
| `korean_report_hwpx/letter_forms.py` | loading JSON letter-style agency forms, fixed per request (공문형 서식 읽기) |
| `korean_report_hwpx/press_draft.py` | `draft_press_structure` (보도자료 초안) |
| `korean_report_hwpx/markdown_export.py` | `.md` export (마크다운 내보내기) |
| `korean_report_hwpx/engine/compose.py`, `report.py`, `official.py`, `plans.py`, `minutes.py`, `annex4.py` | HWPX composers per document type (문서 종류별 조립) |
| `korean_report_hwpx/engine/edit.py`, `form.py`, `slots.py` | reading and editing a received HWPX (받은 파일 읽기·고치기·채우기) |
| `korean_report_hwpx/engine/tab_fill.py` | tab stops after labels in a received form, kept at the original alignment (받은 서식 탭 줄 맞춤) |
| `korean_report_hwpx/engine/hwp.py`, `cfb.py` | reading HWP 5.x input into the same section·paragraph·table model (HWP 파일 읽기) |
| `korean_report_hwpx/engine/appeal.py`, `appeal_evidence.py`, `appeal_reason.py` | statutory appeal forms, repeated evidence rows, appeal-reason body (불복 청구 서식·증거 목록·이유서) |
| `korean_report_hwpx/engine/pages.py`, `fit.py` | page count estimate and line fitting (분량 예측, 줄 맞춤) |
| `korean_report_hwpx/rules/`, `rules_report/`, `rules_official/`, `rules_letters/`, `templates/` | measured format values per agency (기관별 서식 값). Agency differences live here, not in code. |

Names that moved out of `server.py` are still importable from it.

## 새 문서 종류 더하는 법

1. `doctypes.py`의 `BUILTINS`에 항목을 추가한다. 보고서 계열은 `replace(REPORT, key="memo", label="업무 메모", aliases=("메모",))`처럼 시작한다. 다른 안내나 예시가 필요하면 이 항목의 `guide`를 바꾼다. 새 그리기 함수가 필요하면 `engine/`에 두고 `build.compose`와 `compose_options`를 지정한다.
2. 기관 공문형 서식은 기존 JSON과 같은 구조로 `rules_letters/` 또는 `KOREAN_REPORT_HWPX_LETTERS_DIR`에 추가한다. 등록표는 호출마다 해당 서식을 읽는다. ID를 정할 때 계획서·결과보고 변형과 내장 별칭을 함께 확인한다.
3. `tests/test_doctype_registry.py`처럼 안내·프롬프트의 예시를 점검하고 파일까지 생성해 본다. 아래 절차로 변경 전후 스냅숏을 대조해 기존 도구 응답, HWPX와 마크다운을 확인한다.

## Running tests (테스트 실행)

The same commands CI runs (`.github/workflows/test.yml`, Python 3.10–3.12):

```bash
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
python -m pip install ruff && ruff check . --select E9,F821
python -m pytest -q tests
```

Run the full suite locally before opening a pull request.

For a change that should not alter any output (moving or splitting code), also compare a behavior snapshot taken before and after (구조만 바꾸는 변경은 바꾸기 전과 뒤의 스냅숏이 같은지 견준다):

```bash
python scripts/behavior_snapshot.py before.json   # on main
python scripts/behavior_snapshot.py after.json    # on your branch
python scripts/behavior_snapshot.py --compare before.json after.json
```

## Pull request rules

- **Cite the source for every format rule and number.** Give the regulation or guideline name, the article or section, and its 공포번호/시행일 or edition. Where a statute is amended, follow the amendment's effective-date rule (부칙).
- **Expected values in tests are worked out by hand from the source**, not copied from the tool's output, and include boundary cases (page limits, empty fields, longest allowed titles).
- **New or renamed tools must update the README tool tables and tool counts** (`README.md`, `README-EN.md`, `llms.txt`) so documentation and code stay consistent and CI passes.
- **Format data only.** Templates hold format values; do not add original HWP/HWPX files, images, phone numbers, or text taken from agency documents (`tests/test_public_tree.py` enforces this).
- **No secrets.** Never commit API keys (`LAW_OC` or `UPSTAGE_API_KEY`), tokens, or personal data, including in tests and fixtures.
- Docs-only changes do not need a version bump; maintainers handle releases and `CHANGELOG.md`.
- **Releases go through GitHub Actions only.** Maintainers publish with `gh workflow run publish-pypi.yml` (PyPI Trusted Publishing, no API token); the MCP Registry workflow runs after it. Do not upload from a local machine with an API token.

## Review

Every pull request runs the test workflow and an automated CodeSolar review. Address its comments or reply with the reason you disagree; a maintainer merges after both pass.

## Disclaimer (면책)

Generated documents are drafts. The tools do not invent facts, but the author is responsible for reviewing content and format before official use. Tax questions belong to the companion servers, whose results are not tax advice. See the [README](https://github.com/UpstageAI/korean-report-hwpx#readme).
