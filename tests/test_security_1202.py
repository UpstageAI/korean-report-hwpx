"""Regression coverage for the HTTP and document input boundaries."""

import asyncio
import json
import logging
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from korean_report_hwpx import http_security, server
from korean_report_hwpx.engine import blank, compose
from korean_report_hwpx.structure_limits import MAX_BYTES, MAX_TEXT


async def _request(app, path, method="GET", headers=((b"host", b"localhost"),)):
    messages = []

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        messages.append(message)

    await app({"type": "http", "path": path, "method": method, "headers": headers}, receive, send)
    return messages[0]["status"], dict(messages[0]["headers"]), messages[1]["body"]


def request(*args, **kwargs):
    return asyncio.run(_request(*args, **kwargs))


@pytest.fixture
def transport(tmp_path):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    token = "test-token"
    downloads = http_security.Downloads("https://demo.example", lambda: tmp_path)
    settings = http_security.transport_settings("127.0.0.1", ["demo.example"], token)
    return http_security.wrap_app(app, settings, token, downloads), downloads


def publish(downloads, name, data=b"document"):
    staged = downloads.out_dir() / "stage"
    staged.mkdir(exist_ok=True)
    source = staged / name
    source.write_bytes(data)
    url = downloads.publish([source], downloads.out_dir() / name)
    return unquote(urlsplit(url).path)


def test_get_and_head_with_unicode_and_literal_percent(transport, monkeypatch):
    app, downloads = transport
    path = publish(downloads, "회신%20.hwpx")
    code, headers, body = request(app, path, headers=[(b"host", b"demo.example:443")])
    assert code == 200 and body == b"document"
    assert headers[b"content-length"] == b"8"
    assert headers[b"cache-control"] == b"private, no-store"
    assert headers[b"referrer-policy"] == b"no-referrer"
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert b"%2520.hwpx" in headers[b"content-disposition"]

    original_open = http_security._open_regular

    class HeadStream:
        def read(self, *_):
            pytest.fail("HEAD read the file body")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.stream.close()

    def metadata_only(file):
        stream, info = original_open(file)
        wrapped = HeadStream()
        wrapped.stream = stream
        return wrapped, info

    monkeypatch.setattr(http_security, "_open_regular", metadata_only)
    code, headers, body = request(app, path, "HEAD")
    assert code == 200 and body == b"" and headers[b"content-length"] == b"8"


@pytest.mark.parametrize("name", ["", ".", "..", "a/b.hwpx", "a\\b.hwpx", "a\0.hwpx",
                                  "%2Fgood.hwpx", "a" * 256 + ".hwpx"])
def test_invalid_names_are_missing(transport, name):
    app, downloads = transport
    path = publish(downloads, "good.hwpx")
    assert request(app, path.rsplit("/", 1)[0] + "/" + name)[0] == 404
    assert request(app, "/files/한글/good.hwpx")[0] == 404


def test_download_scope_expiry_file_replacement_and_symlink(transport, tmp_path, monkeypatch):
    app, downloads = transport
    first = publish(downloads, "first.hwpx")
    second = publish(downloads, "second.hwpx")
    assert first.split("/")[2] != second.split("/")[2]
    assert request(app, first.replace("first.hwpx", "second.hwpx"))[0] == 404

    target = tmp_path / "first.hwpx"
    target.unlink()
    outside = tmp_path / "stage" / "private.hwpx"
    outside.write_bytes(b"private")
    target.symlink_to(outside)
    assert request(app, first)[0] == 404
    target.unlink()

    replacement = publish(downloads, "first.hwpx", b"replacement")
    assert request(app, first)[0] == 404
    assert request(app, replacement)[2] == b"replacement"

    monkeypatch.setattr(http_security, "monotonic", lambda: float("inf"))
    assert request(app, second)[0] == 404


@pytest.mark.parametrize("exception", [FileNotFoundError, OSError, ValueError])
def test_download_io_errors_are_404(transport, monkeypatch, exception):
    app, downloads = transport
    path = publish(downloads, "good.hwpx")

    def fail(_):
        raise exception

    monkeypatch.setattr(http_security, "_open_regular", fail)
    assert request(app, path)[0] == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "OPTIONS"])
def test_download_methods(transport, method):
    app, downloads = transport
    path = publish(downloads, "good.hwpx")
    status, headers, _ = request(app, path, method)
    assert status == 405 and headers[b"allow"] == b"GET, HEAD"


@pytest.mark.parametrize(("headers", "status"), [
    ([], 421),
    ([(b"host", b"outside.example")], 421),
    ([(b"Host", b"localhost"), (b"host", b"localhost")], 421),
    ([(b"host", b"localhost:bad")], 421),
    ([(b"host", b"localhost"), (b"origin", b"https://outside.example")], 403),
    ([(b"host", b"localhost"), (b"Origin", b""), (b"origin", b"https://outside.example")], 403),
])
def test_download_host_and_origin(transport, headers, status):
    app, downloads = transport
    assert request(app, publish(downloads, "good.hwpx"), headers=headers)[0] == status


