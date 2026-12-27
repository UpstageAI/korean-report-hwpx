from types import SimpleNamespace
from unicodedata import normalize
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from korean_report_hwpx.engine import hancom


@pytest.fixture
def run_command(monkeypatch):
    run = Mock()
    monkeypatch.setattr(hancom.subprocess, "run", run)
    now = 0.0

    def sleep(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(hancom, "time", SimpleNamespace(time=lambda: now, sleep=sleep))
    return run


@pytest.mark.parametrize(("output", "seconds"), [('"HIDIdleTime" = 4250000000', 4.25), ("", 0)])
def test_idle_seconds_reads_hid_time(run_command, output, seconds):
    run_command.return_value.stdout = output
    assert hancom.idle_seconds() == seconds
    run_command.assert_called_once_with(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True)


@pytest.mark.parametrize(("remaining", "closed"), [(", ", True), ("열린 문서", False)])
def test_close_docs_checks_remaining_windows(monkeypatch, run_command, remaining, closed):
    monkeypatch.setattr(hancom, "running", lambda: True)
    monkeypatch.setattr(hancom, "window_names", Mock(side_effect=["열린 문서", remaining]))
    assert hancom.close_docs(limit=1) is closed
    run_command.assert_called_once_with(
        ["osascript", "-e", f'tell application "{hancom.APP}" to activate',
         "-e", "delay 0.8", "-e", hancom.MENU % "문서 닫기"],
        capture_output=True, text=True,
    )


@pytest.mark.parametrize(("front", "opened"), [(hancom.APP, True), ("Finder", False)])
def test_open_front_requires_matching_front_window(monkeypatch, run_command, tmp_path, front, opened):
    path = tmp_path / "교육 계획.hwpx"
    monkeypatch.setattr(hancom, "running", lambda: True)
    monkeypatch.setattr(hancom, "close_docs", lambda: True)
    monkeypatch.setattr(hancom, "window_names", lambda: normalize("NFD", path.name))
    monkeypatch.setattr(hancom, "front_name", lambda: front)
    assert hancom.open_front(path, timeout=2) is opened
    assert [call.args[0] for call in run_command.call_args_list] == [
        ["open", "-a", hancom.APP, str(path)],
        ["osascript", "-e", f'tell application "{hancom.APP}" to activate'],
    ]


def test_open_front_stops_if_a_document_stays_open(monkeypatch, run_command, tmp_path):
    monkeypatch.setattr(hancom, "running", lambda: True)
    monkeypatch.setattr(hancom, "close_docs", lambda: False)
    with pytest.raises(RuntimeError, match="한글 문서가 닫히지 않음"):
        hancom.open_front(tmp_path / "new.hwpx")
    run_command.assert_not_called()


@pytest.mark.parametrize("has_lines", [True, False])
def test_layout_reads_saved_line_segments(monkeypatch, run_command, tmp_path, has_lines):
    path = tmp_path / "layout.hwpx"
    path.touch()
    section = '<hp:lineseg textpos="0"/>' if has_lines else "<hp:p/>"

    def save(script):
        assert script == hancom.MENU % "저장하기"
        with ZipFile(path, "w") as package:
            package.writestr("Contents/section0.xml", section)

    monkeypatch.setattr(hancom, "osa", save)
    monkeypatch.setattr(hancom, "wait_idle", lambda: None)
    open_front = Mock(side_effect=[False, True])
    close_docs = Mock(return_value=True)
    monkeypatch.setattr(hancom, "open_front", open_front)
    monkeypatch.setattr(hancom, "close_docs", close_docs)
    if has_lines:
        assert hancom.layout(path, tries=2) == section
    else:
        with pytest.raises(RuntimeError, match="한글 줄 배치를 얻지 못함"):
            hancom.layout(path, tries=2)
    assert [call.args[0] for call in open_front.call_args_list] == [path.resolve(), path.resolve()]
    assert close_docs.call_count == 2
    run_command.assert_not_called()
