"""AC-12：通过伴随脚本、回环 HTTP 和 Chrome 验证 Google AI 状态栏快照。"""

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from deepseek_source import DeepSeekSource
from test_deepseek_balance import Browser, open_chrome, poll, run_dashboard
from test_local_noauth_security import Dashboard
from test_startup_dashboard import ROOT
from test_subscription_admin_entry import SETTINGS, observe, open_entry, wait_for


SCRIPT = ROOT / "scripts" / "agy_statusline.py"
SNAPSHOT_API = "/api/google/snapshot"
SOURCE = "antigravity_cli_statusline"
GOOGLE_ONE = "https://one.google.com/ai/activity"
GEMINI_APPS = "https://gemini.google.com/"
OBSERVED = "2026-01-17T08:43:00Z"
RESET = "2026-01-18T21:27:00Z"
QUOTA = {
    "gemini-weekly": {"remaining_fraction": 0, "reset_time": RESET, "reset_in_seconds": 132240},
    "synthetic-count": {"remaining_amount": 0},
    "synthetic-paused": {"disabled": True, "reset_time": RESET},
    "synthetic-dynamic": {"remaining_fraction": 0.625},
}


@pytest.fixture
def snapshot_file(tmp_path: Path) -> Path:
    return tmp_path / "Google quota snapshot.json"


@pytest.fixture
def agy_settings(tmp_path: Path) -> Path:
    settings = tmp_path / "profile" / ".agy" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_bytes(b'{"statusLine":{"enabled":false}}\n')
    return settings


def isolated_environment(snapshot_file: Path) -> dict[str, str]:
    home = snapshot_file.parent / "profile"
    return {
        "QUOTA_GOOGLE_SNAPSHOT_FILE": str(snapshot_file),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "local-app-data"),
        "APPDATA": str(home / "app-data"),
        "CODEX_HOME": str(home / "codex"),
        "PATH": str(Path(sys.executable).parent),
        "GOOGLE_APPLICATION_CREDENTIALS": "",
        "GOOGLE_API_KEY": "",
        "GEMINI_API_KEY": "",
    }


@contextmanager
def google_dashboard(snapshot_file: Path) -> Iterator[Dashboard]:
    unavailable = "http://127.0.0.1:1"
    with run_dashboard(
        DeepSeekSource(unavailable),
        snapshot_file.parent,
        **isolated_environment(snapshot_file),
        QUOTA_STATE_FILE=str(snapshot_file.with_name("dashboard-state.json")),
        QUOTA_CODEX_BASE_URL=unavailable,
        QUOTA_CODEX_AUTH_BASE_URL=unavailable,
        QUOTA_MIMO_BASE_URL=unavailable,
        QUOTA_CODEX_ACCESS_TOKEN="",
        DEEPSEEK_API_KEY="",
        MIMO_API_KEY="",
    ) as origin:
        port = urlsplit(origin).port
        assert port is not None, origin
        yield Dashboard(origin.rstrip("/"), port, snapshot_file.with_name("dashboard-state.json"))


def seed_snapshot(path: Path, observed: str = OBSERVED) -> None:
    # 保留格式差异，回环读端即使重新序列化成等价 JSON 也能被检测到。
    path.write_text(json.dumps({
        "schema_version": 1, "source": SOURCE, "observed_at": observed, "quota": QUOTA,
    }, indent=2) + "\n", encoding="utf-8")


def file_fingerprint(path: Path) -> tuple[bytes, int, int, int]:
    info = path.stat()
    return path.read_bytes(), info.st_dev, info.st_ino, info.st_mtime_ns


def invoke_statusline(path: Path, payload: str) -> subprocess.CompletedProcess[str]:
    assert SCRIPT.is_file(), f"缺少 AC-12 伴随脚本入口 {SCRIPT.relative_to(ROOT)}"
    # 子进程仅继承运行 Python 所需的系统环境，工作目录和用户配置目录均隔离。
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update(isolated_environment(path))
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT)], input=payload, encoding="utf-8",
        capture_output=True, cwd=path.parent, env=env, timeout=5, check=False,
    )


