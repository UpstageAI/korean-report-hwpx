"""동작 보존 확인용 스냅숏: 코드 구조를 바꾸기 전과 뒤에 한 번씩 돌려 결과가 같은지 견준다.

    python scripts/behavior_snapshot.py before.json     # 바꾸기 전
    python scripts/behavior_snapshot.py after.json      # 바꾼 뒤
    python scripts/behavior_snapshot.py --compare before.json after.json

담는 것: 도구 목록·설명·입력 스키마, 작성 안내와 규칙, 점검 결과, 문서 종류·기관별로 만든 HWPX 안 XML과 .md의 해시,
받은 파일 읽기·고치기 결과. 입력은 tests/의 가상 원고와 안내의 예시만 쓴다. 표 ID 같은 무작위 값은 호출마다 씨앗을 고정한다.
한글 프로그램은 띄우지 않는다(자간 다듬기 길은 만들기만).
"""
import asyncio
import glob
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def compare(before, after):
    a, b = (json.loads(Path(p).read_text("utf-8")) for p in (before, after))
    different = [key for key in sorted(set(a) | set(b)) if a.get(key) != b.get(key)]
    print(f"항목 {len(a)} / {len(b)}, 다른 것 {len(different)}")
    for key in different[:30]:
        print(" ", key, "|", str(a.get(key))[:150], "→", str(b.get(key))[:150])
    return 1 if different else 0


