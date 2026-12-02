"""解析 Antigravity CLI 状态栏的本机额度快照。"""
from __future__ import annotations

import json
import math
import os
import re
import shlex
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from ..storage import default_state_path

SCHEMA_VERSION = 1
SOURCE = "antigravity_cli_statusline"
OFFICIAL_LINKS = {
    "google_one_credits": "https://one.google.com/ai/activity",
    "gemini_apps_usage": "https://gemini.google.com/",
}
STATUSLINE_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "agy_statusline.py"
# 桶 ID 是标识符，拒绝邮箱、路径和自由文本形状的键。
BUCKET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def snapshot_path() -> Path:
    override = os.environ.get("QUOTA_GOOGLE_SNAPSHOT_FILE")
    return Path(override) if override else default_state_path().with_name("google-statusline.json")


def _reject_json_constant(_: str) -> None:
    raise ValueError("JSON 不允许非有限数字。")


def decode_json(data: bytes) -> object:
    return json.loads(data.decode("utf-8"), parse_constant=_reject_json_constant)


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _nonnegative_number(value: object) -> TypeGuard[int | float]:
    return (type(value) is int and value >= 0) or (type(value) is float and math.isfinite(value) and value >= 0)


def filter_quota(raw_quota: object) -> dict[str, dict[str, Any]]:
    """按官方字段白名单过滤动态桶，保留真实零和停用状态。"""
    if not isinstance(raw_quota, dict):
        return {}
    quota: dict[str, dict[str, Any]] = {}
    for bucket_id, raw in raw_quota.items():
        if not isinstance(bucket_id, str) or not BUCKET_ID.fullmatch(bucket_id) or not isinstance(raw, dict):
            continue
        bucket: dict[str, Any] = {}
        fraction = raw.get("remaining_fraction")
        if _nonnegative_number(fraction) and fraction <= 1:
            bucket["remaining_fraction"] = fraction
        amount = raw.get("remaining_amount")
        if _nonnegative_number(amount):
            bucket["remaining_amount"] = amount
        if type(raw.get("disabled")) is bool:
            bucket["disabled"] = raw["disabled"]
        if _timestamp(raw.get("reset_time")) is not None:
            bucket["reset_time"] = raw["reset_time"]
        seconds = raw.get("reset_in_seconds")
        if type(seconds) is int and seconds >= 0:
            bucket["reset_in_seconds"] = seconds
        if bucket:
            quota[bucket_id] = bucket
    return quota


def statusline_config() -> dict[str, Any]:
    if os.name == "nt":
        # cmd /c 去掉首尾引号后，解释器与脚本路径仍各自带引号。
        command = f'""{sys.executable}" -B "{STATUSLINE_SCRIPT}""'
    else:
        command = shlex.join((sys.executable, "-B", str(STATUSLINE_SCRIPT)))
    return {"statusLine": {
        "type": "command", "enabled": True, "stack_with_default": True, "command": command,
    }}


def read_snapshot() -> dict[str, Any]:
    """读取并校验快照，无论文件状态如何都提供配置和官方入口。"""
    result: dict[str, Any] = {
        "state": "invalid",
        "source": SOURCE,
        "observed_at": None,
        "quota": {},
        "official_links": OFFICIAL_LINKS,
        "statusline_config": statusline_config(),
    }
    try:
        payload = decode_json(snapshot_path().read_bytes())
    except FileNotFoundError:
        return {**result, "state": "missing"}
    except (OSError, ValueError, RecursionError):
        return result
    if not isinstance(payload, dict):
        return result
    version = payload.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION or payload.get("source") != SOURCE:
        return result
    observed_at = _timestamp(payload.get("observed_at"))
    if observed_at is None or observed_at.utcoffset() != timedelta(0):
        return result
    quota = filter_quota(payload.get("quota"))
    if quota:
        result.update(state="ready", observed_at=payload["observed_at"], quota=quota)
    return result
