"""JSON 공문형 서식 로딩과 요청 단위 서식 고정."""
import json
import logging
import os
import re
from contextvars import ContextVar
from functools import lru_cache, wraps
from pathlib import Path

BUILTIN_DIR = Path(__file__).resolve().parent / "rules_letters"
LETTERS_DIR_ENV = "KOREAN_REPORT_HWPX_LETTERS_DIR"
_RESERVED = {"auto", "report", "press_release", "official", "press", "form"}
_LOG = logging.getLogger(__name__)
_current = ContextVar("letter_forms", default=None)


def normalize_name(name):
    return name.strip().lower().replace("-", "_")


def _nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


@lru_cache(maxsize=256)
def _read(path, mtime_ns, size, inode):
    # 파일 수정과 원자적 교체가 모두 캐시 키를 바꾼다.
    form = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(form, dict):
        raise ValueError("서식은 JSON 객체여야 합니다.")
    kind = form.get("doc_type")
    if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", kind) or kind in _RESERVED:
        raise ValueError("doc_type은 예약어가 아닌 영문 소문자 ID여야 합니다.")
    for key in ("label", "when", "basis"):
        if not _nonempty_text(form.get(key)):
            raise ValueError(f"{key}에 문구를 입력하세요.")
    if re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', form["label"]):
        raise ValueError("label에 파일 이름으로 쓸 수 없는 문자가 있습니다.")
    for key in ("guide", "aliases"):
        values = form.get(key, [] if key == "aliases" else None)
        if not isinstance(values, list) or not all(map(_nonempty_text, values)) or (key == "guide" and not values):
            raise ValueError(f"{key}는 문구의 배열이어야 합니다.")
    roles = form.get("required_roles")
    if not isinstance(roles, list) or not all(
        isinstance(item, dict) and all(_nonempty_text(item.get(key)) for key in ("role", "label"))
        for item in roles
    ):
        raise ValueError("required_roles는 role과 label을 갖는 객체의 배열이어야 합니다.")
    if not isinstance(form.get("example"), dict):
        raise ValueError("example은 구조 JSON 객체여야 합니다.")
    return form


def _load():
    forms = {}
    external = os.environ.get(LETTERS_DIR_ENV)
    folders = [BUILTIN_DIR]
    if external:
        folders.append(Path(external).expanduser().absolute())
    for folder in folders:
        for path in sorted(folder.glob("*.json")):
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                form = _read(path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
            except (OSError, ValueError) as error:
                _LOG.warning("공문형 서식 %s을 읽을 수 없습니다: %s", path, error)
                continue
            forms[form["doc_type"]] = form
    return forms


def current():
    forms = _current.get()
    return _load() if forms is None else forms


def snapshot(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if _current.get() is not None:
            return function(*args, **kwargs)
        snapshot_handle = _current.set(_load())
        try:
            return function(*args, **kwargs)
        finally:
            _current.reset(snapshot_handle)

    return wrapped