@pytest.mark.parametrize("scheme", [b"Bearer", b"bearer", b"BEARER"])
def test_bearer_scheme_and_header_case(transport, scheme):
    app, _ = transport
    assert request(app, "/mcp", headers=[(b"Authorization", scheme + b" test-token ")])[0] == 204


def test_bearer_duplicates_wrong_token_and_head(transport):
    app, _ = transport
    credentials = (b"authorization", b"Bearer test-token")
    assert request(app, "/mcp", headers=[credentials, credentials])[0] == 401
    assert request(app, "/mcp", headers=[(b"authorization", b"Bearer wrong")])[0] == 401
    status, headers, body = request(app, "/mcp", "HEAD")
    assert status == 401 and body == b""
    assert headers[b"content-length"] == b"12" and headers[b"www-authenticate"] == b"Bearer"


@pytest.mark.parametrize("port", ["", "invalid"])
def test_stdio_ignores_port_and_download_environment(monkeypatch, tmp_path, port):
    calls = []
    monkeypatch.setenv("PORT", port)
    monkeypatch.setenv("KOREAN_REPORT_HWPX_PUBLIC_URL", "https://demo.example")
    monkeypatch.setenv("KOREAN_REPORT_HWPX_FILES_KEY", "ignored")
    monkeypatch.setattr(sys, "argv", ["korean-report-hwpx"])
    monkeypatch.setattr(server.mcp, "run", calls.append)
    server.main()
    assert calls == ["stdio"]
    result = server.build_document({"title": "회신"}, "civil_reply", out_path=str(tmp_path / "local"))
    assert "download_url" not in result and "안내" not in result


@pytest.mark.parametrize("args", [["--host", "0.0.0.0"], ["--allow-host", "*"],
                                  ["--allow-host", "demo.example"]])
def test_unauthenticated_remote_start_fails(monkeypatch, args):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_HTTP_TOKEN", " \r\n ")
    monkeypatch.setenv("PORT", "")
    monkeypatch.setattr(sys, "argv", ["korean-report-hwpx", "--http", *args])
    with pytest.raises(SystemExit, match="2"):
        server.main()


def test_http_start_parses_port_trims_token_and_hides_request_paths(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    monkeypatch.setenv("PORT", "invalid")
    monkeypatch.setenv("KOREAN_REPORT_HWPX_HTTP_TOKEN", " token\r\n ")
    monkeypatch.setattr(sys, "argv", ["korean-report-hwpx", "--http"])
    with pytest.raises(SystemExit, match="2"):
        server.main()
    assert not calls
    monkeypatch.setenv("PORT", "")
    server.main()
    app, options = calls[0]
    assert options["host"] == "127.0.0.1" and options["port"] == 8002
    config = options["log_config"]
    assert config["loggers"]["uvicorn.access"]["filters"] == ["download_paths"]
    log_filter = config["filters"]["download_paths"]["()"]()
    for path, expected in [("/files/example/secret.hwpx?q=hidden", "/files/[redacted]"), ("/mcp", "/mcp")]:
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d',
                                   ("client", "GET", path, "1.1", 200), None)
        assert log_filter.filter(record) and record.args[2] == expected
    assert request(app, "/mcp", "HEAD")[0] == 401


@pytest.fixture
def remote_mode(tmp_path, monkeypatch):
    output = tmp_path / "out"
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(output))
    context = http_security.current_http.set(http_security.Downloads("", server.out_dir))
    try:
        yield output
    finally:
        http_security.current_http.reset(context)


@pytest.mark.parametrize("argument", ["logo_path", "slogan_path"])
def test_image_paths_fail_closed_without_asset_dir(remote_mode, monkeypatch, argument):
    monkeypatch.delenv("KOREAN_REPORT_HWPX_ASSET_DIR", raising=False)
    with pytest.raises(ValueError, match="이미지"):
        server.build_document({"title": "시험"}, "report", **{argument: "picture.png"})


