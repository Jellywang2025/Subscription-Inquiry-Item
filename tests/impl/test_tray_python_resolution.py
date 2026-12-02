"""验证 Windows 托盘仅从可信的绝对路径启动 Python。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.contract import test_windows_tray_host as tray
from tests.contract.test_windows_tray_host import isolated_env, native_build


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 原生托盘")
@pytest.mark.parametrize("source", ["sidecar", "path", "missing", "junction"])
def test_tray_never_resolves_python_from_current_directory(
    native_build: tuple[Path, str], isolated_env: dict[str, str], tmp_path: Path, source: str,
    request: pytest.FixtureRequest,
) -> None:
    release = tmp_path / "release"
    built = tray.built_exe(native_build)
    cwd = tmp_path / "working-parent" / "working"
    shutil.copytree(tray.ROOT / "quota_dashboard", cwd / "quota_dashboard", ignore=shutil.ignore_patterns("__pycache__"))
    # 同名占位文件不可执行，用于检测宿主是否错误选中工作目录。
    (cwd / "python.exe").write_text("不可执行的测试占位文件", encoding="utf-8")
    assert not (cwd / ".venv").exists()

    env = {**isolated_env, "PATH": os.pathsep.join(["", ".", "relative", str(cwd)])}
    env.pop("QUOTA_TRAY_PYTHON", None)
    trusted = Path(sys.executable)
    if source == "path":
        env["PATH"] += os.pathsep + str(trusted.parent)

    if source == "junction":
        pwsh = shutil.which("pwsh")
        assert pwsh
        junction = tmp_path / "working-junction"
        subprocess.run(
            [pwsh, "-NoProfile", "-Command",
             "New-Item -ItemType Junction -Path $env:QUOTA_TEST_LINK -Target $env:QUOTA_TEST_TARGET | Out-Null"],
            env={**env, "QUOTA_TEST_LINK": str(junction), "QUOTA_TEST_TARGET": str(cwd.parent)},
            check=True, capture_output=True, timeout=tray.TIMEOUT,
        )
        # 仅移除测试创建的 Junction，统一门禁清理目录时便不会遇到重解析点。
        request.addfinalizer(junction.rmdir)
        aliased = junction / cwd.name
        assert aliased.samefile(cwd)
        env["PATH"] += os.pathsep + str(aliased)

        # 独立构建目录没有 .venv，必须跳过 Junction 再记录可信解释器。
        native = tmp_path / "build-project" / "native"
        shutil.copytree(tray.BUILD.parent, native, ignore=shutil.ignore_patterns(".build"))
        cache = native / ".build"
        cache.mkdir()
        for package in (tray.BUILD.parent / ".build").glob("*.nupkg"):
            shutil.copy2(package, cache)
        build_env = {**env, "PATH": env["PATH"] + os.pathsep + str(trusted.parent)}
        build = subprocess.run(
            [pwsh, "-NoProfile", "-File", str(native / "build.ps1"), "-OutputDirectory", str(release)],
            cwd=cwd, env=build_env, capture_output=True, encoding="utf-8", timeout=240,
        )
        assert build.returncode == 0, build.stderr
    else:
        shutil.copytree(built.parent, release)

    config = release / "QuotaTray.runtime.json"
    recorded = Path(json.loads(config.read_text(encoding="utf-8"))["python_executable"])
    assert recorded.is_absolute() and recorded.is_file()
    if source == "junction":
        assert recorded.samefile(trusted)
    settings = {"repo_root": str(cwd)}
    if source == "sidecar":
        settings["python_executable"] = str(recorded)
    config.write_text(json.dumps(settings), encoding="utf-8")

    with tray.process_job() as (kernel, job), subprocess.Popen(
        [str(release / "QuotaTray.exe"), "--callbacks-only", "--repo-root", str(cwd)],
        cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
    ) as process:
        try:
            tray.assign_to_job(kernel, job, process)
            session = tray.TraySession(process)
            start = session.send("start")
            if source in {"missing", "junction"}:
                assert start["tray_ready"] is False and "找不到 Python 解释器的有效绝对路径" in start["error"]
                assert process.wait(timeout=tray.TIMEOUT) == 1
            else:
                assert start["tray_ready"] is True, start
                status, body = tray.request(start["port"], tray.HEALTH)
                assert status == 200
                assert json.loads(body)["identity"] == start["backend_identity"]
                session.send("menu", item="退出")
                assert process.wait(timeout=tray.TIMEOUT) == 0
            tray.wait_for_job_exit(kernel, job)
        finally:
            if process.poll() is None:
                process.kill()
