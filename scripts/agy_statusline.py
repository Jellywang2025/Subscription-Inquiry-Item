"""从官方 Antigravity CLI 状态栏回调写入一份脱敏的本机额度快照。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# 作为文件启动时，脚本目录是 sys.path 的入口，补上项目根目录。
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quota_dashboard.sources.google_snapshot import SCHEMA_VERSION, SOURCE, decode_json, filter_quota, snapshot_path


def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    """写入同目录的临时文件，在关闭写入句柄后原子替换。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".google-quota-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(snapshot, stream, allow_nan=False)
            stream.write("\n")
        for delay in (0.025, 0.05, 0.1):
            try:
                os.replace(temporary, path)
                return
            except OSError as error:
                # Windows 文件打开或杀软短时占用可能阻挡替换。
                if getattr(error, "winerror", None) not in (5, 32, 33):
                    raise
                time.sleep(delay)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    try:
        payload = decode_json(sys.stdin.buffer.read())
    except (ValueError, RecursionError):
        sys.stderr.buffer.write("状态栏输入不是有效的 JSON。\n".encode("utf-8"))
        return 2
    if not isinstance(payload, dict) or payload.get("product") != "antigravity":
        return 0
    quota = filter_quota(payload.get("quota"))
    if not quota:
        return 0
    try:
        write_snapshot(snapshot_path(), {
            "schema_version": SCHEMA_VERSION,
            "source": SOURCE,
            "observed_at": datetime.now(UTC).isoformat(timespec="microseconds"),
            "quota": quota,
        })
    except OSError:
        sys.stderr.buffer.write("无法写入 Antigravity 额度快照。\n".encode("utf-8"))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