def test_image_assets_and_structure_check_share_the_boundary(remote_mode, tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    assets.mkdir()
    monkeypatch.setenv("KOREAN_REPORT_HWPX_ASSET_DIR", str(assets))
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00\x00\x00\x01" * 2
    (assets / "valid.png").write_bytes(png)
    (assets / "invalid.png").write_bytes(b"not an image")
    (assets / "wrong.txt").write_bytes(png)
    with (assets / "large.png").open("wb") as file:
        file.write(png)
        file.truncate(5 * 1024 * 1024 + 1)
    external = tmp_path / "outside.png"
    external.write_bytes(png)
    (assets / "link.png").symlink_to(external)

    doc = {"title": "시험", "appendix": [{"heading": "그림", "body": []}]}
    blocks = doc["appendix"][0]["body"]
    for name in ("invalid.png", "wrong.txt", "large.png", "link.png", "../outside.png"):
        blocks[:] = [{"type": "image", "path": name}]
        with pytest.raises(ValueError, match="이미지"):
            server.check_structure(doc, doc_type="report")
    blocks[:] = [{"type": "image", "path": "valid.png"}]
    assert server.build_document(doc, "report")["hwpx"]


def test_output_boundary_includes_sidecar_files(remote_mode, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text("unchanged")
    remote_mode.mkdir()
    (remote_mode / "saved.json").symlink_to(outside)
    doc = {"title": "회신"}
    for path in ("../created.hwpx", str(tmp_path / "exterior.hwpx"), "wrong.txt", "saved.hwpx"):
        with pytest.raises(ValueError, match="out_path|심볼릭 링크"):
            server.build_document(doc, "civil_reply", out_path=path, export_markdown=True)
    assert outside.read_text() == "unchanged"
    assert sorted(f.name for f in remote_mode.iterdir()) == ["saved.json"]
    assert not (tmp_path / "created.hwpx").exists()
    assert not (tmp_path / "exterior.hwpx").exists()
    result = server.build_document(doc, "civil_reply", out_path="정상.HWPX", export_markdown=True)
    assert Path(result["hwpx"]).name == "정상.HWPX"
    assert Path(result["md"]).name == "정상.md"


@pytest.mark.parametrize("structure", [
    {"body": [{"type": "l1", "text": "시험"}] * 501},
    {"body": [{"type": "l1", "text": "가" * (MAX_TEXT + 1)}]},
    {"title": "가" * 301},
    {"body": [{"type": "table", "rows": [[""] * 21]}]},
    {"appendix": [{}] * 31},
    {"body": [{"type": "image"}] * 21},
    '{ "body": [] }' + ' ' * MAX_BYTES,
    {"body": [{"type": "l1", "text": "가" * 20_000}] * 36},
])
def test_structure_limits_at_tool_entry_points(structure):
    for tool in (server.check_structure, server.build_document):
        with pytest.raises(ValueError, match="상한"):
            tool(structure, "report")


def test_structure_depth_and_remote_polish(remote_mode):
    block = {"type": "l1", "text": "시험"}
    for _ in range(7):
        block = {"type": "l1", "text": "시험", "body": [block]}
    with pytest.raises(ValueError, match="중첩"):
        server.check_structure({"body": [block]}, "report")
    with pytest.raises(ValueError, match="polish"):
        server.build_document({"title": "시험"}, "report", polish=True)


def test_xml_escapes_metadata_and_removes_invalid_characters():
    hpf = ElementTree.fromstring(blank.content_hpf([("id", 'image"<&', 'image/"<&')], 'a<&"\0b'))
    assert hpf.find(".//{*}title").text == 'a<&"b'
    item = next(node for node in hpf.findall(".//{*}item") if node.get("id") == "id")
    assert item.get("href") == 'image"<&'
    assert item.get("media-type") == 'image/"<&'
    escaped = compose.esc("가\x0b\x01<&나\ufffe")
    xml = ElementTree.fromstring("<t>" + escaped + "</t>")
    assert xml.text == "가<&나"


def test_actual_http_mcp_call_enforces_policy_and_issues_download(tmp_path, monkeypatch):
    monkeypatch.setenv("KOREAN_REPORT_HWPX_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("KOREAN_REPORT_HWPX_FILES_KEY", "")
    app = server._http_app("127.0.0.1", [], " token\r\n ", "http://localhost")
    headers = {"Accept": "application/json, text/event-stream", "Authorization": "bearer token"}
    with TestClient(app, base_url="http://localhost", headers=headers) as client:
        init = client.post("/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "regression", "version": "1"}},
        })
        assert init.status_code == 200
        client.headers["Mcp-Session-Id"] = init.headers["Mcp-Session-Id"]
        client.headers["Mcp-Protocol-Version"] = "2025-11-25"
        client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})

        def build(out_path):
            response = client.post("/mcp", json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "build_document", "arguments": {
                    "doc_type": "civil_reply", "structure": {"title": "회신"}, "out_path": out_path}},
            })
            assert response.status_code == 200
            return json.loads(next(line[6:] for line in response.text.splitlines()
                                   if line.startswith("data: ")))["result"]

        denied = build(str(tmp_path / "outside.hwpx"))
        assert denied["isError"] and "out_path" in denied["content"][0]["text"]
        result = build("회신.hwpx")
        assert not result.get("isError"), result
        url = json.loads(result["content"][0]["text"])["download_url"]
        assert client.get(url).content.startswith(b"PK")
