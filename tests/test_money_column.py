"""금액 열 맞춤: 실측 다수인 오른쪽, 기관값이 다르면 그 값. 작은 수·날짜 열은 가운데 그대로."""
import re
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import plans


def aligns(tmp_path, monkeypatch, body, **kw):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path))
    path = server.build_document({"title": "가상 보고", "date": "2026. 1. 5.", "dept": "가상과", "body": body}, "report", **kw)["hwpx"]
    with zipfile.ZipFile(path) as z:
        section, header = z.read("Contents/section0.xml").decode(), z.read("Contents/header.xml").decode()
    para = dict(re.findall(r'<hh:paraPr id="(\d+)".*?<hh:align horizontal="(\w+)"', header, re.S))
    out = {}
    for row, cell in [(r, c) for r in re.findall(r"<hp:tr>.*?</hp:tr>", section, re.S) for c in re.findall(r"<hp:tc .*?</hp:tc>", r, re.S)]:
        r, c = re.search(r'colAddr="(\d+)" rowAddr="(\d+)"', cell).groups()[::-1]
        out[int(r), int(c)] = para[re.search(r'paraPrIDRef="(\d+)"', cell)[1]]
    return out


def table(*rows):
    return [{"type": "l1", "text": "예산을 집행함"}, {"type": "table", "rows": [list(r) for r in rows]}]


def test_settlement_amounts_right_rate_center(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, [{"type": "settlement", "unit": "천원", "items": [
        {"item": "강사료", "budget": 1800, "spent": 1800}, {"item": "교재비", "budget": 600, "spent": 580}]}])
    for row in (1, 2, 3):
        assert [a[row, c] for c in range(5)] == ["CENTER", "RIGHT", "RIGHT", "CENTER", "RIGHT"]
    assert {a[0, c] for c in range(5)} == {"CENTER"}   # 머리는 가운데


def test_small_numbers_and_dates_stay_center(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, table(["구분", "횟수", "날짜"], ["교육", "3", "2026. 1. 5."], ["점검", "12", "2026. 2. 5."]))
    assert set(a.values()) == {"CENTER"}


def test_dash_follows_its_money_column(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, table(["구분", "올해"], ["가", "1,200"], ["나", "-"], ["다", "3,400"]))
    assert [a[r, 1] for r in (1, 2, 3)] == ["RIGHT"] * 3


def test_mixed_text_column_is_not_money(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, table(["구분", "근거"], ["가", "1,200"], ["나", "3,400"], ["다", "협의 중"], ["라", "미정"]))
    assert {a[r, 1] for r in range(1, 5)} == {"CENTER"}


@pytest.mark.parametrize("ministry, align", [("행정안전부", "RIGHT"), ("국세청", "CENTER")])
def test_agency_majority(ministry, align, tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, table(["구분", "예산액"], ["가", "1,200"], ["나", "3,400"]), ministry=ministry)
    assert a[1, 1] == a[2, 1] == align


def test_plan_budget(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, plans.expand({"body": [{"type": "budget", "unit": "원", "items": [{"item": "다과비", "basis": "5,000원×20명", "amount": 100000}]}]})[0]["body"])
    assert a[1, 2] == a[2, 2] == "RIGHT"


def test_small_total_column_stays_center(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, table(["구분", "합계"], ["가", "12"], ["나", "8"]))
    assert a[1, 1] == a[2, 1] == "CENTER"


def test_merged_cells_with_money(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, [{"type": "l1", "text": "예산을 집행함"}, {"type": "table", "rows": [
        [{"text": "구분", "merge": {"col": 2}}, "", "예산액"], [{"text": "가", "merge": {"row": 2}}, "강사료", "1,800"], ["", "교재비", "600"]]}])
    assert a[1, 2] == a[2, 2] == "RIGHT" and a[1, 1] == "CENTER"


def test_merged_money_head(tmp_path, monkeypatch):
    a = aligns(tmp_path, monkeypatch, [{"type": "l1", "text": "예산을 집행함"}, {"type": "table", "rows": [
        ["구분", {"text": "예산액", "merge": {"col": 2}}, ""], ["가", "1,800", "2,000"], ["나", "600", "1,700"]]}])
    assert {a[r, c] for r in (1, 2) for c in (1, 2)} == {"RIGHT"}
