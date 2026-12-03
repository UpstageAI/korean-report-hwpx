import io
import zipfile

import pytest

from korean_report_hwpx import server
from korean_report_hwpx.engine import zip_limits
from korean_report_hwpx.engine.compose import Composer
from korean_report_hwpx.engine.hwpx_doc import Hwpx
from scripts import extract_appx_head, extract_layout


@pytest.fixture
def output(tmp_path, monkeypatch):
    root = tmp_path / "저장"
    root.mkdir()
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(root))
    monkeypatch.chdir(tmp_path / "저장")
    return root


def build(path, **kwargs):
    return server.build_document({"title": "저장 확인"}, "civil_reply", out_path=str(path), **kwargs)


def test_rejects_outside_parent_and_wrong_extension(output):
    for path in (output.parent / "밖.hwpx", "하위/../문서.hwpx", "문서.txt"):
        with pytest.raises(ValueError, match="저장 폴더"):
            build(path)
    assert list(output.iterdir()) == []
    assert not (output.parent / "밖.hwpx").exists()


@pytest.mark.parametrize("suffix", [".hwpx", ".json", ".md", ".hwpx.polish.json"])
def test_rejects_linked_output_before_writing(output, suffix):
    outside = output.parent / "원본"
    outside.write_text("유지", encoding="utf-8")
    (output / ("문서" + suffix)).symlink_to(outside)
    with pytest.raises(ValueError, match="저장 폴더"):
        build("문서.hwpx", export_markdown=True, polish=suffix.endswith(".polish.json"))
    assert outside.read_text(encoding="utf-8") == "유지"
    assert len(list(output.iterdir())) == 1


def test_rejects_linked_directory(output):
    (output / "연결").symlink_to(output.parent, target_is_directory=True)
    with pytest.raises(ValueError, match="저장 폴더"):
        build("연결/문서.hwpx")
    assert not (output.parent / "문서.hwpx").exists()


def test_saves_and_overwrites_valid_hwpx(output):
    target = output / "하위" / "문서.hwpx"
    target.parent.mkdir()
    target.write_text("덮어쓸 파일", encoding="utf-8")
    result = build("하위/문서", export_markdown=True)
    assert result["hwpx"] == str(target)
    assert target.with_suffix(".json").is_file()
    assert target.with_suffix(".md").is_file()
    assert "저장 확인" in Hwpx(target).section


def test_image_requires_allowed_location_extension_and_signature(output, monkeypatch):
    work = output.parent / "작업"
    work.mkdir()
    monkeypatch.chdir(work)
    png_header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    outside = output.parent / "그림.png"
    outside.write_bytes(png_header)
    (work / "연결.png").symlink_to(outside)
    (work / "가짜.png").write_bytes(b"plain text")
    (work / "그림.txt").write_bytes(png_header)
    (work / "작업.png").write_bytes(png_header)
    (output / "저장.png").write_bytes(png_header)
    composer = Composer("행정안전부")

    for path in (outside, "연결.png", "가짜.png", "그림.txt"):
        with pytest.raises(ValueError, match="그림 파일"):
            composer.add_image(path)
    assert composer.add_image("작업.png")[1:] == (1, 1)
    assert composer.add_image(output / "저장.png")[1:] == (1, 1)


@pytest.mark.parametrize("read", [Hwpx, extract_appx_head.measure, lambda path: extract_layout.extract("", {}, path)])
def test_rejects_small_zip_that_expands_past_entry_limit(tmp_path, monkeypatch, read):
    monkeypatch.setattr(zip_limits, "MAX_ENTRY_BYTES", 64 * 1024)
    path = tmp_path / "압축.hwpx"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Contents/section0.xml", b"x" * (64 * 1024 + 1))
    assert path.stat().st_size < 1024
    with pytest.raises(ValueError, match="크기 제한"):
        read(path)


def test_rejects_too_many_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(zip_limits, "MAX_ENTRIES", 2)
    path = tmp_path / "항목.hwpx"
    with zipfile.ZipFile(path, "w") as archive:
        for name in ("a", "b", "c"):
            archive.writestr(name, b"")
    with pytest.raises(ValueError, match="항목 수"):
        Hwpx(path)


def test_checks_total_bytes_from_stream_even_if_declared_sizes_are_smaller(monkeypatch):
    monkeypatch.setattr(zip_limits, "MAX_ENTRY_BYTES", 4)
    monkeypatch.setattr(zip_limits, "MAX_TOTAL_BYTES", 6)

    class Archive:
        def infolist(self):
            return [zipfile.ZipInfo("first"), zipfile.ZipInfo("second")]

        def open(self, entry):
            return io.BytesIO(b"1234")

    with pytest.raises(ValueError, match="전체 크기"):
        zip_limits.read_entries(Archive())
