"""표의 금액 열 맞춤 실측 (유지보수용, 공개판 실행에는 필요 없음). 작성 Mia(윤승미)

원본 보도자료 HWPX(공개판에 포함하지 않음)의 표에서 숫자 열의 문단 정렬만 센다. 본문은 담지 않는다.
- 숫자 열: 숫자만 든 칸이 셋 이상이고, 글이 있는 칸(머리 하나를 뺀)의 70% 이상인 열. 가로로 합친 칸은 뺀다.
- 금액 열: 숫자 열 가운데 천 단위 쉼표가 있는 칸이 둘 이상인 열. 나머지는 작은 수(횟수·인원 등) 열로 따로 센다.
- 기관마다 최대 60건. 금액 열이 5개 이상인 기관 가운데 오른쪽이 가장 많은 값이 아닌 기관만 rules/_금액열정렬.json 에 적는다.

사용: python scripts/extract_number_align.py <pool2 폴더> [--write]
"""
import collections as C
import json
import random
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NUMBER = re.compile(r"[△▲\-−+]?\s*\d[\d,]*(\.\d+)?\s*((백만|천|만|억)?\s?원)?")
COMMA = re.compile(r"\d,\d{3}")


def local(element):
    return element.tag.rsplit("}", 1)[-1]


def columns(path):
    """(금액 열인지, 가장 많은 정렬) 목록."""
    with zipfile.ZipFile(path) as z:
        header = z.read("Contents/header.xml").decode()
        aligns = dict(re.findall(r'<hh:paraPr id="(\d+)".*?<hh:align horizontal="(\w+)"', header, re.S))
        sections = [ET.fromstring(z.read(n)) for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
    out = []
    for table in (t for section in sections for t in section.iter() if local(t) == "tbl"):
        cols = C.defaultdict(list)
        for cell in (c for row in table if local(row) == "tr" for c in row if local(c) == "tc"):
            parts = {local(x): x for x in cell}
            text = "".join(x.text or "" for x in cell.iter() if local(x) == "t").strip()
            para = next((p for p in cell.iter() if local(p) == "p"), None)
            if text and para is not None and parts["cellSpan"].get("colSpan") == "1":
                cols[parts["cellAddr"].get("colAddr")].append((text, aligns.get(para.get("paraPrIDRef"))))
        for cells in cols.values():
            numbers = [a for t, a in cells if NUMBER.fullmatch(t)]
            if len(numbers) >= 3 and len(numbers) >= 0.7 * (len(cells) - 1):
                out.append((sum(bool(COMMA.search(t)) for t, _ in cells) >= 2, C.Counter(numbers).most_common(1)[0][0]))
    return out


def main(src, write):
    random.seed(5)
    files = C.defaultdict(list)
    for line in (Path(src) / "_meta.jsonl").read_text("utf-8").splitlines():
        item = json.loads(line)
        files[item["org"]] += [Path(src) / f[0] for f in item.get("files") or []]
    docs, total, by = 0, {True: C.Counter(), False: C.Counter()}, C.defaultdict(lambda: {True: C.Counter(), False: C.Counter()})
    for org, paths in sorted(files.items()):
        for path in random.sample(paths, min(60, len(paths))):
            try:
                found = columns(path)
            except (KeyError, OSError, ValueError, ET.ParseError, zipfile.BadZipFile):
                continue
            docs += 1
            for money, align in found:
                total[money][align] += 1
                by[org][money][align] += 1
    print("문서", docs, "금액 열", dict(total[True]), "작은 수 열", dict(total[False]))
    top = {money: {org: c[money].most_common(1)[0][0] for org, c in by.items() if sum(c[money].values()) >= 5} for money in (True, False)}
    for money, name in ((True, "금액"), (False, "작은 수")):
        print(name, "기관", C.Counter(top[money].values()))
    out = {"_설명": f"표의 금액 열(천 단위 쉼표가 있는 숫자 열) 맞춤. 정책브리핑 보도자료 {docs:,}건의 금액 열 {sum(total[True].values()):,}개를 세어 정한 값. 가장 많은 값이 기본과 다른 기관만 적는다(열 5개 이상).",
           "align": {"default": "RIGHT", **{org: a for org, a in sorted(top[True].items()) if a != "RIGHT"}}}
    print(json.dumps(out, ensure_ascii=False))
    if write:
        (ROOT / "korean_report_hwpx/rules/_금액열정렬.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1], "--write" in sys.argv)
