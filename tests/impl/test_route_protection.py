"""工单 01 实现侧用例：回环 HTTP 安全边界与保留的 API 行为。"""

from __future__ import annotations

import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import serve_in_thread

from quota_dashboard.server import create_server


@pytest.fixture
def local_server() -> Iterator[tuple[int, str]]:
    with create_server(0) as httpd, serve_in_thread(httpd):
        host, port = httpd.server_address[:2]
        assert host == "127.0.0.1"
        yield port, f"http://{host}:{port}"


def request(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, data
    finally:
        connection.close()


def test_static_assets_serve_directly(local_server: tuple[int, str]) -> None:
    port, _ = local_server
    status, _, _ = request(port, "GET", "/styles.css")
    assert status == 200
    status, _, _ = request(port, "GET", "/app.js")
    assert status == 200


def test_accounts_api_serves_empty_accounts(local_server: tuple[int, str]) -> None:
    port, _ = local_server

    status, _, body = request(port, "GET", "/api/accounts")
    assert status == 200

    payload: dict[str, Any] = json.loads(body.decode("utf-8"))
    assert payload["status"] == "ok"
    assert payload["accounts"] == []


def test_accounts_api_hides_credentials(
    local_server: tuple[int, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:

    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "accounts": [
                    {
                        "id": "acc-1",
                        "provider": "deepseek",
                        "name": "青岚",
                        "connection": "connected",
                        "key": "sk-secret-credential-value",
                        "key_tail": "alue",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("QUOTA_STATE_FILE", str(state_file))
    port, _ = local_server

    status, _, body = request(port, "GET", "/api/accounts")
    assert status == 200
    text = body.decode("utf-8")
    payload: dict[str, Any] = json.loads(text)
    account = payload["accounts"][0]
    assert account["name"] == "青岚"
    assert account["key_tail"] == "alue"
    assert "sk-secret-credential-value" not in text
    assert "key" not in account


def test_account_create_rejects_missing_fields(
    local_server: tuple[int, str],
) -> None:
    port, _ = local_server
    status, _, body = request(
        port,
        "POST",
        "/api/accounts",
        body=b"{}",
        headers={"Content-Type": "application/json"},
    )
    assert status == 400
    assert "请填写账号名称" in body.decode("utf-8")


def test_unknown_post_returns_not_found(local_server: tuple[int, str]) -> None:
    port, _ = local_server
    status, _, _ = request(port, "POST", "/api/nothing")
    assert status == 404


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost:{port}", "LOCALHOST"])
def test_allows_loopback_host(local_server: tuple[int, str], host: str) -> None:
    port, _ = local_server
    assert request(port, "HEAD", "/", headers={"Host": host.format(port=port)})[0] == 200


@pytest.mark.parametrize(
    ("method", "host"),
    [("GET", ""), ("GET", "localhost."), ("HEAD", "localhost:65536"),
     ("GET", "user@localhost"), ("OPTIONS", "[::1]x")],
)
def test_rejects_invalid_host_before_dispatch(
    local_server: tuple[int, str], method: str, host: str,
) -> None:
    port, _ = local_server
    assert request(port, method, "/styles.css", headers={"Host": host})[0] == 403


def test_rejects_duplicate_host(local_server: tuple[int, str]) -> None:
    port, _ = local_server
    assert request(port, "GET", "/", headers={"Host": "localhost", "host": "localhost"})[0] == 403


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        pytest.param("GET", "/api/settings", None, id="read"),
        pytest.param("POST", "/api/settings/refresh-interval", b'{"minutes":30}', id="write"),
    ],
)
def test_rejects_ipv6_loopback_host_without_changing_state(
    local_server: tuple[int, str], method: str, path: str, body: bytes | None, isolated_state_file: Path,
) -> None:
    port, _ = local_server
    before = b'{"settings":{"refresh_interval_minutes":15}}'
    isolated_state_file.write_bytes(before)
    headers = {"Host": f"[::1]:{port}"}
    status, _, _ = request(port, method, path, body=body, headers=headers)
    assert (status, isolated_state_file.read_bytes()) == (403, before)


@pytest.mark.parametrize(
    "sources",
    [
        {"Origin": "null"},
        {"Origin": ""},
        {"Origin": "https://127.0.0.1:{port}"},
        {"Origin": "http://localhost:{port}"},
        {"Origin": "{origin}/"},
        {"Origin": "{origin}", "origin": "{origin}"},
        {"Origin": "{origin}", "Referer": "http://127.0.0.1:1/"},
        {"Origin": "http://localhost:{port}", "Referer": "{origin}/"},
        {"Referer": "{origin}/#fragment"},
        {"Referer": "{origin}/?q=%ZZ"},
        {"Referer": "/?view=settings"},
    ],
)
def test_rejects_invalid_write_sources_without_saving(
    local_server: tuple[int, str], sources: dict[str, str], isolated_state_file: Path,
) -> None:
    port, origin = local_server
    before = b'{"settings":{"refresh_interval_minutes":15}}'
    isolated_state_file.write_bytes(before)
    headers = {name: value.format(port=port, origin=origin) for name, value in sources.items()}
    status, _, _ = request(port, "POST", "/api/settings/refresh-interval", b'{"minutes":30}', headers)
    assert status == 403
    assert isolated_state_file.read_bytes() == before


@pytest.mark.parametrize(
    ("host", "sources"),
    [
        ("localhost:{port}", {"Referer": "http://LOCALHOST:{port}/?q=%E9%9D%92&view=settings"}),
        ("127.0.0.1:{port}", {"Origin": "http://127.0.0.1:{port}", "Referer": "http://127.0.0.1:{port}/"}),
        ("localhost", {"Origin": "http://localhost:80"}),
    ],
)
def test_allows_same_origin_writes(
    local_server: tuple[int, str], host: str, sources: dict[str, str],
) -> None:
    port, _ = local_server
    headers = {"Host": host.format(port=port), **{name: value.format(port=port) for name, value in sources.items()}}
    status, _, _ = request(port, "POST", "/api/settings/refresh-interval", b'{"minutes":30}', headers)
    assert status == 200


@pytest.mark.parametrize("method", ["DELETE", "PUT", "PATCH"])
def test_checks_write_methods_before_route_dispatch(local_server: tuple[int, str], method: str) -> None:
    port, _ = local_server
    assert request(port, method, "/api/unknown", headers={"Origin": "null"})[0] == 403


@pytest.mark.parametrize(
    "headers",
    [{"Referer": "https://example.test/"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}],
)
@pytest.mark.parametrize("provider", ["codex", "deepseek", "mimo"])
def test_source_queries_reject_cross_origin_navigation(
    local_server: tuple[int, str], provider: str, headers: dict[str, str], isolated_state_file: Path,
) -> None:
    port, _ = local_server
    assert request(port, "GET", f"/api/sources/{provider}/balance", headers=headers)[0] == 403
    assert not isolated_state_file.exists()
