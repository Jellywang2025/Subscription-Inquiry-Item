"""真实原生宿主与持久 WebView2 的缓存和刷新回归。"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from time import monotonic, sleep
from typing import Any

import pytest

from tests.contract import test_windows_tray_host as tray
from tests.contract.deepseek_source import TEST_KEY, serve_deepseek
from tests.contract.test_windows_tray_host import isolated_env, native_build


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 原生托盘与 WebView2")


def seed_cache(env: dict[str, str], balance: str, fraction: float) -> None:
    Path(env["QUOTA_STATE_FILE"]).write_text(json.dumps({
        "accounts": [{"id": "deepseek", "provider": "deepseek", "name": "测试余额", "key": TEST_KEY,
                      "connection": "connected", "balances": [{"currency": "CNY", "value": balance}]}],
    }), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", str(tray.ROOT / "scripts" / "agy_statusline.py")],
        input=json.dumps({"product": "antigravity", "quota": {"gemini-weekly": {"remaining_fraction": fraction}}}),
        env=env, cwd=tray.ROOT, capture_output=True, encoding="utf-8", timeout=10, check=False,
    )
    assert result.returncode == 0, result.stderr


def expect_cache(session: tray.TraySession, balance: str, fraction: str) -> dict[str, Any]:
    deadline = monotonic() + 6
    while True:
        content = session.send("tray-content")
        if f"¥{balance}" in content["cards"] and fraction in content["cards"]:
            return content
        assert monotonic() < deadline, content
        sleep(0.05)


def test_reopening_persistent_tray_reads_latest_cache_without_refresh(
    native_build: tuple[Path, str], isolated_env: dict[str, str], tmp_path: Path,
) -> None:
    exe = tray.built_exe(native_build)
    with serve_deepseek() as upstream:
        env = {**isolated_env, "QUOTA_DEEPSEEK_BASE_URL": upstream.base_url}
        env.pop("QUOTA_REFRESH_TEST_SECONDS_PER_MINUTE", None)
        seed_cache(env, "13.45", 0.72)
        with tray.callback_host(exe, env, tmp_path) as (session, kernel, job):
            first = session.send("start")
            hwnd = first["window_handle"]
            tray.assert_window(session, hwnd, "left-click", True)
            initial = expect_cache(session, "13.45", "72%")

            tray.assert_window(session, hwnd, "left-click", False)
            seed_cache(env, "83.64", 0.31)
            tray.assert_window(session, hwnd, "left-click", True)
            reopened = expect_cache(session, "83.64", "31%")
            assert reopened["documentStart"] == initial["documentStart"]

            tray.assert_window(session, hwnd, "left-click", False)
            seed_cache(env, "58.21", 0.57)
            tray.launch_second_instance(exe, env, kernel, job, 0)
            tray.assert_window(session, hwnd, "state", True)
            activated = expect_cache(session, "58.21", "57%")
            assert activated["documentStart"] == initial["documentStart"]
            assert activated["refreshRequests"] == 0
            assert upstream.requests == []

            session.send("menu", item="退出")
            assert session.process.wait(timeout=tray.TIMEOUT) == 0
            tray.wait_for_job_exit(kernel, job)


def visible_dialogs(hwnd: int) -> list[int]:
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.EnumThreadWindows.argtypes = [wintypes.DWORD, callback_type, wintypes.LPARAM]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    dialogs: list[int] = []

    @callback_type
    def inspect(window: int, _: int) -> bool:
        name = ctypes.create_unicode_buffer(32)
        user.GetClassNameW(window, name, len(name))
        if name.value == "#32770" and user.IsWindowVisible(window):
            dialogs.append(window)
        return True

    thread_id = user.GetWindowThreadProcessId(hwnd, None)
    assert thread_id and user.EnumThreadWindows(thread_id, inspect, 0)
    return dialogs


def test_native_refresh_503_stays_in_the_flyout(
    native_build: tuple[Path, str], isolated_env: dict[str, str], tmp_path: Path,
) -> None:
    exe = tray.built_exe(native_build)
    seed_cache(isolated_env, "13.45", 0.72)
    with tray.callback_host(exe, isolated_env, tmp_path) as (session, kernel, job):
        first = session.send("start")
        hwnd = first["window_handle"]
        assert session.send("right-click")["items"][0] == "立即刷新"
        # 状态文件变成目录，真实后端在刷新时读盘失败并返回 HTTP 503。
        state_file = Path(isolated_env["QUOTA_STATE_FILE"])
        state_file.unlink()
        state_file.mkdir()

        assert session.send("menu", item="立即刷新")["refresh_status"] == 503
        tray.assert_window(session, hwnd, "state", True)
        content = session.send("tray-content")
        assert content["noticeVisible"] is True
        assert content["notice"] == "刷新失败，请稍后重试。"
        assert visible_dialogs(hwnd) == []

        session.send("menu", item="退出")
        assert session.process.wait(timeout=tray.TIMEOUT) == 0
        tray.wait_for_job_exit(kernel, job)
