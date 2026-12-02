"""AC-14 自启回归：仓库外的宿主从另一个目录无参启动。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from tests.contract import test_windows_tray_host as tray
from tests.contract.test_windows_tray_host import isolated_env


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 原生托盘和隔离 Run 键")
@pytest.mark.parametrize("other_checkout", [False, True], ids=["empty-cwd", "other-checkout"])
def test_registered_tray_starts_without_arguments_outside_repository(
    isolated_env: dict[str, str], other_checkout: bool,
) -> None:
    with TemporaryDirectory(prefix="quota-tray-startup-") as directory:
        outside = Path(directory).resolve()
        assert not outside.is_relative_to(tray.ROOT.resolve()), "自启用例必须在仓库外构建"
        output = outside / "托盘 output"
        cwd = outside / "login cwd"
        cwd.mkdir()
        if other_checkout:
            package = cwd / "quota_dashboard"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "__main__.py").write_text('raise SystemExit("启动了工作目录中的旧副本")\n', encoding="utf-8")
        subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(tray.BUILD), "-OutputDirectory", str(output)],
            cwd=cwd, check=True, capture_output=True, timeout=240,
        )

        exe = output / "QuotaTray.exe"
        assert tray.self_test(exe, "startup", {"action": "toggle"}, isolated_env)["enabled"] is True
        [(_, command, value_type)] = tray.startup_values(isolated_env)
        assert value_type == tray.winreg.REG_SZ
        assert command == f'"{exe}"'
        env = {**isolated_env, "QUOTA_TRAY_TEST_CALLBACKS_ONLY": "1"}
        env.pop("QUOTA_TRAY_REPO_ROOT", None)
        with tray.process_job() as (kernel, job), subprocess.Popen(
            command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
        ) as process:
            try:
                tray.assign_to_job(kernel, job, process)
                session = tray.TraySession(process)
                start = session.send("start")
                assert start["tray_ready"] is True, start
                port = start["port"]
                status, body = tray.request(port, "/api/health")
                assert status == 200
                health = json.loads(body)
                assert health["service"] == "quota-dashboard"
                assert health["identity"] == start["backend_identity"]
                assert health["pid"] == start["backend_pid"]
                stopped = session.send("menu", item="退出")
                assert stopped["tray_registered"] is False and stopped["webview_closed"] is True
                assert process.wait(timeout=tray.TIMEOUT) == 0
                tray.wait_for_job_exit(kernel, job)
                assert not tray.can_connect(port)
            finally:
                if process.poll() is None:
                    process.kill()
