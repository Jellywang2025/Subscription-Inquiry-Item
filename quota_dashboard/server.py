"""订阅管理系统的回环 HTTP 服务：管理页面与 JSON API。"""
from __future__ import annotations

import re
import socket
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from . import api

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOOPBACK_ADDRESS = "127.0.0.1"
DEFAULT_PORT = 8765

LOOPBACK_AUTHORITY = re.compile(r"(127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?", re.ASCII | re.IGNORECASE)
# Origin 只有源，Referer 可以附带路径和查询参数。
HTTP_SOURCE = re.compile(
    r"http://([^/?#]+)([/?](?:[A-Z0-9._~!$&'()*+,;=:@/?-]|%[A-F0-9]{2})*)?",
    re.ASCII | re.IGNORECASE,
)
WRITE_METHODS = frozenset({"POST", "DELETE", "PUT", "PATCH"})

# 账号级 API 的路径参数：/api/accounts/{id} 与 /api/accounts/{id}/device[/start|check]。
ACCOUNT_PATH_PATTERN = re.compile(r"^/api/accounts/([A-Za-z0-9_-]+)$")
DEVICE_PATH_PATTERN = re.compile(r"^/api/accounts/([A-Za-z0-9_-]+)/device$")
DEVICE_ACTION_PATTERN = re.compile(r"^/api/accounts/([A-Za-z0-9_-]+)/device/(start|check)$")

def _loopback_authority(value: str) -> tuple[str, int] | None:
    match = LOOPBACK_AUTHORITY.fullmatch(value)
    if match is None:
        return None
    host, port_text = match.groups()
    port = 80 if port_text is None else int(port_text)
    if not 1 <= port <= 65535:
        return None
    return host.lower(), port


class DashboardServer(ThreadingHTTPServer):
    """看板服务。

    Windows 上关闭地址复用：SO_REUSEADDR 在 Windows 允许对已占用端口
    双绑定，会让「已有服务则复用」的探测失效。
    """

    allow_reuse_address = sys.platform != "win32"

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.identity = uuid4().hex
        super().server_bind()


class DashboardHandler(SimpleHTTPRequestHandler):
    """从回环地址提供管理页面与 JSON API。"""

    server: DashboardServer  # type: ignore[reportIncompatibleVariableOverride]

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)  # type: ignore[arg-type]

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        hosts = self.headers.get_all("Host", [])
        authority = _loopback_authority(hosts[0].strip(" \t")) if len(hosts) == 1 else None
        if authority is None or self.headers.defects:
            self.send_error(403, "Local Host required")
            return False
        try:
            self._route_path = urlsplit(self.path).path
        except ValueError:
            self.send_error(400, "Invalid request target")
            return False
        # 旧版数据源查询使用 GET，成功时也会写入缓存。
        writes_state = self.command in WRITE_METHODS or (
            self.command == "GET" and self._route_path in api.SOURCE_QUERY_ROUTES
        )
        if writes_state and not self._has_local_source(authority):
            self.send_error(403, "Same-origin request required")
            return False
        if self.command in {"GET", "HEAD"} and self._route_path == "/tray":
            self.path = "/tray.html"
        return True

    def _has_local_source(self, authority: tuple[str, int]) -> bool:
        for name in ("Origin", "Referer"):
            values = self.headers.get_all(name, [])
            if not values:
                continue
            if len(values) != 1:
                return False
            source = HTTP_SOURCE.fullmatch(values[0].strip(" \t"))
            if source is None or (name == "Origin" and source[2] is not None):
                return False
            if _loopback_authority(source[1]) != authority:
                return False
        # 浏览器可能省略来源头，但明确标记非同源的请求仍须拒绝。
        return self.headers.get("Sec-Fetch-Site") not in {"cross-site", "same-site"}

    # -- 请求入口 -------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - http.server 接口约定
        if self._route_path == "/api/health":
            api.serve_health(self, self.server.server_port, self.server.identity)
            return
        device = DEVICE_PATH_PATTERN.match(self._route_path)
        if device is not None:
            api.serve_device_status(self, device.group(1))
            return
        route = api.ROUTES.get(self._route_path)
        if route is not None:
            route(self)
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 - http.server 接口约定
        device_action = DEVICE_ACTION_PATTERN.match(self._route_path)
        if device_action is not None:
            account_id, action = device_action.group(1), device_action.group(2)
            if action == "start":
                api.serve_device_start(self, account_id)
            else:
                api.serve_device_check(self, account_id)
            return
        route = api.POST_ROUTES.get(self._route_path)
        if route is not None:
            route(self)
            return
        match = ACCOUNT_PATH_PATTERN.match(self._route_path)
        if match is not None:
            api.serve_account_update(self, match.group(1))
            return
        self.send_error(404)

    def do_DELETE(self) -> None:  # noqa: N802 - http.server 接口约定
        match = ACCOUNT_PATH_PATTERN.match(self._route_path)
        if match is not None:
            api.serve_account_delete(self, match.group(1))
            return
        self.send_error(404)


def create_server(port: int) -> DashboardServer:
    """在 127.0.0.1 的指定端口创建订阅管理服务。"""
    return DashboardServer((LOOPBACK_ADDRESS, port), DashboardHandler)
