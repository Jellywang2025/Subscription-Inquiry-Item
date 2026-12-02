"""启动编排：探测已有看板、打开浏览器、启动本机服务。"""
from __future__ import annotations

import webbrowser
from http.client import HTTPConnection, HTTPException

from .server import LOOPBACK_ADDRESS, create_server


def dashboard_url(port: int) -> str:
    """看板页面的本机地址。"""
    return f"http://{LOOPBACK_ADDRESS}:{port}/"


def is_dashboard_running(port: int, timeout: float = 1.0) -> bool:
    """通过首页响应判断端口上是否已有本订阅管理服务。"""
    connection = HTTPConnection(LOOPBACK_ADDRESS, port, timeout=timeout)
    try:
        connection.request("GET", "/")
        with connection.getresponse() as response:
            if response.status != 200:
                return False
            page = response.read(4096)
            return "<title>订阅管理</title>".encode("utf-8") in page and b'<script defer src="/app.js"' in page
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def open_in_browser(url: str) -> bool:
    """用系统默认浏览器打开看板页面。"""
    return webbrowser.open(url)


def start(port: int) -> int:
    """启动看板。

    已有服务在运行时直接打开浏览器，不再启动第二个服务；
    否则启动本机服务（含后台定时刷新），打开浏览器后持续运行。
    """
    url = dashboard_url(port)
    if is_dashboard_running(port):
        open_in_browser(url)
        return 0
    try:
        httpd = create_server(port)
    except OSError:
        # 端口刚被并发启动抢占时，确认是本看板后直接复用。
        if not is_dashboard_running(port):
            raise
        open_in_browser(url)
        return 0
    from . import scheduler

    scheduler.REFRESHER.start()
    try:
        with httpd:
            open_in_browser(url)
            httpd.serve_forever()
    finally:
        scheduler.REFRESHER.stop()
    return 0