def snapshot(out_path):
    sys.path[:0] = [str(REPO), str(REPO / "tests")]
    work = Path(tempfile.mkdtemp(prefix="hwpx_snapshot_"))
    os.environ["KOREAN_REPORT_HWPX_OUT_DIR"] = str(work)
    from korean_report_hwpx import doctypes, server
    from korean_report_hwpx.engine import polish
    import sample_official
    import sample_release
    import sample_report

    polish.IS_MAC = False
    result = {}

    def plain(value):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        return text.replace(str(work), "<OUT>").replace(os.path.realpath(work), "<OUT>").replace(str(REPO), "<REPO>")

    def digest(path):
        if not path.endswith(".hwpx"):
            return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
        with zipfile.ZipFile(path) as package:
            return {name: hashlib.sha1(package.read(name)).hexdigest()[:12] for name in sorted(package.namelist())}

    def files(key, value, tag=""):
        if isinstance(value, dict):
            for name, item in value.items():
                if name != "structure":
                    files(key, item, f"{tag}/{name}")
        elif isinstance(value, list):
            for index, item in enumerate(value[:40]):
                files(key, item, f"{tag}/{index}")
        elif isinstance(value, str) and value.startswith(str(work)) and os.path.isfile(value):
            result[f"{key}#{tag}"] = digest(value)

    def call(key, function, *args, **kwargs):
        random.seed(key)
        try:
            value = function(*args, **kwargs)
        except Exception as error:   # 입력 오류 문구도 견줄 대상이다
            result[key] = f"예외 {type(error).__name__}: {plain(str(error))[:600]}"
            return None
        result[key] = plain(value)
        files(key, value)
        return value

    def copy(value):
        return json.loads(json.dumps(value))

    async def meta():
        tools, prompts = await server.mcp.list_tools(), await server.mcp.list_prompts()
        return {"tools": [tool.model_dump() for tool in tools], "prompts": [prompt.model_dump() for prompt in prompts],
                "instructions": server.mcp.instructions}

    result["meta"] = plain(asyncio.run(meta()))
    agencies = sorted(path.stem for path in (REPO / "korean_report_hwpx" / "rules").glob("*.json") if not path.stem.startswith("_"))
    types = ["report", "press_release", "official", "minutes", "annex4", "civil_reply", "plan", "result", "auto"]
    call("list_ministries", server.list_ministries)
    for doc_type in types:
        for agency in ("", agencies[0], agencies[-1]):
            for style in ("standard", "simplified"):
                call(f"guide|{doc_type}|{agency}|{style}", server.get_writing_guide, doc_type, agency, style, True)
        call(f"prompt|{doc_type}", server.writing_guide_prompt, doc_type, "")
    for agency in [""] + agencies:
        for doc_type in ("report", "press_release", "official"):
            call(f"rules|{agency}|{doc_type}", server.get_rules, agency, doc_type)

    documents = []
    for module, doc_type in ((sample_report, "report"), (sample_release, "press_release"), (sample_official, "official")):
        documents += [(f"{module.__name__}.{name}", value, doc_type) for name, value in vars(module).items()
                      if name.isupper() and isinstance(value, dict)]
    for path in sorted(glob.glob(str(REPO / "tests" / "fixtures*" / "*.json"))):
        value = json.loads(Path(path).read_text("utf-8"))
        if isinstance(value, dict) and "body" in value:
            documents.append((os.path.relpath(path, REPO), value, "civil_reply" if "civil" in path else "report"))
    for doc_type in ("minutes", "annex4", "civil_reply", "plan", "result"):
        guide = server.get_writing_guide(doc_type, "", "standard", True)
        documents += [(f"guide.{name}", guide[name], doc_type) for name in guide if name.startswith("example")]

    for index, (name, document, doc_type) in enumerate(documents):
        if doc_type == "press_release":
            targets = agencies
        elif doc_type == "report" and name.startswith("sample"):
            targets = [""] + agencies
        else:
            targets = [""]
        for agency in targets:
            key = f"{name}|{doc_type}|{agency}"
            call("check|" + key, server.check_structure, copy(document), doc_type, "standard", agency)
            call("build|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"b{index}_{agency or 'x'}.hwpx"))
        agency, key = targets[0], f"{name}|{doc_type}"
        made = call("md|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"m{index}.hwpx"), export_markdown=True)
        call("auto|" + key, server.build_document, copy(document), "", agency, str(work / f"a{index}.hwpx"))
        call("polish|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"p{index}.hwpx"), polish=True)
        if doc_type in ("report", "plan", "result"):
            call("simplified|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"s{index}.hwpx"),
                 style="simplified", export_markdown=True)
            call("check_simplified|" + key, server.check_structure, copy(document), doc_type, "simplified", agency)
            call("internal|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"i{index}.hwpx"), report_kind="internal")
            call("one_page|" + key, server.build_document, copy(document), doc_type, agency, str(work / f"o{index}.hwpx"), target_pages=1)
        if not made:
            continue
        source = made["hwpx"]
        call("format|" + key, server.check_official_format, source)
        listing = call("read|" + key, server.read_hwpx, source, "", True, 0, 400) or {}
        call("blanks|" + key, server.read_hwpx, source, "", False, 0, 400, True)
        call("form|" + key, server.read_form, source)
        paragraphs = listing.get("paragraphs") or []
        edits = [{"find": "민원", "replace": "민원(고침)"}]
        if paragraphs:
            edits += [{"id": paragraphs[len(paragraphs) // 2]["id"], "text": "고친 문단"},
                      {"after": paragraphs[-1]["id"], "texts": ["덧붙인 문단 하나", "덧붙인 문단 둘"]}]
        call("edit|" + key, server.edit_hwpx, source, edits, str(work / f"e{index}.hwpx"), True)
        for step, paragraph in enumerate(paragraphs[:: max(1, len(paragraphs) // 8)][:8]):
            call(f"row|{key}|{step}", server.edit_hwpx, source, [{"row_after": paragraph["id"], "rows": [["가", "나", "다"]]}],
                 str(work / f"r{index}_{step}.hwpx"))

    for spec in doctypes.APPEALS:
        example = spec.guide.example("")
        target = work / f"{spec.key}.hwpx"
        call(f"check|appeal|{spec.key}", server.check_structure, example, spec.key)
        result_doc = call(f"build|appeal|{spec.key}", server.build_document, example, spec.key,
                          out_path=str(target), export_markdown=True)
        if result_doc:
            call(f"read|appeal|{spec.key}", server.read_hwpx, str(target))
    call("path|outside_output_root", server.build_document, {}, "objection",
         out_path=str(work.parent / "outside.hwpx"))

    facts = server.PRESS_GUIDE["examples"][0].get("facts") or {"who": "가나다시", "when": "1월 5일", "what": "서비스를 시범 운영한다"}
    for agency in ("", agencies[0], agencies[-1]):
        call(f"draft|{agency}", server.draft_press_structure, copy(facts), agency)
    call("draft|산문", server.draft_press_structure, "산문 문자열", agencies[0])

    Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    shutil.rmtree(work, ignore_errors=True)
    print(f"항목 {len(result)}, 파일 해시 {sum('#' in key for key in result)}, 예외 {sum(str(v).startswith('예외') for v in result.values())}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--compare":
        sys.exit(compare(sys.argv[2], sys.argv[3]))
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    snapshot(sys.argv[1])
