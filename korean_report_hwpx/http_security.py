"""Filesystem and request boundaries for the HTTP transport."""

import logging
import os
import re
import secrets
import stat
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import quote, urlsplit

from anyio import to_thread
from mcp.server.transport_security import TransportSecuritySettings

from . import settings as app_settings

current_http = ContextVar("current_http", default=None)
DOWNLOAD_TTL = 300
DOWNLOAD_LIMIT = 1024
IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".bmp": (b"BM",),
}


class DownloadAccessFilter(logging.Filter):
    """Remove the token, filename and query from Uvicorn's access log."""

    def filter(self, record):
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and str(args[2]).startswith("/files/"):
            record.args = (*args[:2], "/files/[redacted]", *args[3:])
        return True


def _file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _open_regular(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    stream = os.fdopen(fd, "rb")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("일반 파일만 허용")
    except (OSError, ValueError):
        stream.close()
        raise
    return stream, info


def _read_asset(value, full):
    configured = app_settings.get("asset_dir")
    try:
        if not configured:
            raise ValueError
        root = Path(configured).expanduser().resolve(strict=True)
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = root / path
        signatures = IMAGE_SIGNATURES[path.suffix.lower()]
        if path.is_symlink():
            raise ValueError
        path = path.resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError
        stream, info = _open_regular(path)
        with stream:
            maximum = 5 * 1024 * 1024
            if info.st_size > maximum:
                raise ValueError
            data = stream.read(maximum + 1 if full else 24)
            if len(data) > maximum or not data.startswith(signatures):
                raise ValueError
            if path.suffix.lower() == ".png" and (
                len(data) < 24 or data[12:16] != b"IHDR"
                or not int.from_bytes(data[16:20], "big") or not int.from_bytes(data[20:24], "big")
            ):
                raise ValueError
        return path, data
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        raise ValueError("이미지는 허용 폴더의 5 MiB 이하 PNG·JPEG·GIF·BMP 파일이어야 함") from None


def asset_path(value):
    return _read_asset(value, full=False)[0]


def asset_bytes(value):
    return _read_asset(value, full=True)


def output_path(root, value, fallback, *, extension=".hwpx"):
    path = Path(value).expanduser() if value else Path(fallback)
    if not path.is_absolute():
        path = root / path
    if path.parent != root or path.suffix.lower() not in ("", extension) or "\\" in path.name:
        raise ValueError(f"out_path는 기본 저장 폴더의 {extension} 파일이어야 함")
    return path.with_suffix(extension) if not path.suffix else path


class Downloads:
    def __init__(self, public_url, out_dir):
        self.public_url = public_url.strip().rstrip("/")
        if self.public_url:
            url = urlsplit(self.public_url)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.query or url.fragment:
                raise ValueError("--public-url은 HTTP(S) 공개 주소여야 함")
        self.out_dir = out_dir
        self.entries = {}
        self.lock = Lock()

    def publish(self, files, path):
        with self.lock:
            for source in files:
                destination = path.parent / source.name
                if destination.is_symlink() or (destination.exists() and not destination.is_file()):
                    raise ValueError("저장 대상은 심볼릭 링크 또는 특수 파일일 수 없음")
            for source in files:
                source.replace(path.parent / source.name)
            return self._issue(path)

    def _issue(self, path):
        if not self.public_url:
            return None
        signature = _file_identity(path.stat())
        now = monotonic()
        token = secrets.token_urlsafe(24)
        self.entries = {key: entry for key, entry in self.entries.items() if entry[2] > now}
        if len(self.entries) >= DOWNLOAD_LIMIT:
            del self.entries[next(iter(self.entries))]
        self.entries[token] = (path, signature, now + DOWNLOAD_TTL)
        return f"{self.public_url}/files/{token}/{quote(path.name, safe='')}"

    def read(self, request_path, head):
        parts = request_path.split("/")
        if len(parts) != 4:
            return None
        _, _, token, name = parts
        if not name or name in (".", "..") or any(c in name for c in ("\\", "\x00")):
            return None
        with self.lock:
            entry = self.entries.get(token)
        if entry is None:
            return None
        path, signature, expiry = entry
        if expiry <= monotonic() or path.name != name:
            return None
        try:
            if path.parent != self.out_dir().resolve() or path.is_symlink():
                return None
            stream, info = _open_regular(path)
            with stream:
                if _file_identity(info) != signature:
                    return None
                body = b"" if head else stream.read(info.st_size + 1)
                if not head and (len(body) != info.st_size or _file_identity(os.fstat(stream.fileno())) != signature):
                    return None
            return name, info.st_size, body
        except (OSError, ValueError, RuntimeError):
            return None


def transport_settings(host, allow_hosts, token):
    if not token and (host.lower() not in {"127.0.0.1", "localhost", "::1"} or allow_hosts):
        raise ValueError("원격 바인드 또는 --allow-host 사용 시 KOREAN_REPORT_HWPX_HTTP_TOKEN 필요")
    allowed = ["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", "[::1]", "[::1]:*"]
    for value in allow_hosts:
        value = value.strip().lower()
        if not value or any(c in value for c in "/\\?#@,") or any(c.isspace() for c in value):
            raise ValueError("--allow-host에는 호스트 또는 호스트:포트를 입력해야 함")
        allowed.append(value)
        if ":" not in value or value.endswith("]"):
            allowed.append(value + ":*")
    return TransportSecuritySettings(enable_dns_rebinding_protection="*" not in allowed,
                                     allowed_hosts=allowed, allowed_origins=[])


def wrap_app(app, settings, token, downloads):
    import hmac

    expected = token.encode() if token else None
    allowed_hosts = set(settings.allowed_hosts)
    private = [(b"cache-control", b"private, no-store"), (b"referrer-policy", b"no-referrer"),
               (b"x-content-type-options", b"nosniff")]

    async def asgi(scope, receive, send):
        if scope["type"] == "http":
            method = scope["method"]
            head = method == "HEAD"

            async def reply(status, body, headers=(), size=None):
                await send({"type": "http.response.start", "status": status,
                            "headers": [(b"content-length", str(len(body) if size is None else size).encode()),
                                        *headers]})
                await send({"type": "http.response.body", "body": b"" if head else body})

            headers = [(name.lower(), value) for name, value in scope.get("headers", ())]
            is_file = scope["path"].startswith("/files/")
            hosts = [value for name, value in headers if name == b"host"]
            if len(hosts) > 1 or (hosts and not re.fullmatch(
                rb"(?:[a-zA-Z0-9_.-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]{1,5})?", hosts[0]
            )):
                return await reply(421, b"invalid host")
            origins = [value for name, value in headers if name == b"origin"]
            if len(origins) > 1 or (origins and not origins[0].strip()):
                return await reply(403, b"invalid origin")
            if hosts:
                headers = [(name, value.lower() if name == b"host" else value) for name, value in headers]
            scope = {**scope, "headers": headers}
            if is_file:
                if settings.enable_dns_rebinding_protection:
                    host = hosts[0].decode("ascii").lower() if hosts else ""
                    hostname, separator, port = host.rpartition(":")
                    if host not in allowed_hosts and not (separator and port.isdigit() and hostname + ":*" in allowed_hosts):
                        return await reply(421, b"invalid host", private)
                    if origins:
                        return await reply(403, b"invalid origin", private)
                if method not in ("GET", "HEAD"):
                    return await reply(405, b"method not allowed", [*private, (b"allow", b"GET, HEAD")])
                file = await to_thread.run_sync(downloads.read, scope["path"], head)
                if file is None:
                    return await reply(404, b"not found", private)
                name, size, body = file
                media_type = b"application/hwp+zip" if name.lower().endswith(".hwpx") else b"text/markdown; charset=utf-8"
                disposition = f"attachment; filename*=UTF-8''{quote(name, safe='')}".encode()
                return await reply(200, body, [*private, (b"content-type", media_type),
                                               (b"content-disposition", disposition)], size)
            if expected:
                auth = [value for name, value in headers if name == b"authorization"]
                scheme, separator, credentials = auth[0].partition(b" ") if len(auth) == 1 else (b"", b"", b"")
                if not (separator and scheme.lower() == b"bearer"
                        and hmac.compare_digest(credentials.strip(), expected)):
                    return await reply(401, b"unauthorized", [(b"www-authenticate", b"Bearer")])

        context = current_http.set(downloads)
        try:
            await app(scope, receive, send)
        finally:
            current_http.reset(context)

    return asgi
