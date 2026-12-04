import json
from pathlib import Path

from korean_report_hwpx.server import build_document
from test_reply_evidence_status import review_pages


def test_civil_citation_roundtrip(tmp_path):
    fixture = Path(__file__).with_name("fixtures") / "civil_reply.json"
    manuscript = fixture.read_text(encoding="utf-8")
    article = "「민원 처리에 관한 법률 시행령」 제14조"
    editions = (("2024-04-01", "3쪽 5행"), ("2025-09-15", "8쪽 2행"))

    saved = {}
    for as_of, location in editions:
        draft = json.loads(manuscript)
        basis, = (block for block in draft["body"] if block.get("role") == "basis")
        basis["evidence"] = {"as_of": as_of, "source": f"합성 원문 {location}"}
        result = build_document(draft, "civil_reply", out_path=str(tmp_path / f"{as_of}.hwpx"))
        saved[as_of] = result["hwpx"]

    for as_of, location in editions:
        public, review = review_pages(saved[as_of])
        assert any(article in line for line in public)
        assert review[0].startswith(f"근거 1  {article}에 따른")
        assert review[1:3] == [f"출처  합성 원문 {location}", f"기준일  {as_of}"]

        text = "\n".join(public + review)
        for other_date, other_location in editions:
            if other_date != as_of:
                assert other_date not in text
                assert other_location not in text
