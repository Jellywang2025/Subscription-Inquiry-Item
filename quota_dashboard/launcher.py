"""启动编排：探测已有看板、打开浏览器、启动本机服务。"""
from __future__ import annotations

import json
import os
import sys
import threading
import webbrowser
from http.client import HTTPConnection, HTTPException

from . import scheduler
from .api import DASHBOARD_SERVICE
from .server import LOOPBACK_ADDRESS, create_server


def dashboard_url(port: int) -> str:
    """看板页面的本机地址。"""
    return f"http://{LOOPBACK_ADDRESS}:{port}/"


def is_dashboard_running(port: int, timeout: float = 1.0) -> bool:
    """通过健康响应判断端口上是否已有本订阅管理服务。"""
    connection = HTTPConnection(LOOPBACK_ADDRESS, port, timeout=timeout)
    try:
        connection.request("GET", "/api/health")
        with connection.getresponse() as response:
            if response.status != 200:
                return False
            health = json.loads(response.read(4096))
            return (
                isinstance(health, dict)
                and health.get("service") == DASHBOARD_SERVICE
                and health.get("status") == "ok"
                and health.get("port") == port
                and isinstance(health.get("identity"), str)
                and bool(health["identity"])
            )
    except (OSError, HTTPException, ValueError):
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
    scheduler.REFRESHER.start()
    try:
        with httpd:
            open_in_browser(url)
            httpd.serve_forever()
    finally:
        scheduler.REFRESHER.stop()
    return 0


def start_tray_backend(port: int) -> int:
    """由托盘宿主通过私有管道启动，管道关闭时释放服务和调度器。"""
    control_pipe = sys.stdin
    if control_pipe is None or control_pipe.readline() != "start\n":
        print("未收到有效的托盘宿主启动握手。", file=sys.stderr)
        return 2

    with create_server(port) as httpd:
        def stop_when_host_exits() -> None:
            try:
                control_pipe.read()
            finally:
                httpd.shutdown()

        scheduler.REFRESHER.start()
        try:
            print(json.dumps({"port": httpd.server_port, "pid": os.getpid(), "identity": httpd.identity}), flush=True)
            threading.Thread(target=stop_when_host_exits, name="tray-host-pipe", daemon=True).start()
            httpd.serve_forever(poll_interval=0.1)
        finally:
            scheduler.REFRESHER.stop()
    return 0