def send_quota(path: Path, quota: dict[str, Any]) -> dict[str, Any]:
    result = invoke_statusline(path, json.dumps({
        "product": "antigravity",
        "quota": quota,
        "email": "synthetic-user@example.invalid",
        "cwd": "C:/synthetic/private/workspace",
        "session_id": "synthetic-session-id",
        "conversation": {"text": "synthetic private conversation"},
        "credentials": {"access_token": "synthetic-token-never-valid"},
        "future_field": "synthetic unknown value",
    }))
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert path.is_file(), f"有效状态栏回调应在隔离路径生成快照 {path}"
    return json.loads(path.read_bytes())


def observed_at(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    assert timestamp.utcoffset() is not None, "快照接收时间应带有时区"
    return timestamp


def assert_zeroes(quota: dict[str, Any]) -> None:
    for bucket, field in (("gemini-weekly", "remaining_fraction"), ("synthetic-count", "remaining_amount")):
        remaining = quota[bucket][field]
        assert type(remaining) in (float, int) and remaining == 0, (bucket, remaining)


def test_ac12_statusline_atomically_replaces_snapshot_with_allowlisted_fields(snapshot_file: Path) -> None:
    seed_snapshot(snapshot_file)
    previous_file = snapshot_file.stat()
    now = datetime.now(UTC)
    snapshot = send_quota(snapshot_file, {
        **QUOTA,
        "gemini-weekly": {**QUOTA["gemini-weekly"], "api_key": "synthetic-never-a-key", "future_field": "discard"},
        "synthetic-invalid": {"conversation_text": "synthetic private message"},
    })

    assert set(snapshot) == {"schema_version", "source", "observed_at", "quota"}
    assert type(snapshot["schema_version"]) is int and snapshot["schema_version"] > 0
    assert snapshot["source"] == SOURCE
    assert now - timedelta(seconds=1) <= observed_at(snapshot["observed_at"]) <= datetime.now(UTC)
    assert snapshot["quota"] == QUOTA
    assert_zeroes(snapshot["quota"])
    assert snapshot["quota"]["synthetic-paused"]["disabled"] is True
    assert not os.path.samestat(previous_file, snapshot_file.stat()), "应原子替换快照文件，避免原地截断"


@pytest.mark.parametrize(("payload", "valid_json"), [
    pytest.param('{"product":"antigravity","quota":', False, id="malformed-json"),
    pytest.param('{"product":"antigravity"}', True, id="missing-quota"),
    pytest.param('{"product":"antigravity","quota":{}}', True, id="empty-quota"),
    pytest.param(json.dumps({"product": "other", "quota": QUOTA}), True, id="other-product"),
])
def test_ac12_statusline_rejected_frame_preserves_existing_snapshot(
    snapshot_file: Path, payload: str, valid_json: bool,
) -> None:
    seed_snapshot(snapshot_file)
    original = file_fingerprint(snapshot_file)
    result = invoke_statusline(snapshot_file, payload)
    assert (result.returncode == 0) is valid_json, (result.returncode, result.stderr)
    assert file_fingerprint(snapshot_file) == original


def read_snapshot(dashboard: Dashboard) -> dict[str, Any]:
    response = dashboard.request("GET", SNAPSHOT_API)
    assert response.status == 200, f"GET {SNAPSHOT_API} 应返回状态 JSON，实得 HTTP {response.status}"
    data = json.loads(response.body)
    assert isinstance(data, dict), data
    return data


def official_urls(links: Any) -> set[str]:
    # 接受网址清单或带标签的链接对象，验证公开链接目标。
    values = links.values() if isinstance(links, dict) else links
    urls = set()
    for link in values:
        if isinstance(link, dict):
            link = link.get("url") or link.get("href")
        if isinstance(link, str):
            urls.add(link)
    return urls


def statusline_options(config: Any) -> dict[str, Any]:
    if isinstance(config, str):
        config = json.loads(config)
    assert isinstance(config, dict), config
    options = config.get("statusLine", config)
    assert isinstance(options, dict), config
    assert options["stack_with_default"] is True, options
    return options


@pytest.mark.parametrize("state", ["missing", "ready", "invalid"])
def test_ac12_snapshot_http_reads_and_refresh_leave_snapshot_untouched(snapshot_file: Path, state: str) -> None:
    if state == "ready":
        seed_snapshot(snapshot_file)
    elif state == "invalid":
        snapshot_file.write_bytes(b'{"schema_version":1,"quota":')
    original = None if state == "missing" else file_fingerprint(snapshot_file)

    with google_dashboard(snapshot_file) as dashboard:
        first = read_snapshot(dashboard)
        assert first["state"] == state, first
        if state == "ready":
            assert first["source"] == SOURCE
            assert observed_at(first["observed_at"]) == observed_at(OBSERVED)
            quota = first["quota"]
            assert set(quota) == set(QUOTA), quota
            assert_zeroes(quota)
            assert quota["synthetic-paused"]["disabled"] is True
            assert quota["synthetic-dynamic"]["remaining_fraction"] == 0.625
            for bucket in ("gemini-weekly", "synthetic-paused"):
                assert observed_at(quota[bucket]["reset_time"]) == observed_at(RESET)
            assert {GOOGLE_ONE, GEMINI_APPS} <= official_urls(first["official_links"])
            statusline_options(first["statusline_config"])

        for _ in range(2):
            refresh = dashboard.request("POST", "/api/refresh", headers={"Origin": dashboard.origin})
            assert refresh.status == 200 and json.loads(refresh.body)["status"] == "ok"
            current = read_snapshot(dashboard)
            assert current["state"] == state
            assert current.get("observed_at") == first.get("observed_at")
            if original is None:
                assert not snapshot_file.exists()
            else:
                assert file_fingerprint(snapshot_file) == original


def test_ac12_reopened_reader_sees_new_frame_and_same_quota_advances_time(snapshot_file: Path) -> None:
    before = send_quota(snapshot_file, {
        **QUOTA, "gemini-weekly": {**QUOTA["gemini-weekly"], "remaining_fraction": 0.75},
    })
    with google_dashboard(snapshot_file) as dashboard:
        first = read_snapshot(dashboard)
        assert first["state"] == "ready" and first["quota"]["gemini-weekly"]["remaining_fraction"] == 0.75

    # 已关闭读取进程。跨过一秒边界，允许写端采用秒级接收时间精度。
    time.sleep(1.05)
    next_frame = send_quota(snapshot_file, QUOTA)
    assert observed_at(next_frame["observed_at"]) > observed_at(before["observed_at"])
    time.sleep(1.05)
    same_quota = send_quota(snapshot_file, QUOTA)
    assert same_quota["quota"] == next_frame["quota"] == QUOTA
    assert observed_at(same_quota["observed_at"]) > observed_at(next_frame["observed_at"])

    original = file_fingerprint(snapshot_file)
    with google_dashboard(snapshot_file) as reopened:
        current = read_snapshot(reopened)
        assert current["state"] == "ready"
        assert_zeroes(current["quota"])
        assert observed_at(current["observed_at"]) == observed_at(same_quota["observed_at"])
    assert file_fingerprint(snapshot_file) == original


def google_section(expression: str) -> str:
    return f"""(() => {{
        const heading = shown('main :is(h1,h2,h3,h4,h5,h6,[role=heading])').find(element =>
            /^Google\\s*AI\\s*[（(]Antigravity[）)]$/i.test(element.innerText.trim()));
        const section = heading?.closest('section, article, fieldset, [role=region]') ?? heading?.parentElement;
        return section ? ({expression}) : null;
    }})()"""


@contextmanager
def settings_chrome(snapshot_file: Path) -> Iterator[Browser]:
    with google_dashboard(snapshot_file) as dashboard, open_chrome(snapshot_file.parent) as browser:
        # 在浏览器剪贴板边界捕获真实点击产生的文本，避免触及系统剪贴板。
        browser.call("Page.enable")
        browser.call("Page.addScriptToEvaluateOnNewDocument", source="""
            window.contractClipboard = '';
            Object.defineProperty(navigator.clipboard, 'writeText', {
                value: async text => { window.contractClipboard = text; },
            });
        """)
        open_entry(browser, dashboard.origin + "/?view=settings", SETTINGS)
        assert wait_for(browser, google_section("true")), "配置管理应显示 Google AI（Antigravity）配置区"
        yield browser


def test_ac12_chrome_shows_and_copies_official_statusline_json(snapshot_file: Path, agy_settings: Path) -> None:
    original = file_fingerprint(agy_settings)
    with settings_chrome(snapshot_file) as browser:
        visible_json = poll(lambda: observe(browser, google_section("""
            shown('pre, code, textarea, input[readonly]', section)
                .map(element => element.value ?? element.innerText)
                .find(text => /"statusLine"/.test(text)) ?? ''
        """)), bool)
        assert visible_json, "Google 配置区应展示可复制的官方 statusLine JSON"
        displayed = json.loads(visible_json)
        assert "statusLine" in displayed
        options = statusline_options(displayed)
        command = options["command"]
        assert isinstance(command, str)
        assert os.path.normcase(str(SCRIPT)) in os.path.normcase(command.replace("/", os.sep)), command

        assert browser.click_control(r"^(?:一键)?复制(?:\s*(?:配置|JSON|statusLine)(?:\s*JSON)?)?$"), (
            "Google 配置区应提供一键复制按钮"
        )
        copied = poll(lambda: browser.evaluate("window.contractClipboard"), bool)
        assert copied and json.loads(copied) == displayed, "复制所得 JSON 应与界面展示的配置一致"
    assert file_fingerprint(agy_settings) == original
    assert not snapshot_file.exists()


@pytest.mark.parametrize("ready", [False, True], ids=["missing", "ready"])
def test_ac12_chrome_reports_local_snapshot_state_and_receive_time(snapshot_file: Path, ready: bool) -> None:
    if ready:
        seed_snapshot(snapshot_file)
    with settings_chrome(snapshot_file) as browser:
        if not ready:
            missing = google_section("/未(?:收到|检测到|发现)|暂无|尚无|缺失|不存在/.test(section.innerText)")
            assert wait_for(browser, missing), "当前没有快照时应显示待接收状态"
            return

        # 同时检查日期和时分，接受 UTC 或浏览器本地时间。
        assert wait_for(browser, google_section(f"""(() => {{
            const text = section.innerText;
            const observed = new Date({json.dumps(OBSERVED)});
            const hasObservedTime = [{{timeZone: 'UTC'}}, {{}}].some(timeZone => {{
                const formatter = new Intl.DateTimeFormat('zh-CN', {{
                    year: 'numeric', month: 'numeric', day: 'numeric',
                    hour: '2-digit', minute: '2-digit', hourCycle: 'h23', ...timeZone,
                }});
                const parts = Object.fromEntries(formatter.formatToParts(observed).map(part => [part.type, part.value]));
                const date = new RegExp(`${{parts.year}}[-/.年]0?${{parts.month}}[-/.月]0?${{parts.day}}`);
                return date.test(text) && text.includes(`${{parts.hour}}:${{parts.minute}}`);
            }});
            return /已(?:接收|收到|检测到|就绪|连接)|快照(?:可用|就绪)|历史快照|状态\\s*[:：]?\\s*(?:正常|就绪|可用)/.test(text)
                && /快照接收时间/.test(text) && hasObservedTime;
        }})()""")), f"应显示本机快照状态及接收时间 {OBSERVED}"


def test_ac12_chrome_exposes_official_google_usage_links(snapshot_file: Path) -> None:
    with settings_chrome(snapshot_file) as browser:
        assert wait_for(browser, google_section(f"""(() => {{
            const links = shown('a[href]', section);
            const hasLink = (url, label) => links.some(link =>
                link.href === url && label.test(link.getAttribute('aria-label') || link.innerText));
            return hasLink({json.dumps(GOOGLE_ONE)}, /Google\\s*One.*(?:积分|活动)/i)
                && hasLink({json.dumps(GEMINI_APPS)}, /Gemini\\s*Apps/i)
                && /设置\\s*→\\s*使用限额/.test(section.innerText);
        }})()""")), "缺少 Google One AI 积分、Gemini Apps 用量或「设置 → 使用限额」指引"
