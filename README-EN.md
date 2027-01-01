# korean-report-hwpx — Korean Government Documents MCP (reports, press releases and official drafts as HWPX)

<!-- mcp-name: io.github.UpstageAI/korean-report-hwpx -->

![Demo: one meeting memo → case research → 1-page report for the director + internal approval draft (HWPX)](https://raw.githubusercontent.com/UpstageAI/korean-report-hwpx/main/docs/demo-cowork.gif)

<sub>Demo: in the Claude app (Cowork), one request — "From the meeting memo, find other agencies' AI training cases and make a 1-page report for the director, plus an official draft for the training plan, as Hangul files" — produces a 1-page report with a case table and an internal approval draft that attaches the report (budget written with the Korean amount, '금1,200,000원(금일백이십만원)'). Published 2026-11-08; the meeting memo is fictitious.</sub>

[![PyPI](https://img.shields.io/pypi/v/korean-report-hwpx)](https://pypi.org/project/korean-report-hwpx/) [![MCP Registry](https://img.shields.io/badge/MCP%20Registry-korean--report--hwpx-blue)](https://registry.modelcontextprotocol.io/v0/servers?search=io.github.UpstageAI/korean-report-hwpx) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![Built with Upstage Solar Pro 4](https://img.shields.io/badge/Built%20with-Upstage%20Solar%20Pro%204-7A3FF2)](https://www.upstage.ai/) · [한국어](README.md)

**Korean civil-service documents (reports, press releases, official drafts and more) as HWPX, in each agency's format.** Your own AI (Claude, ChatGPT, …) structures the memo or draft; this server gives it the writing rules, checks the structure, and draws a Hangul (HWPX) file from format rules for 52 central government agencies, measured from 2,670 published press releases.

- Documents: reports (including plans and result reports), press releases, official drafts; meeting minutes, civil-petition replies, prior notices; the statutory general form (Annex 4)
- Finds and fills blank table cells in existing Hangul forms
- Nothing leaves your machine and no API key is needed — everything runs on the computer where it is installed.

> Output is a draft — check it in Hangul before use. This server sends nothing anywhere.

Missing a feature or stuck on something? [Tell us in an issue](https://github.com/UpstageAI/korean-report-hwpx/issues/new/choose). Do not include personal data or API keys.

## Install

**Claude Code** — one line: `claude mcp add korean-report-hwpx -- uvx korean-report-hwpx`

**Claude app (desktop, Cowork)** — 3 steps

1. **Install uv** (once) — paste into Terminal (macOS) or PowerShell (Windows).
   - macOS: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. **Claude app Settings → Developer → Edit Config** opens `claude_desktop_config.json`; add the `mcpServers` entry below and save.
   If the app cannot find `uvx`, run `which uvx` in your terminal and use the full path it prints as the value of `command`.
3. **Quit the Claude app completely, reopen it**, and ask "Turn this memo into a 1-page report".

```json
{
  "mcpServers": {
    "korean-report-hwpx": {
      "command": "uvx",
      "args": ["korean-report-hwpx"]
    }
  }
}
```

- No API key or environment variables required. Files are written to `~/korean-report-hwpx/` (override with `KOREAN_REPORT_HWPX_OUT_DIR`; the old `KOREAN_GOV_DOCS_OUT_DIR` is also read).
- `build_document` writes documents and companion files inside the output folder. Relative output paths start there, and local images may be read from the working or output folder.
- Windows: [docs/WINDOWS.md](docs/WINDOWS.md)
- Calling it over HTTP from another device: see "Remote mode (HTTP)" below

## How it works

```mermaid
flowchart LR
  M["Memo, draft or facts"] --> AI["Your AI<br/>Claude, ChatGPT, ..."]
  T["korean-tax-mcp, korean-tax-calc-mcp<br/>tax basis and calculations"] -.->|review report| AI
  AI --> G["get_writing_guide<br/>rules and structure schema"]
  AI -.->|press release| P["draft_press_structure<br/>fact memo to structure draft"]
  G --> J["Structure JSON"]
  P --> J
  J --> C["check_structure<br/>checks and target_pages length"]
  C --> B["build_document<br/>agency-format HWPX"]
  B -->|warnings| J
  R[("Format rules for 52 agencies<br/>list_ministries, get_rules")] -.-> B
  B --> O["~/korean-report-hwpx/<br/>.hwpx + structure .json + simplified .md"]
```

With the tax MCPs ([korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp), [korean-tax-calc-mcp](https://github.com/UpstageAI/korean-tax-calc-mcp)) the chain runs from legal basis → calculation → review report as HWPX.

## Try asking

Ask your AI as usual; you do not need the tool names.

| Ask | You get |
|---|---|
| "Make yesterday's meeting results a **1-page report** for the director" | Body filled to one page, details in attachments; on overflow or underfill the AI rebuilds from the `target_pages` warnings |
| "Turn this memo into a report for <agency name>" | Report format of one of 42 agencies (common format when no agency is given) |
| "Make it an **internal approval** report" | Internal approval format (`'26. 11. 8.(일) / 과명`, page number "- n -") |
| "Use the **numbered simplified style**, with Markdown too" | Ⅰ. 1. 가. numbering + a .md file |
| "Make this a National Tax Service (국세청) press release — embargo 2026. 10. 8.(Thu) morning papers" | Press release in one of 52 agency formats, with lead, title, quote and number checks |
| "Write the official draft (기안문) to get this report approved, attaching the report" | Official draft (별지 제1호서식) with item numbers, approval table and "끝." added |
| "Rebuild the report from before with a new □ sentence in section Ⅲ" | Rebuilt from the structure (.json) saved next to the file |
| "Show the report format rules for 산림청" | Marks, fonts, sizes and blank lines per level |
| "Turn this meeting memo into **minutes** (회의록)" | Meeting minutes (meeting name, date and time, place, author; attendees' affiliation, position and name; per-agenda summary of remarks, resolution and remarks column) |
| "Write a **reply** to this civil petition (민원 회신문)" | Civil-petition reply on the official-draft layout, with a warning when required parts such as the conclusion or grounds are missing |
| "**Fill in the blanks** of this Hangul application form" | A new HWPX with values and check marks in the table cells, plus a list of cells still empty |

Reviews, plans, meeting results and status reports are all built as reports. Ask for a "plan" (계획서) or "result report" (결과보고) to add a schedule grid, a budget table with checked arithmetic, a settlement table and photo slots. Ask for "minutes" (회의록) when you need the minutes format. You can chain report → press release → official draft from the same material.

## Adding agency letter forms

Notices and replies that use the official-draft layout can be added as one UTF-8 JSON file per form. [Civil-petition reply](korean_report_hwpx/rules_letters/민원회신문.json), [prior notice of disposition](korean_report_hwpx/rules_letters/처분사전통지.json) and [prior notice of a fine](korean_report_hwpx/rules_letters/과태료사전통지.json) are built in. The header, body numbering, attachments and closing use the common official-draft layout.

Set the environment variable `KOREAN_REPORT_HWPX_LETTERS_DIR` to the absolute path of your agency's form folder when you start the server. If an MCP client starts the server, you can put the same value in that server's `env` setting.

```sh
export KOREAN_REPORT_HWPX_LETTERS_DIR=/path/to/agency/letters
korean-report-hwpx
```

Save a file like the one below in that folder. `doc_type` is a unique ID that starts with a lowercase English letter and may then use lowercase letters, digits and underscores. `label` is the name of the document type, and the optional `aliases` lists other names for it. Names and aliases must not collide with other forms.

```json
{
  "doc_type": "local_consultation_notice",
  "label": "협의 결과 안내",
  "aliases": ["협의 안내"],
  "when": "협의를 마친 뒤 협의 결과를 상대 기관에 알릴 때",
  "basis": "○○기관 사무처리규정 제○조(실제 적용 조문으로 교체)",
  "guide": ["협의 결과를 먼저 적고, 원고에 있는 사실만 쓴다."],
  "required_roles": [{"role": "outcome", "label": "협의 결과"}],
  "example": {
    "org": "○○기관",
    "to": "○○과",
    "title": "협의 결과 안내",
    "body": [{"type": "l1", "role": "outcome", "text": "○○ 안건을 원안대로 추진하기로 협의하였습니다."}],
    "end_mark": "끝.",
    "sender": "○○기관장"
  }
}
```

- When the same `doc_type` exists in both places, the agency file wins. Keep one file per ID in the agency folder.
- Adding, changing or deleting files in that folder takes effect from the next tool call. Unreadable files are logged as a server warning, and the built-in form with the same ID, if any, is used.
- `get_writing_guide(doc_type="auto")` lists the forms. Pass the same form ID or name to the writing guide, structure check and build. A missing required `role`, or an empty block for it, appears in `warnings`. Block order in the body is decided when the draft is structured following the guide.

## Links

[한국어 README](README.md) · [llms.txt](llms.txt) · [CHANGELOG](CHANGELOG.md) · [PyPI](https://pypi.org/project/korean-report-hwpx/) · [Site](https://upstageai.github.io/korean-tax-mcp/) · companions [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp), [korean-tax-calc-mcp](https://github.com/UpstageAI/korean-tax-calc-mcp)

> ⭐ If it helps, a star keeps this free project going.

---

<details>
<summary><b>Tools</b></summary>

| Tool | What it does |
|---|---|
| `get_writing_guide` | Type-choice criteria, writing rules (□ one-sentence conclusion first, ㅇ grounds, - details, noun-form endings, no invented facts/numbers, no marks in text, appendix structure, official doc item numbering/dates/amounts/end mark/attachments), structure JSON schema and examples. `doc_type` selects report, press release, official draft, civil-petition reply, minutes, statutory form (Annex 4) or an added letter form; `auto` returns the type-choice criteria and the list of added forms. Also as MCP prompt `writing_guide` |
| `draft_press_structure` | Turns a fact memo (who·when·what, background·key points·plan, quote, contact, numbers, etc.) into a press-release structure JSON draft. It does not invent sentences, numbers, or names not in the memo; it places the lead, quote, tables, and appendix per the rules |
| `check_structure` | Pre-build check (no file written): required fields, marks in text, skipped levels, multi-sentence □, non-noun-form endings, long titles, `target_pages` length; for official docs also: required keys, to/disclosure allowed values, approval drafter/approver required, attachments must be string list. For press releases with an agency, it also checks lead, title, quotes, numbers and plain language. Cells the user must fill are returned in `blanks` |
| `check_official_format` | Checks nine official format rules against a saved HWPX and returns measurements, verdicts, locations, and a failure count. Rules requiring unavailable layout or applicability information are marked unmeasurable. Specify the agency, document type, and edition to check text size and line spacing in supported research reports and standard decisions. Research reports also include page numbering checks. |
| `build_document` | Structure JSON → agency-format HWPX (report, press release, official draft, civil-petition reply, minutes, statutory form (Annex 4) or an added letter form); normalizes input (strips marks, dashes, leading spaces) and returns `warnings`. For official docs use `doc_type="official"`; amount Korean annotation warnings and date normalization included. The structure is also saved as a .json with the same name |
| `build_from_structure` | Alias of `build_document` (former name, same arguments) |
| `list_ministries` | Supported agencies and support per document type (reports: agency/common rules; press releases: body style; official docs: common format) |
| `get_rules` | Format rules per agency and document type (marks, fonts, sizes, indents, gaps, title box, table header; official docs: rules_official/_공통.json) |
| `read_form` | Lists IDs, names, and current values in HWPX or HWP 5.x files for named table cells and blank or checkbox cells identified by a label on the left. Cells that are empty or hold only ○○○ are also returned in `remaining_fields` |
| `read_hwpx` | Lists paragraphs of an HWPX or HWP 5.x document with ID, text and place (table row/column and the label to the left, header, footnote). `query` filters; `include_empty=True` also lists blanks. `blanks=True` returns only the places to fill in (named blanks, and column names with per-row cells for lists) |
| `edit_hwpx` | Changes only the given text and saves a new HWPX: replace, insert after, delete, find and replace, add table rows in the same shape. Character formats, tables and pictures stay as they are. Returns before/after for each change and places where the old dates or amounts remain |
| `fill_form` | Fills single-line values or checkbox states by name or ID and saves a new HWPX. Reports missing fields and lists the IDs and names of cells with estimated text overflow in `warnings`. Cells still empty after filling are returned in `remaining_fields` |

</details>

<details>
<summary><b>What a report looks like</b></summary>

| Feature | What you get |
|---|---|
| Outline levels | Section headings (Ⅰ. Ⅱ.) → □ one-sentence conclusion → ㅇ grounds → - details → 가) level 4, * footnote, ※ note. Level 4 restarts at 가) when its parent item changes, and a number already in the input is shown only once. Marks, indents and fonts follow the agency's rule values |
| Emphasis and footnotes | `**key phrase**` becomes bold; `*` and `**` inside a sentence become superscript footnote marks |
| Attachment marks | "붙임 1" or "참고 2" at the end of a sentence is drawn as a box; attachment and reference pages start on a new page with a header table |
| Tables | Thick top and bottom rules, double rule under the header row, light header shading, no left/right outer border. Columns of one-line cells are centered. The header row repeats when a table crosses a page |
| Length check | With a target page count (`target_pages`), the server measures body pages and last-page fill and warns on overflow, underfill or a missing appendix |
| 1-page report rules | "The first page is the whole report": overview as a table, each □ compressed to one sentence, filled so nobody has to ask back, details in attachments (in the writing guide) |
| Character spacing | Spacing and width are chosen per paragraph so the last line does not end with one or two characters. With macOS + Hangul, `polish=True` refines this against the real line layout |
| Editable outline numbering | Set `"outline_numbering": true` in the document structure to let Hangul renumber report and official draft items when you insert, delete, or change their level. This also covers report appendices. |
| Chapter heading box or band | Set `"heading_style": "band"` (number cell with a colored fill plus a title cell) or `"box"` (a ruled box) in the structure to set chapter headings (Ⅰ. Ⅱ. …) apart from the body. The default stays a plain paragraph (`"plain"`). To change only the space above, use `"heading_space_before"` (pt; body chapter headings default to 10) |
| Three styles | Standard · internal approval (`report_kind="internal"`) · simplified (`style="simplified"`, with Markdown output) |

</details>

<details>
<summary><b>Document types and length check</b></summary>

| Type | Layout | Agency | Rules |
|---|---|---|---|
| **Report (개조식 outline)** | Title box, date/department line (optional), section headings (Ⅰ. Ⅱ.) → □ → ㅇ → - → *, ※ notes, tables, attachment pages (붙임·참고) | Optional — 42 agencies have their own rules; others or none use common rules | `rules_report/` (1,326 report-style sections) |
| **Press release (보도자료)** | Cover (logo slot), embargo/distribution, title and subtitles, body (paragraph / □ outline), contact table, appendix pages | Required — 52 agencies | `rules/`, `templates/` (2,670 releases) |
| **Draft approval document / official notice (기안문·시행문, 별지 제1호서식)** | Header (org centered), body with auto-numbered items (1.→가.→1)→가)→(1)→(가)), attachments, "끝." end mark, closing block (sender, recipients, approval table, coordinators, issue/receive, address, contact, disclosure) | Common format (rules_official/_공통.json), no agency needed | `rules_official/_공통.json` (Regulation Art.7, Enforcement Rule Art.2/4/6) |
| **Civil-petition reply, prior notices** (`civil_reply`, `prior_notice`, `fine_prior_notice`) | Official-draft layout (header, body, closing) + required parts per form (e.g. conclusion and grounds for a reply) | No agency needed; add your own via the agency form folder | `rules_letters/` |
| **Plan and result report (계획서·결과보고)** (`plan`, `result`) | Report layout plus schedule, budget, settlement and photo blocks; totals, spending rate and balance are computed, missing sections are reported | Same as reports | Block schema and example: `get_writing_guide(doc_type="plan")` |
| **Meeting minutes (회의록)** (`minutes`) | Meeting name, date and time, place, author; attendees (affiliation, position, name); per-agenda summary of remarks, resolution and remarks column | No agency needed | Schema from `get_writing_guide(doc_type="minutes")` |
| **Statutory general form (별표 4)** (`annex4`) | The general form of Annex 4 of the Enforcement Rule. Paragraphs and tables per page; page numbers follow the `pages` array | No agency needed | Annex 4, Enforcement Rule of the Regulation on Administrative Business Operation and Innovation |

**Flow** — ask your AI "turn this memo into a <agency name> report" → it reads `get_writing_guide` → writes the structure JSON → calls `build_document` → if `warnings` come back, it fixes the structure and builds again.

**Length check**: when the user gives a length ("1 page", "within 3 pages"), the AI passes it as `target_pages`; the server predicts the body page count and last-page fill and warns when the document overflows, is underfilled (below 80%), or has no appendix. Without a length, there is no page limit. The prediction is built by stacking the document with Hangul's layout rules (widow/orphan control, heading kept with next paragraph, tables split by row with repeated header). Page counts matched on all 54 documents measured in Hancom Office Hangul for Mac (1–6 pages, all three styles).

Type choice (in the guide): public announcement or distribution → press release; internal reporting, plans or reviews → report; for a draft approval document / official notice (별지 제1호서식) → `official`. Minutes, civil-petition replies and the Annex 4 form are built when the user names them.

</details>

<details>
<summary><b>Writing a press release, with a fact-memo example</b></summary>

Call `get_writing_guide(doc_type='press_release', ministry=agency)` to get press-release writing guidance (lead, title, quote, numbers, plain language) plus the fact-memo template and per-agency example structures. The guidance is based on the National Institute of Korean Language's press-release writing guides and a measurement of 2,667 Korea.kr press releases (the 2,667 of the 2,670 collected releases used for body-text measurement).

**Fact-memo example (과학기술정보통신부, fictitious):**
```json
{
  "kind": "보도자료",
  "ministry": "과학기술정보통신부",
  "release": "2026. 11. 4.(수) 조간",
  "headline": "어르신 디지털 배움터 키오스크 교육 4,820명 수료",
  "subtitles": ["교육장 37곳 운영 결과, 수료생 만족도 92.4%"],
  "who": "과학기술정보통신부(장관 ○○○)",
  "when": "11월 3일(화)",
  "what": "올해 어르신 디지털 배움터 키오스크 교육 운영 결과를 발표했다",
  "points": ["3월부터 10월까지 전국 교육장 37곳에서 어르신 4,820명이 교육을 마쳤다."],
  "numbers": [{"item": "수료 인원", "value": "4,820", "unit": "명", "basis": "2026. 3.–10."}],
  "quote": {"speaker": "○○○ 과학기술정보통신부 장관", "text": ["어르신 누구나 무인 기기를 불편 없이 쓸 수 있도록 가까운 곳에서 배울 기회를 넓히겠다."], "verb": "말했다"},
  "contact": {"dept": "과학기술정보통신부 디지털포용정책과", "people": [["책임자", "과장", "○○○", "(044-202-0000)"]]}
}
```

Then: `draft_press_structure(facts, ministry)` → structure JSON draft + missing/warnings → refine sentences → `check_structure(structure, 'press_release', ministry=agency)` → `build_document(structure, 'press_release', agency)`.

**Sources:**
- National Institute of Korean Language, 『유형별로 알아보는 보도자료 작성 길잡이』 (2020) — G20
- National Institute of Korean Language, 『보도자료 유형별 표준안 개발』 (2020) — R20
- National Institute of Korean Language, 『보도 자료 쓰기 길잡이』 (2011) — G11
- National Institute of Korean Language, 『개정판 한눈에 알아보는 공공언어 바로 쓰기』 (2022) — H22
- Ministry of Culture, Sports and Tourism·National Institute of Korean Language, 『쉬운 공공언어 쓰기 길잡이』 (2014) — E14
- Korea.kr (정책브리핑) press releases, 2,667 documents, body text measurement (52 central agencies) — C

</details>

<details>
<summary><b>Simplified style (style="simplified")</b></summary>

A report style that is easy for AI to read (standardized numbering, prose sentences, simple tables). Item marks are replaced by level numbers, and the title box and header shading are removed.

**Usage**: `build_document(..., style="simplified")` or `get_writing_guide(..., style="simplified")`.

**What changes**:
- Level numbers instead of marks (□ ㅇ ○ - * ※): Ⅰ. Ⅱ. Ⅲ. (section) → 1. 2. 3. → 가. 나. 다. → 1) 2) 3) → 가) 나) 다)
- The server computes numbers from each block's level in the structure JSON; do not write numbers yourself
- Indentation per level is kept
- Prose sentences are allowed (verb endings; no noun-form-ending warning)
- Plain title paragraph instead of a bordered, shaded title box
- No table header shading
- Automatic table numbering: `〈표 1〉 title` (write only the title in `caption`)
- No merged cells: merged values are repeated in every row
- `export_markdown=True`: saves a .md file from the same structure (GFM tables, #, ##, ### headings)
- Line spacing 150%, space before paragraphs 10pt (level 1) / 5pt (others), no blank lines
- Numbers are inserted as text by default. With `"outline_numbering": true` in the structure, body numbers use Hangul's outline numbering and update when you edit items in Hangul (section headings Ⅰ. stay as text)

</details>

<details>
<summary><b>Internal approval report (report_kind="internal")</b></summary>

Reflects measurements of real internal approval reports from Korea's information disclosure portal (정보공개포털, open.go.kr): title without a label cell, a date/department line `'26. 10. 9.(금) / 과·팀명`, line spacing 150%, space before paragraphs 10pt (□) / 5pt (ㅇ, -).

**Example**:
```json
{
  "title": "○○ 추진계획(안)", "date": "2026. 10. 7.", "dept": "○○과",
  "body": [
    {"type": "h", "text": "추진 배경"},
    {"type": "l1", "text": "민원 대기 시간 감소를 위해 AI 안내 도입 필요"},
    {"type": "l2", "text": "하루 평균 창구 민원 약 400건"},
    {"type": "caption", "text": "소요 예산"},
    {"type": "table", "rows": [["구분", "금액"], ["시스템 구축", "2억"]]}
  ]
}
```
→ In simplified style this renders as `Ⅰ. 추진 배경`, `1. 민원 대기 시간 감소를 위해 AI 안내 도입 필요`, `가. 하루 평균 창구 민원 약 400건`, `〈표 1〉 소요 예산`.

</details>

<details>
<summary><b>Structure JSON examples — report, press release, official draft</b></summary>

Report structure JSON:

```json
{
  "title": "○○ 서비스 도입 추진계획(안)", "date": "2026. 10. 7.", "dept": "○○과",
  "body": [{"type": "h", "text": "Ⅰ. 추진 배경"},
           {"type": "l1", "text": "..."}, {"type": "l2", "text": "..."}, {"type": "l3", "text": "..."},
           {"type": "note", "text": "..."}, {"type": "ref", "text": "..."},
           {"type": "caption", "text": "소요 예산"}, {"type": "table", "rows": [["구분", "금액"], ["가", "100"]]}],
  "appendix": [{"title": "붙임 1", "heading": "...", "body": [{"type": "l1", "text": "..."}]}]
}
```

Press release structure: `{release, distribute, title, subtitles, body, appendix, contact}` (same block types plus `p` paragraph, `box`, `image`). Without a contact, the contact table is filled with placeholders `○○과 / 김○○ / 044-000-0000` (`placeholder_contact`).

Official document (기안문·시행문, 별지 제1호서식) structure — use `doc_type="official"`:
```json
{
  "org": "행정안전부",            // Header agency name (required). Upper agency combined in one line, e.g. "국무조정실 ○○위원회"
  "to": "수신자 참조",             // Required. "내부결재" | "○○장관(○○과장)" | "수신자 참조"
  "via": "",                       // Via (optional). If present, shown as "(경유)  {via}"
  "title": "2026년 ○○ 계획 알림",  // Required
  "body": [                        // Item numbers (1.→가.→1)→가)→(1)→(가)) assigned by the server
    {"type": "l1", "text": "..."},
    {"type": "l2", "text": "..."},
    {"type": "l3", "text": "..."},
    {"type": "table", "rows": [[...]]},
    {"type": "lines", "lines": ["..."]}
  ],
  "attachments": ["○○ 계획서 1부.", "○○ 명단 1부."],  // Optional
  "recipients": ["○○부장관", "○○청장"],                // Shown in closing when to="수신자 참조"
  "sender": "행정안전부장관",            // Sender name (required)
  "approval": {                          // Approval block (required: drafter and approver)
    "drafter":   {"title": "주무관", "name": "", "mark": "★"},
    "reviewers": [{"title": "과장", "name": "", "opinion": false}],
    "approver":  {"title": "국장", "name": ""},
    "coordinators": [{"title": "○○과장"}]
  },
  "doc_no": {"issue": "○○과-1234", "issue_date": "2026. 10. 14.", "receive": "", "receive_date": ""},
  "contact": {"zip": "30112", "address": "세종특별자치시 ○○로 00", "homepage": "www.mois.go.kr",
              "phone": "044-000-0000", "fax": "044-000-0001", "email": "○○○@korea.kr", "disclosure": "공개"}
}
```
Item numbering: l1→1. / l2→가. / l3→1) / l4→가) / l5→(1) / l6→(가). Numbers increment sequentially within the same level, and reset when a higher level changes (제2조①). Second level and below are indented 2 characters (2타) to the right from the higher-level number start. Amounts must be written with Korean annotation, e.g. `금113,560원(금일십일만삼천오백육십원)`; if missing, `warnings` will contain "금액 한글 병기 필요(시행규칙 제2조②)" (제2조②). Dates are normalized from YYYY-MM-DD / YYYY.MM.DD to YYYY. MM. DD. (영 제7조⑤). `disclosure` must be one of "공개", "부분공개", "비공개".

</details>

<details>
<summary><b>Supported agencies (52)</b></summary>

| Agency | Report | Press release | Agency | Report | Press release |
|---|---|---|---|---|---|
| 개인정보보호위원회 | agency rules | paragraph | 법무부 | agency rules | □ outline |
| 경찰청 | agency rules | paragraph | 법제처 | agency rules | paragraph |
| 고용노동부 | agency rules | paragraph | 병무청 | common rules | paragraph |
| 공정거래위원회 | agency rules | paragraph | 보건복지부 | agency rules | paragraph |
| 과학기술정보통신부 | agency rules | paragraph | 산림청 | agency rules | paragraph |
| 관세청 | agency rules | paragraph | 산업통상부 | agency rules | paragraph |
| 교육부 | agency rules | paragraph | 새만금개발청 | common rules | □ outline |
| 국가교육위원회 | agency rules | paragraph | 성평등가족부 | agency rules | □ outline |
| 국가데이터처 | agency rules | □ outline | 소방청 | common rules | □ outline |
| 국가보훈부 | agency rules | paragraph | 식품의약품안전처 | agency rules | paragraph |
| 국가유산청 | agency rules | paragraph | 외교부 | common rules | paragraph |
| 국무조정실 | agency rules | □ outline | 우주항공청 | agency rules | paragraph |
| 국민권익위원회 | agency rules | □ outline | 원자력안전위원회 | common rules | □ outline |
| 국방부 | agency rules | □ outline | 인구전략위원회 | common rules | paragraph |
| 국세청 | agency rules | □ outline | 인사혁신처 | agency rules | paragraph |
| 국토교통부 | agency rules | □ outline | 재외동포청 | common rules | □ outline |
| 금융위원회 | agency rules | paragraph | 재정경제부 | agency rules | paragraph |
| 기본사회위원회 | common rules | □ outline | 조달청 | agency rules | paragraph |
| 기상청 | agency rules | paragraph | 중소벤처기업부 | agency rules | paragraph |
| 기획예산처 | agency rules | paragraph | 지식재산처 | agency rules | paragraph |
| 기후에너지환경부 | agency rules | paragraph | 질병관리청 | agency rules | paragraph |
| 농림축산식품부 | agency rules | paragraph | 통일부 | common rules | □ outline |
| 농촌진흥청 | agency rules | paragraph | 해양경찰청 | common rules | □ outline |
| 문화체육관광부 | agency rules | paragraph | 해양수산부 | agency rules | paragraph |
| 방송미디어통신위원회 | agency rules | paragraph | 행정안전부 | agency rules | paragraph |
| 방위사업청 | agency rules | paragraph | 행정중심복합도시건설청 | agency rules | paragraph |

Report: agency rules = measured from that agency's attachment sections (42 agencies); common rules = most common values across agencies (agency name left blank when none is given). Press release: paragraph = article-style paragraphs; □ outline = □ → ㅇ → -.

</details>

<details>
<summary><b>Agency logos</b></summary>

Government symbols and agency logos are not bundled (usage regulations). Agency staff should supply their own logo file.

- `logo_path` places the logo in the press release cover's logo slot (sized per agency) or above the report title box. `slogan_path` adds a press release slogan image.
- Without it, press releases get a same-size 「기관 로고」 placeholder; delete the text in Hangul and insert the picture.

</details>

<details>
<summary><b>Remote mode (HTTP)</b></summary>

By default the server runs directly on the computer where it is installed (stdio). To call it from another device or a web client, start it over HTTP.

```sh
korean-report-hwpx --http          # http://127.0.0.1:8002/mcp
```

- Address and port: `--host` (default 127.0.0.1), `--port` or the environment variable `PORT` (default 8002)
- Authentication: put a token in the environment variable `KOREAN_REPORT_HWPX_HTTP_TOKEN` to turn on authentication (Bearer token). Binding beyond 127.0.0.1/localhost or using `--allow-host` requires the token.
- To accept an external address (such as a tunnel address), allow it with `--allow-host <host>`.
- Download links: give the publicly reachable address with `--public-url` or the environment variable `KOREAN_REPORT_HWPX_PUBLIC_URL`, and results include an expiring per-file `download_url`.
- In remote mode, logos and images are read only from the folder in the environment variable `KOREAN_REPORT_HWPX_ASSET_DIR`. `read_form` and `read_hwpx` read .hwpx and .hwp (HWP 5.x) files in the output folder. To edit or fill a .hwp file, save it as HWPX in Hangul and use `edit_hwpx` or `fill_form`.

</details>

<details>
<summary><b>Basis — study of 2,670 press releases and official standards</b></summary>

- Full parse of **2,670 press release HWPX files (52 central agencies)** from Korea.kr (정책브리핑). Press release body formatting measured on 2,016 releases: 35,465 paragraphs, 35,434 blank lines, 32,392 table cells.
- Report formatting comes from the **1,326** releases that contain a report-style attachment section (13,757 paragraphs), per agency (42 agencies with 3+ documents). The common skeleton (□ - * ※ marks, one space after the mark, one-row title box, table header in 맑은 고딕 centered bold) agrees across 90%+ of agencies.
- Official standards: item numbering in the Enforcement Rule of the Regulation on Administrative Business Operation and Innovation (1. → 가. → 1) → 가) …), and Gyeonggi Provincial Office of Education's guide 「한 곳에 정리한 공문서 작성법」 (wrapped lines align to the item's first character, one space after the mark, sub-items indented by two spaces, etc.).
- Measurement: 2,670 Korea.kr press releases from 52 agencies (1,326 with a report section), from which per-agency marks, fonts, blank lines and cover-table values were derived.
- Rule documents: [press release format rules](korean_report_hwpx/refs/보도자료_서식_규칙.md), [report format rules](korean_report_hwpx/refs/보고서_서식_규칙.md). Rule values: `rules/`, `rules_report/`; press release cover/contact numbers: `templates/`.
- Source releases are published on Korea.kr under KOGL (공공누리). This repository contains no source files, text or images — only format numbers.
- Counts: format rules (marks, fonts, blank lines, report sections) come from a full parse of all 2,670 collected releases; body-text measurement and page settings use 2,667 of the same releases.

</details>

<details>
<summary><b>Format basis (page settings)</b></summary>

Every document type (report, press release, draft approval document) uses A4 (210×297 mm, HWPUNIT 59528×84188) as the editing page, with left/right margins 20 mm (HWPUNIT 5669), top/bottom margins 15 mm (HWPUNIT 4252), header/footer 10 mm (HWPUNIT 2835), and gutter 0 as the default. The text width is width − left − right = 48190 (HWPUNIT, 170 mm); a table (`<hp:tbl>`) never exceeds the text width.

- Basis: of 2,667 Korea.kr press releases (52 central agencies) measured, 2,640 used A4 with 20 mm left/right margins, and 1,817 used top 15 mm / bottom 15 mm / header 10 mm / footer 10 mm (the most common combination). Ministry of Science and ICT: 100 of 118; Ministry of the Interior and Safety: 120 of 135.
- When an agency template (`templates/<agency>.json`, `page`) exists, its most common values (agency value) are used; if the sample is fewer than 10 documents, the common default is used. Agency values, with their basis, are recorded in `korean_report_hwpx/rules/_쪽설정.json` under `기관값`.
- Draft approval documents use the same common values per Art. 7⑥ of the Regulation on Administrative Business Operation and Innovation (page size A4).
- Rule file: `korean_report_hwpx/rules/_쪽설정.json`.

</details>

<details>
<summary><b>Authorship (Solar Pro 4, Claude, Codex) and review (Codex, Claude)</b></summary>

- Code: the first releases (0.1.0–0.2.1) were written with Anthropic Claude. From 0.3.0 to 0.5.1 (October–November 2026), Upstage Solar Pro 4 (Solar Code CLI) wrote the feature skeletons and Claude fixed and tested them. Since then Claude and OpenAI Codex write new features, fixes and cleanups.
- AI at run time: this server calls no generative AI. Your AI writes the text; the server only gives writing rules, checks the structure and builds the file.
- Code review: a model other than the one that wrote the change reviews it. OpenAI Codex does this; when Codex wrote the change or is unavailable, a Claude model other than the author reviews it in a fresh session. Google Antigravity also reviewed in December 2026. Until early December 2026, CodeSolar, a Solar Pro 4-based PR review tool (since discontinued), did the review.
- Merge conditions: the review passes and the full test suite passes. Changes that should not alter behavior are merged only when tool output and generated files match the previous version.
- Answer keys and sources: format values come from measurements of original Korea.kr policy-briefing press releases and the Regulation on the Operation and Innovation of Administrative Affairs; page-count test answers come from documents measured in Hancom Office Hangul.
- Per-version changes are in the [CHANGELOG](CHANGELOG.md).

</details>

<details>
<summary><b>Notes and data transmission</b></summary>

- Output is a draft. Check it in Hangul before use.
- Line ends (e.g. a one- or two-character last line) are fitted from estimated glyph widths, so some may remain. With **macOS + Hancom Office Hangul**, `polish=True` reads the real line layout and re-chooses spacing per paragraph (Hangul windows open several times; takes minutes).
- Fonts render with whatever is installed; missing fonts (e.g. 휴먼명조, HY헤드라인M) are substituted.
- Draft approval documents / official notices (기안문·시행문) are supported with `doc_type="official"` (별지 제1호서식, rules_official/_공통.json). Item numbers (1.→가.→1)→가)→(1)→(가)) are assigned by the server; do not write numbers yourself. Dates are normalized from YYYY-MM-DD / YYYY.MM.DD to YYYY. MM. DD.
- Everything is local. This server calls no external API and sends neither drafts nor output files anywhere.
- Structuring the draft is done by the AI you use; check that service's own data policy.

</details>

MIT © 2026 Upstage · Created by Mia(윤승미)
