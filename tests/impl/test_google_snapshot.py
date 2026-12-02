"""覆盖状态栏命令、读取校验和快照原子替换的异常路径。"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from quota_dashboard.sources import google_snapshot
from scripts import agy_statusline

SOURCE = "antigravity_cli_statusline"
OBSERVED = "2026-01-17T08:43:00Z"
MINIMAL = {
    "schema_version": 1,
    "source": SOURCE,
    "observed_at": OBSERVED,
    "quota": {"gemini-weekly": {"remaining_fraction": 0}},
}


@pytest.fixture
def snapshot_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "quota snapshot.json"
    monkeypatch.setenv("QUOTA_GOOGLE_SNAPSHOT_FILE", str(path))
    return path


@pytest.mark.parametrize(("field", "value"), [
    ("schema_version", True),
    ("schema_version", 2),
    ("source", "other"),
    ("observed_at", "2026-01-17T08:43:00"),
    ("observed_at", "2026-01-17T08:43:00+08:00"),
    ("observed_at", "2026-02-31T08:43:00Z"),
    ("quota", {}),
])
def test_reader_requires_supported_snapshot_envelope(
    snapshot_path: Path, field: str, value: Any,
) -> None:
    snapshot_path.write_text(json.dumps({**MINIMAL, field: value}), encoding="utf-8")
    snapshot = google_snapshot.read_snapshot()
    assert snapshot["state"] == "invalid"
    assert snapshot["observed_at"] is None
    assert snapshot["quota"] == {}


def test_reader_filters_invalid_bucket_fields_and_sensitive_keys(snapshot_path: Path) -> None:
    snapshot_path.write_text(json.dumps({
        **MINIMAL,
        "email": "synthetic@example.invalid",
        "quota": {
            "account@example.invalid": {"remaining_fraction": 0},
            "C:/workspace": {"remaining_fraction": 0},
            "malformed-fraction": {"remaining_fraction": True, "reset_in_seconds": -1},
            "future.window-2": {
                "disabled": False, "remaining_amount": 0, "remaining_fraction": 1.01,
                "reset_time": "2026-01-18T21:27:00.123456789Z", "reset_in_seconds": 0,
                "session_id": "synthetic-session",
            },
        },
    }), encoding="utf-8")
    snapshot = google_snapshot.read_snapshot()
    assert snapshot["state"] == "ready"
    assert snapshot["observed_at"] == OBSERVED
    assert "email" not in snapshot
    assert snapshot["quota"] == {"future.window-2": {
        "disabled": False, "remaining_amount": 0,
        "reset_time": "2026-01-18T21:27:00.123456789Z", "reset_in_seconds": 0,
    }}


def test_configured_command_and_reader_share_default_local_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    local_app_data = tmp_path / "Local AppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("QUOTA_GOOGLE_SNAPSHOT_FILE", raising=False)
    command = google_snapshot.read_snapshot()["statusline_config"]["statusLine"]["command"]
    # 模拟 Antigravity 调用系统 shell，使测试也覆盖复制配置里的命令引号。
    args = f"cmd.exe /d /c {command}" if os.name == "nt" else ["sh", "-c", command]
    result = subprocess.run(
        args, cwd=tmp_path, input=b'{"product":"antigravity","quota":{"gemini-weekly":{"remaining_fraction":0}}}',
        capture_output=True, timeout=5, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == b""
    assert (local_app_data / "quota-dashboard" / "google-statusline.json").is_file()
    assert google_snapshot.read_snapshot()["quota"] == MINIMAL["quota"]


@pytest.mark.parametrize("recovers", [True, False])
def test_atomic_replacement_retries_windows_file_occupation_and_cleans_up(
    snapshot_path: Path, monkeypatch: pytest.MonkeyPatch, recovers: bool,
) -> None:
    snapshot_path.write_bytes(b"previous snapshot")
    attempts = 0

    def replace(source: Path, target: Path) -> None:
        nonlocal attempts
        attempts += 1
        assert source.parent == target.parent
        if attempts == 1 or not recovers:
            error = PermissionError("模拟 Windows 文件短时占用")
            setattr(error, "winerror", 32)
            raise error
        os.replace(source, target)

    monkeypatch.setattr(agy_statusline, "os", SimpleNamespace(replace=replace))
    if recovers:
        agy_statusline.write_snapshot(snapshot_path, MINIMAL)
        assert attempts == 2
        assert json.loads(snapshot_path.read_bytes()) == MINIMAL
    else:
        with pytest.raises(PermissionError):
            agy_statusline.write_snapshot(snapshot_path, MINIMAL)
        assert attempts > 1
        assert snapshot_path.read_bytes() == b"previous snapshot"
    assert list(snapshot_path.parent.iterdir()) == [snapshot_path]
