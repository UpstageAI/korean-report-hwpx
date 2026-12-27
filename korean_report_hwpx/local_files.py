"""로컬 문서 저장과 그림 읽기에 쓰는 파일 경로 검사."""

import os
from pathlib import Path

from . import settings
from .http_security import IMAGE_SIGNATURES, _open_regular


def output_root():
    return Path(settings.get("out_dir") or Path.home() / "korean-report-hwpx").expanduser()


def _inside(path, root):
    # 입력 경로와 링크를 따라간 경로가 모두 허용 폴더에 있어야 한다.
    return (
        path.is_relative_to(root)
        and path.resolve().is_relative_to(root.resolve())
    )


def output_path(root, value, fallback):
    message = "저장 폴더 안의 .hwpx 파일을 지정해 주세요. 경로에 '..'을 넣을 수 없습니다."
    try:
        path = Path(value or fallback).expanduser()
        if ".." in path.parts or "\x00" in str(path) or (os.sep != "\\" and "\\" in str(path)):
            raise ValueError
        if not path.is_absolute():
            path = root / path
        if not _inside(path, root):
            if value and Path(value).expanduser().is_absolute():
                message += f" 저장 폴더는 {root.absolute()}입니다. KOREAN_REPORT_HWPX_OUT_DIR로 바꿀 수 있습니다."
            raise ValueError
        if value and (path == root or path.is_dir() or str(value).endswith(("/", os.sep))):
            path = path / fallback
        elif not path.suffix:
            path = path.with_suffix(".hwpx")
        check_output(path, root, {".hwpx"})
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    except (OSError, RuntimeError, ValueError):
        raise ValueError(message) from None


def check_output(path, root, extensions):
    try:
        if path.suffix.lower() not in extensions or not _inside(path, root):
            raise ValueError
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise ValueError("저장 폴더 안의 일반 파일을 지정해 주세요. 다른 파일을 가리키는 링크에는 저장할 수 없습니다.") from None


# 고해상도 로고와 본문 삽화를 허용하면서 그림 한 장의 메모리 사용을 제한한다.
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def image_bytes(value):
    try:
        path = Path(value).expanduser().absolute()
        signatures = IMAGE_SIGNATURES[path.suffix.lower()]
        if ".." in path.parts or not any(
            _inside(path, root) for root in (Path.cwd(), output_root().absolute())
        ):
            raise ValueError
        stream, info = _open_regular(path.resolve(strict=True))
        with stream:
            if info.st_size > MAX_IMAGE_BYTES:
                raise ValueError
            header = stream.read(24)
            if not header.startswith(signatures):
                raise ValueError
            if path.suffix.lower() == ".png" and (
                len(header) < 24 or header[12:16] != b"IHDR"
                or not int.from_bytes(header[16:20], "big")
                or not int.from_bytes(header[20:24], "big")
            ):
                raise ValueError
            data = header + stream.read(MAX_IMAGE_BYTES - len(header) + 1)
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError
        return data
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        raise ValueError("작업 폴더나 저장 폴더에 있는 20 MiB 이하의 PNG·JPEG·GIF·BMP 그림 파일을 지정해 주세요.") from None
