"""응답 꼬리 규칙: 같은 긴 문장(60자 이상)을 여러 도구 응답에 되풀이해 붙이지 않는다.

도구마다 문서 종류별 표본을 로컬 모드와 HTTP 모드(다운로드 링크·안내가 붙는 모드)에서 각각 실제로 불러, 문서 본문(text·md·structure 등)을 뺀 응답 글을 문장으로 나눈다.
같은 문장이 표본 응답의 5분의 1 이상에 나오면 실패한다. 안내·경고·다음 할 일 같은 꼬리 글이
모든 응답에 붙어 모델이 읽는 글자를 늘리는 것을 막는다(세법 MCP와 같은 기준).
"""
import json
import re
import uuid
from collections import Counter

import pytest

from korean_report_hwpx import doctypes, http_security, server

import sample_official
import sample_release
import sample_report

TYPES = ("report", "press_release", "official", "minutes", "annex4", "civil_reply", "plan", "result")
# 응답에 실린 문서 자체(본문·구조·변환본·예시)는 꼬리가 아니다.
BODY_KEYS = {"text", "md", "structure", "schema", "before", "after", "본문", "원문"}


def _long_sentences(value):
    if isinstance(value, str):
        # URL을 뺀 문장 단위로 센다. 60자 미만의 꼬리는 매번 반복돼도 이 시험에 잡히지 않는다.
        for line in re.split(r"(?<=[.!?。！？])\s+|\n+", value):
            sentence = " ".join(re.sub(r"https?://\S+", "", line).split())
            if len(sentence) >= 60:
                yield sentence
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in BODY_KEYS and not str(key).startswith("example"):
                yield from _long_sentences(item)
    elif isinstance(value, list):
        for item in value:
            yield from _long_sentences(item)


def _copy(value):
    return json.loads(json.dumps(value))


def _documents():
    yield sample_report.SAMPLE_REPORT, "report"
    yield sample_release.SAMPLE, "press_release"
    yield sample_official.SAMPLE_OFFICIAL, "official"
    yield sample_official.SAMPLE_INTERNAL, "official"
    for doc_type in ("minutes", "annex4", "civil_reply", "plan", "result"):
        guide = server.get_writing_guide(doc_type, "", "standard", True)
        yield next(guide[name] for name in guide if name.startswith("example")), doc_type
    for spec in doctypes.APPEALS:
        yield spec.guide.example(""), spec.key


def _responses(work):
    yield server.list_ministries()
    for doc_type in TYPES:
        yield server.get_writing_guide(doc_type)
    for ministry, doc_type in (("", "report"), ("과학기술정보통신부", "press_release"), ("", "official")):
        yield server.get_rules(ministry, doc_type)
    for index, (document, doc_type) in enumerate(_documents()):
        agency = "과학기술정보통신부" if doc_type == "press_release" else ""
        yield server.check_structure(_copy(document), doc_type, "standard", agency)
        made = server.build_document(_copy(document), doc_type, agency, work(f"t{index}"))
        yield made
        source = made["hwpx"]
        yield server.check_official_format(source)
        listing = server.read_hwpx(source)
        yield listing
        yield server.read_hwpx(source, blanks=True)
        form = server.read_form(source)
        yield form
        empty = [field["id"] for field in form["fields"] if field["value"] == ""]
        if empty:
            yield server.fill_form(source, {empty[0]: "가나다"}, work(f"f{index}"))
        paragraphs = listing["paragraphs"]
        yield server.edit_hwpx(source, [{"id": paragraphs[len(paragraphs) // 2]["id"], "text": "고친 문단"}],
                               work(f"e{index}"), True)
    facts = server.PRESS_GUIDE["examples"][0]["facts"]
    for agency in ("개인정보보호위원회", "과학기술정보통신부", "경찰청"):
        yield server.draft_press_structure(_copy(facts), agency)


@pytest.fixture(params=["local", "http"])
def work(request, tmp_path):
    """로컬(stdio) 모드는 tmp_path 아래에, HTTP 모드는 기본 저장 폴더 바로 아래에 저장한다(download_url·안내가 붙음)."""
    if request.param == "local":
        yield lambda name: str(tmp_path / f"{name}.hwpx")
        return
    prefix = uuid.uuid4().hex[:8]
    token = http_security.current_http.set(http_security.Downloads("https://files.example", server.out_dir().resolve()))
    try:
        yield lambda name: f"tail_{prefix}_{name}.hwpx"
    finally:
        http_security.current_http.reset(token)


def test_long_sentences_repeat_in_fewer_than_one_fifth_of_responses(work):
    counts = Counter()
    total = 0
    notices = 0
    for response in _responses(work):
        if isinstance(response, str):
            response = json.loads(response)
        counts.update(set(_long_sentences(response)))
        notices += isinstance(response, dict) and "안내" in response
        total += 1
    assert total >= 100
    # HTTP 모드에서는 만든 문서마다 download_url과 '안내'가 붙는다(그 꼬리도 세었는지 확인).
    assert (notices > 0) == work("x").startswith("tail_")
    repeated = {sentence: n for sentence, n in counts.items() if 5 * n >= total}
    assert not repeated, (total, repeated)


def test_repeated_tail_is_caught():
    # 같은 꼬리를 모든 응답에 붙이면 잡히는지(시험이 비어 있지 않은지) 확인한다.
    tail = "이 결과는 참고용이며 실제로 제출하기 전에는 받을 기관의 담당자에게 서식과 기재 요령을 꼭 다시 확인하시기 바랍니다. 감사합니다."
    counts = Counter()
    for response in ({"warnings": [tail]}, {"next": tail}, {"ok": True}):
        counts.update(set(_long_sentences(response)))
    assert counts[tail.split(". ")[0] + "."] == 2
    assert not list(_long_sentences({"text": tail, "md": tail, "example_civil": tail}))
