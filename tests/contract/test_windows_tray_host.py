"""AC-14 / AC-15 的 Windows 原生宿主契约。

构建入口为 native/build.ps1 -OutputDirectory <目录>。测试入口使用独立
实例名、Python 解释器、回环端口、WebView2 profile 和 HKCU 测试键。
--self-test <名称> 从 stdin 读取一个 JSON 对象并输出 JSON 结果。
--callbacks-only 通过 UTF-8 JSON Lines 注入消息并回读实际窗口、托盘
和 WebView2 的状态。每行请求包含 action，每行响应对应一个请求。
受控模式收到 start 才拉起后端，随后在 Win32/WebView2 回调完成时回执。
外链在系统浏览器交接处记录，自动化无需桌面焦点或像素采样。
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

import pytest

if sys.platform == "win32":
    import winreg

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 原生宿主")

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "native" / "build.ps1"
TIMEOUT = 30
MENU = ["立即刷新", "打开配置管理", "开机自动启动", "退出"]
SERVICE = "quota-dashboard"
HEALTH = "/api/health"


@pytest.fixture(scope="session")
def native_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    output = tmp_path_factory.mktemp("native-host")
    exe = output / "QuotaTray.exe"
    if not BUILD.is_file():
        return exe, "缺少 Windows 原生构建入口 native/build.ps1"
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(BUILD), "-OutputDirectory", str(output)],
        cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=240,
    )
    if result.returncode != 0:
        return exe, f"原生构建退出 {result.returncode}\n{result.stdout}\n{result.stderr}"
    if not exe.is_file():
        return exe, f"构建未在指定输出目录生成 {exe.name}\n{result.stdout}\n{result.stderr}"
    return exe, ""


def built_exe(build: tuple[Path, str]) -> Path:
    exe, error = build
    assert not error, error
    return exe


@pytest.fixture
def isolated_env(tmp_path: Path) -> Iterator[dict[str, str]]:
    test_id = uuid4().hex
    registry_key = rf"Software\QuotaDashboardTest\{test_id}"
    env = {
        **os.environ,
        "QUOTA_TRAY_TEST_REGISTRY_KEY": registry_key,
        "QUOTA_TRAY_TEST_INSTANCE": test_id,
        "QUOTA_STATE_FILE": str(tmp_path / "state.json"),
        "QUOTA_CODEX_AUTH_FILE": str(tmp_path / "auth.json"),
        "QUOTA_GOOGLE_SNAPSHOT_FILE": str(tmp_path / "snapshot.json"),
        "QUOTA_CODEX_BASE_URL": "http://127.0.0.1:1",
        "QUOTA_DEEPSEEK_BASE_URL": "http://127.0.0.1:1",
        "QUOTA_MIMO_BASE_URL": "http://127.0.0.1:1",
        "WEBVIEW2_USER_DATA_FOLDER": str(tmp_path / "webview2"),
    }
    for name in ("QUOTA_CODEX_ACCESS_TOKEN", "DEEPSEEK_API_KEY", "MIMO_API_KEY"):
        env.pop(name, None)
    try:
        yield env
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, registry_key)
        except FileNotFoundError:
            pass


def self_test(exe: Path, suite: str, data: dict[str, Any], env: dict[str, str]) -> Any:
    result = subprocess.run(
        [str(exe), "--self-test", suite], input=json.dumps(data), cwd=ROOT, env=env,
        capture_output=True, encoding="utf-8", timeout=TIMEOUT,
    )
    assert result.returncode == 0, f"{suite} 自检退出 {result.returncode}\n{result.stdout}\n{result.stderr}"
    return json.loads(result.stdout)


def test_builds_native_gui_without_python_runtime_dependencies(native_build: tuple[Path, str]) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == []
    for dependencies in project.get("optional-dependencies", {}).values():
        for dependency in dependencies:
            name = re.split(r"[^a-zA-Z0-9_-]", dependency, maxsplit=1)[0].lower()
            assert name not in {"pystray", "pywebview", "pythonnet"}
    exe = built_exe(native_build)
    assert any((ROOT / "native").rglob("*.cs")), "原生宿主源码应随项目交付"
    data = exe.read_bytes()
    assert data[:2] == b"MZ"
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[pe:pe + 4] == b"PE\x00\x00"
    assert struct.unpack_from("<H", data, pe + 24)[0] in (0x10B, 0x20B)
    assert struct.unpack_from("<H", data, pe + 24 + 68)[0] == 2, "PE Subsystem 应为 WINDOWS_GUI"


def test_visibility_state_machine(native_build: tuple[Path, str], isolated_env: dict[str, str]) -> None:
    # 抑制导致失焦的同一次托盘点击，下一次独立点击仍可展开。
    clicks = [
        "left-click", "left-click", "left-click", "focus-lost", "left-click",
        "escape", "left-click", "focus-lost-on-tray", "same-click-release",
        "duplicate-click-notification", "left-click",
    ]
    actual = self_test(built_exe(native_build), "visibility", {"events": clicks}, isolated_env)
    assert actual["visible"] == [True, False, True, False, True, False, True, False, False, False, True]


@pytest.mark.parametrize(("dpi", "area", "expected"), [
    (96, [-1920, -80, 0, 960], [-368, 548, -12, 948]),
    (144, [-1920, -80, 0, 960], [-552, 342, -18, 942]),
    (192, [-1920, -80, 0, 960], [-736, 136, -24, 936]),
    (192, [-520, -460, -20, -60], None),
], ids=["96dpi", "144dpi", "192dpi", "clipped"])
def test_layout_clamps_to_negative_coordinate_work_area(
    native_build: tuple[Path, str], isolated_env: dict[str, str],
    dpi: int, area: list[int], expected: list[int] | None,
) -> None:
    result = self_test(built_exe(native_build), "layout", {
        "dpi": dpi, "work_area": area, "size_dip": [356, 400],
    }, isolated_env)
    left, top, right, bottom = result["bounds"]
    margin = 12 * dpi // 96
    assert (right, bottom) == (area[2] - margin, area[3] - margin)
    assert area[0] <= left < right and area[1] <= top < bottom
    if expected is not None:
        assert [left, top, right, bottom] == expected


def external_cases(origin: str) -> tuple[list[str], list[str]]:
    return [
        f"{origin}/?view=settings",
        "https://one.google.com/ai/activity",
        "https://gemini.google.com/",
    ], [
        "javascript:void(0)",
        "file:///C:/sample.txt",
        "https://example.test/",
        "https://one.google.com/",
        "https://gemini.google.com/other",
        f"{origin}/tray",
        "http://127.0.0.1:1/?view=settings",
    ]


def test_only_approved_external_links_pass(native_build: tuple[Path, str], isolated_env: dict[str, str]) -> None:
    origin = "http://127.0.0.1:12345"
    accepted, rejected = external_cases(origin)
    result = self_test(built_exe(native_build), "external-links", {
        "origin": origin, "urls": accepted + rejected,
    }, isolated_env)
    assert result["allowed"] == [True] * len(accepted) + [False] * len(rejected)


def startup_values(env: dict[str, str]) -> list[tuple[str, str, int]]:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, env["QUOTA_TRAY_TEST_REGISTRY_KEY"]) as key:
            return [winreg.EnumValue(key, index) for index in range(winreg.QueryInfoKey(key)[1])]
    except FileNotFoundError:
        return []


def test_startup_defaults_off_and_persists_only_in_test_key(
    native_build: tuple[Path, str], isolated_env: dict[str, str],
) -> None:
    exe = built_exe(native_build)
    assert startup_values(isolated_env) == []
    assert self_test(exe, "startup", {"action": "read"}, isolated_env)["enabled"] is False
    assert self_test(exe, "startup", {"action": "toggle"}, isolated_env)["enabled"] is True
    [(_, command, value_type)] = startup_values(isolated_env)
    assert value_type == winreg.REG_SZ
    assert Path(command.strip('"')).resolve() == exe.resolve()
    assert self_test(exe, "startup", {"action": "read"}, isolated_env)["enabled"] is True
    assert self_test(exe, "startup", {"action": "toggle"}, isolated_env)["enabled"] is False
    assert startup_values(isolated_env) == []


class JobAccounting(ctypes.Structure):
    _fields_ = [
        ("total_user_time", ctypes.c_int64),
        ("total_kernel_time", ctypes.c_int64),
        ("period_user_time", ctypes.c_int64),
        ("period_kernel_time", ctypes.c_int64),
        ("page_fault_count", wintypes.DWORD),
        ("total_processes", wintypes.DWORD),
        ("active_processes", wintypes.DWORD),
        ("terminated_processes", wintypes.DWORD),
    ]


@contextmanager
def process_job() -> Iterator[tuple[ctypes.WinDLL, int]]:
    # 即使宿主先于 Python 或 WebView2 崩溃，也能回收本用例启动的进程。
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel.IsProcessInJob.restype = wintypes.BOOL
    kernel.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, wintypes.INT, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.QueryInformationJobObject.restype = wintypes.BOOL
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield kernel, job
    finally:
        kernel.TerminateJobObject(job, 1)
        kernel.CloseHandle(job)


def assign_to_job(kernel: ctypes.WinDLL, job: int, process: subprocess.Popen[str]) -> None:
    handle = kernel.OpenProcess(0x0101, False, process.pid)  # SET_QUOTA | TERMINATE
    if not handle:
        if process.poll() is not None:
            return
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(job, handle) and process.poll() is None:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def wait_for_job_exit(kernel: ctypes.WinDLL, job: int) -> None:
    deadline = monotonic() + 15
    counts = JobAccounting()
    while True:
        if not kernel.QueryInformationJobObject(job, 1, ctypes.byref(counts), ctypes.sizeof(counts), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if counts.active_processes == 0:
            return
        assert monotonic() < deadline, f"退出后仍有 {counts.active_processes} 个测试进程"
        sleep(0.05)


class TraySession:
    """通过受控回调驱动正常宿主路径，stdout 按请求回执。"""

    def __init__(self, process: subprocess.Popen[str]) -> None:
        self.process = process
        self.replies: Queue[str] = Queue()
        Thread(target=self._read_replies, daemon=True).start()

    def _read_replies(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.replies.put(line)
        self.replies.put("")

    def send(self, action: str, **values: Any) -> dict[str, Any]:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps({"action": action, **values}) + "\n")
        self.process.stdin.flush()
        try:
            response = self.replies.get(timeout=TIMEOUT)
        except Empty as error:
            raise AssertionError(f"宿主未回执 {action}，退出码 {self.process.poll()}") from error
        assert response, f"宿主在回执 {action} 前断开，退出码 {self.process.poll()}"
        return json.loads(response)


@contextmanager
def callback_host(
    exe: Path, env: dict[str, str], tmp_path: Path, port: int = 0,
) -> Iterator[tuple[TraySession, ctypes.WinDLL, int]]:
    # 受控模式收到 start 后才启动后端，进程树在此之前加入本用例的 Job。
    with process_job() as (kernel, job), (tmp_path / "host.log").open("w+b") as errors:
        process = subprocess.Popen(
            callback_args(exe, port),
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
            encoding="utf-8",
        )
        try:
            assign_to_job(kernel, job, process)
            yield TraySession(process), kernel, job
        finally:
            kernel.TerminateJobObject(job, 1)
            if process.poll() is None:
                process.kill()
            process.wait(timeout=TIMEOUT)
            if process.stdin is not None:
                process.stdin.close()
            if process.stdout is not None:
                process.stdout.close()


def callback_args(exe: Path, port: int) -> list[str]:
    return [str(exe), "--callbacks-only", "--port", str(port), "--python", sys.executable]


def request(port: int, path: str) -> tuple[int, bytes]:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path)
        with connection.getresponse() as response:
            return response.status, response.read()
    finally:
        connection.close()


def is_visible(hwnd: int) -> bool:
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.IsWindow.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
    assert user.IsWindow(hwnd), "回调应返回实际窗口句柄"
    return bool(user.IsWindowVisible(hwnd))


def window_owner(hwnd: int) -> int:
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    owner = wintypes.DWORD()
    assert user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    return owner.value


def assert_window(session: TraySession, hwnd: int, action: str, visible: bool, **values: Any) -> None:
    result = session.send(action, **values)
    assert result["visible"] is visible
    assert is_visible(hwnd) is visible


def assert_theme(
    session: TraySession, hwnd: int, theme: str, *, transparency: bool, backdrop: int,
) -> None:
    state = session.send("settings-change", theme=theme, transparency=transparency)
    assert state["webview_theme"] == theme
    assert state["backdrop"] == backdrop
    if sys.getwindowsversion().build >= 22621:
        assert dwm_attribute(hwnd, 38) == backdrop
    if backdrop == 3:
        assert dwm_attribute(hwnd, 33) == 2
        assert dwm_attribute(hwnd, 20) == int(theme == "dark")
    else:
        assert state["surface_color"].lower() == {"dark": "#1e2329", "light": "#f3f6fa"}[theme]


def dwm_attribute(hwnd: int, attribute: int) -> int:
    dwm = ctypes.WinDLL("dwmapi")
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
    value = ctypes.c_int()
    status = dwm.DwmGetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    assert status == 0, f"DWM 属性 {attribute} 回读失败 (HRESULT {status:#x})"
    return value.value


def listener_addresses(pid: int) -> set[str]:
    output = subprocess.check_output(["netstat", "-ano"], text=True, errors="replace", timeout=TIMEOUT)
    listeners = set()
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[0] == "TCP" and parts[4] == str(pid):
            if parts[2] in ("0.0.0.0:0", "[::]:0"):
                listeners.add(parts[1])
    return listeners


def can_connect(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def launch_second_instance(
    exe: Path, env: dict[str, str], kernel: ctypes.WinDLL, job: int, port: int,
) -> None:
    with subprocess.Popen(
        callback_args(exe, port), cwd=ROOT, env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
    ) as second:
        try:
            assign_to_job(kernel, job, second)
            # 保持 stdin 打开，若误起第二主实例，不会因 EOF 而伪装成正常退出。
            assert second.wait(timeout=TIMEOUT) == 0
        finally:
            if second.poll() is None:
                second.kill()


def test_real_host_callbacks_and_backend_lifecycle(
    native_build: tuple[Path, str], isolated_env: dict[str, str], tmp_path: Path,
) -> None:
    exe = built_exe(native_build)
    with callback_host(exe, isolated_env, tmp_path) as (session, kernel, job):
        initial = session.send("start", hold_ready=True)
        assert initial["console_window"] == 0
        assert initial["tray_registered"] is True
        port, pid, hwnd = initial["port"], initial["backend_pid"], initial["window_handle"]
        assert 0 < port < 65536 and pid != session.process.pid
        assert window_owner(hwnd) == session.process.pid
        backend = kernel.OpenProcess(0x00100400, False, pid)  # SYNCHRONIZE | QUERY_INFORMATION
        assert backend, "握手所报告的 Python 进程应存活"
        try:
            owned = wintypes.BOOL()
            assert kernel.IsProcessInJob(backend, job, ctypes.byref(owned)) and owned.value
            assert listener_addresses(pid) == {f"127.0.0.1:{port}"}
            status, body = request(port, HEALTH)
            assert status == 200
            health = json.loads(body)
            assert health["service"] == SERVICE
            assert health["pid"] == pid
            assert isinstance(health["identity"], str) and health["identity"]
            assert health["identity"] == initial["backend_identity"]
            origin = f"http://127.0.0.1:{port}"
            assert initial["webview_url"] == f"{origin}/tray"
            assert Path(isolated_env["WEBVIEW2_USER_DATA_FOLDER"]).is_dir()
            assert request(port, "/tray")[0] == 200

            assert initial["tray_ready"] is False
            assert not is_visible(hwnd)
            assert_window(session, hwnd, "left-click", False)
            assert_window(session, hwnd, "release-ready", True)
            assert_window(session, hwnd, "left-click", False)
            assert_window(session, hwnd, "left-click", True)
            assert_window(session, hwnd, "focus-lost", False)
            assert_window(session, hwnd, "left-click", True)
            assert_window(session, hwnd, "escape", False, source="webview")

            acrylic = 3 if sys.getwindowsversion().build >= 22621 else 1
            for theme in ("dark", "light"):
                assert_theme(session, hwnd, theme, transparency=True, backdrop=acrylic)
                assert_theme(session, hwnd, theme, transparency=False, backdrop=1)

            accepted, rejected = external_cases(origin)
            for url in accepted + rejected:
                bridge = session.send("open-external", url=url)
                assert bridge["browser_url"] == (url if url in accepted else None)
                assert bridge["webview_url"] == f"{origin}/tray"
            assert session.send("navigate", url="https://example.test/")["webview_url"] == f"{origin}/tray"
            assert session.send("new-window", url="https://example.test/")["blocked"] is True

            menu = session.send("right-click")
            assert menu["items"] == MENU and menu["startup_checked"] is False
            assert session.send("menu", item=MENU[0])["refresh_status"] == 200
            assert session.send("menu", item=MENU[1])["browser_url"] == accepted[0]
            assert session.send("menu", item=MENU[2])["startup_checked"] is True
            assert len(startup_values(isolated_env)) == 1
            assert session.send("menu", item=MENU[2])["startup_checked"] is False
            assert startup_values(isolated_env) == []
            rebuilt = session.send("taskbar-created")
            assert rebuilt["tray_registered"] is True
            assert rebuilt["tray_registrations"] == initial["tray_registrations"] + 1

            # 二次启动在进入主实例回调循环前，应将激活转送给已有实例。
            with socket.socket() as candidate:
                candidate.bind(("127.0.0.1", 0))
                second_port = candidate.getsockname()[1]
            launch_second_instance(exe, isolated_env, kernel, job, second_port)
            assert_window(session, hwnd, "state", True)
            assert json.loads(request(port, HEALTH)[1]) == health
            assert not can_connect(second_port)

            teardown = session.send("menu", item=MENU[3])
            assert teardown["tray_registered"] is False
            assert teardown["webview_closed"] is True
            assert session.process.wait(timeout=TIMEOUT) == 0
            assert kernel.WaitForSingleObject(backend, TIMEOUT * 1000) == 0, "托管 Python 进程仍在运行"
            wait_for_job_exit(kernel, job)
            assert not can_connect(port), "退出后回环端口仍在监听"
        finally:
            kernel.CloseHandle(backend)


def test_host_never_attaches_to_unowned_loopback_service(
    native_build: tuple[Path, str], isolated_env: dict[str, str], tmp_path: Path,
) -> None:
    exe = built_exe(native_build)
    paths: list[str] = []
    foreign = {"service": SERVICE, "pid": os.getpid(), "identity": uuid4().hex}

    class StandIn(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            paths.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if self.path == HEALTH else "text/html")
            self.end_headers()
            if self.path == HEALTH:
                self.wfile.write(json.dumps(foreign).encode("utf-8"))
            else:
                self.wfile.write('<title>订阅管理</title><script defer src="/app.js"></script>'.encode())

    class ForeignServer(ThreadingHTTPServer):
        allow_reuse_address = False

    with ForeignServer(("127.0.0.1", 0), StandIn) as stand_in:
        thread = Thread(target=stand_in.serve_forever, daemon=True)
        thread.start()
        port = stand_in.server_port
        try:
            with callback_host(exe, isolated_env, tmp_path, port=port) as (session, kernel, job):
                reply = session.send("start")
                assert reply.get("backend_identity") != foreign["identity"]
                owned_port = reply.get("port")
                if owned_port is not None:
                    assert owned_port != port
                    status, body = request(owned_port, HEALTH)
                    assert status == 200
                    assert json.loads(body)["identity"] == reply["backend_identity"]
                    session.send("menu", item=MENU[3])
                else:
                    assert reply["tray_ready"] is False
                exit_code = session.process.wait(timeout=TIMEOUT)
                assert (exit_code == 0) is (owned_port is not None)
                wait_for_job_exit(kernel, job)
                if owned_port is not None:
                    assert not can_connect(owned_port)
            status, body = request(port, HEALTH)
            assert status == 200 and json.loads(body) == foreign
            assert "/tray" not in paths
        finally:
            stand_in.shutdown()
            thread.join(timeout=TIMEOUT)
