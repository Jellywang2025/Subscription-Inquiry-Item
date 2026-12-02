"""AC-11 通过 Chrome、公开 HTTP 与受控 Codex 回执验证本机绑定。"""

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from threading import Thread
from typing import Any
from urllib.request import ProxyHandler, build_opener

import pytest

from codex_device_source import EXCHANGE_PATH, FIRST, CodexDeviceSource, id_token, serve_codex_device
from deepseek_source import DeepSeekSource, Request
from test_codex_windows import CODEX_USER_AGENT_PREFIX, USAGE_BASE_PATH, USAGE_PATH, has_percent
from test_deepseek_balance import Browser, open_chrome, run_dashboard
from test_subscription_admin_entry import OVERVIEW, SETTINGS, observe, open_entry, wait_for
from test_subscription_codex_device_login import (
    CONNECTED, assert_auth_route, main_matches, refresh_now, set_field,
)
from test_subscription_codex_second_account import CHECK, LONG_WINDOW, SHORT_WINDOW, account_action, start_authorization
from test_subscription_deepseek_account import ACCOUNT_NAME, card_text, resize, settings, submit, type_into, view


LOCAL = "contract-local-account"
DEVICE = FIRST.account_id
LOCAL_TOKEN = "contract-local-cli-access-x482"
LOCAL_REFRESH = "contract-local-cli-refresh-y753"
SECRETS = (LOCAL_TOKEN, LOCAL_REFRESH, FIRST.token, f"contract-refresh-{FIRST.number}", id_token(DEVICE))
VALID_AUTH = json.dumps({"tokens": {"account_id": LOCAL, "access_token": LOCAL_TOKEN, "refresh_token": LOCAL_REFRESH}})
LOCAL_BIND = r"一键绑定本机已登录\s*Codex(?:\s+CLI)?$"
DEVICE_ENTRY = r"^(?:保存并去授权|设备码授权添加新账号)$"
DEVICE_NAME = "独立设备码账号"
RESET_5H = int(datetime(2031, 2, 3, 4, 17, tzinfo=UTC).timestamp())
RESET_WEEK = int(datetime(2031, 2, 8, 9, 43, tzinfo=UTC).timestamp())
LOOPBACK_HTTP = build_opener(ProxyHandler({}))


@dataclass
class UsageSource:
    origin: str
    used: dict[str, tuple[int, int]] = field(default_factory=lambda: {LOCAL: (22, 63), DEVICE: (41, 14)})
    requests: Queue[tuple[str, bool]] = field(default_factory=Queue)

    def take_requests(self) -> set[tuple[str, bool]]:
        result: set[tuple[str, bool]] = set()
        while not self.requests.empty():
            result.add(self.requests.get_nowait())
        return result


@contextmanager
def serve_usage() -> Iterator[UsageSource]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            bearer = self.headers.get("Authorization")
            account = {f"Bearer {LOCAL_TOKEN}": LOCAL, f"Bearer {FIRST.token}": DEVICE}.get(bearer or "", "")
            account_header = self.headers.get("ChatGPT-Account-Id")
            # 既有设备码查询可省略账户头，但不得误用本机 CLI 的账户头。
            routed = account_header == account or (account == DEVICE and not account_header)
            ok = (self.path == USAGE_PATH and bool(account) and routed
                  and self.headers.get("User-Agent", "").startswith(CODEX_USER_AGENT_PREFIX))
            source.requests.put((account, ok))
            if not ok:
                self.send_error(401)
                return
            short, weekly = source.used[account]
            body = json.dumps({"plan_type": "pro", "rate_limit": {
                "primary_window": {"used_percent": short, "limit_window_seconds": 18000, "reset_at": RESET_5H},
                "secondary_window": {"used_percent": weekly, "limit_window_seconds": 604800, "reset_at": RESET_WEEK},
            }}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        source = UsageSource(f"http://127.0.0.1:{server.server_port}")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield source
        finally:
            server.shutdown()
            thread.join()


def trace_browser_http(browser: Browser) -> None:
    # 旁听浏览器真实请求及响应，绑定 API 的具体路径由实现选择。
    browser.call("Page.addScriptToEvaluateOnNewDocument", source=f"""(() => {{
        const secrets = {json.dumps(SECRETS)};
        const originalFetch = window.fetch.bind(window);
        window.fetch = async (input, options) => {{
            const response = await originalFetch(input, options);
            if (new URL(response.url).origin === location.origin) {{
                const body = await response.clone().text();
                const headers = [...response.headers.values()];
                const leaked = secrets.some(secret => body.includes(secret) || headers.some(h => h.includes(secret)));
                const method = (options?.method ?? input?.method ?? 'GET').toUpperCase();
                const writes = JSON.parse(sessionStorage.getItem('codex-contract-writes') ?? '[]');
                if (method !== 'GET' && method !== 'HEAD') writes.push(response.status);
                sessionStorage.setItem('codex-contract-writes', JSON.stringify(writes));
                if (leaked) sessionStorage.setItem('codex-contract-leak', '1');
            }}
            return response;
        }};
    }})()""")


@contextmanager
def dashboard(directory: Path, auth_contents: str | None = VALID_AUTH) -> Iterator[
    tuple[Browser, str, UsageSource, CodexDeviceSource, Path]
]:
    auth_file = directory / "isolated-cli" / "auth.json"
    auth_file.parent.mkdir()
    if auth_contents is not None:
        auth_file.write_text(auth_contents, encoding="utf-8")
    state_file = directory / "state.json"
    state_file.write_text('{"accounts": []}', encoding="utf-8")
    offline = "http://127.0.0.1:1"
    with (
        serve_usage() as usage,
        serve_codex_device((FIRST,)) as issuer,
        run_dashboard(
            DeepSeekSource(offline), directory,
            QUOTA_STATE_FILE=str(state_file), QUOTA_CODEX_AUTH_FILE=str(auth_file),
            QUOTA_CODEX_BASE_URL=usage.origin + USAGE_BASE_PATH, QUOTA_CODEX_AUTH_BASE_URL=issuer.origin,
            QUOTA_CODEX_ACCESS_TOKEN="", CODEX_HOME=str(directory / "empty-codex-home"),
            QUOTA_REFRESH_TEST_SECONDS_PER_MINUTE="60",
            DEEPSEEK_API_KEY="", MIMO_API_KEY="", QUOTA_MIMO_BASE_URL=offline,
        ) as origin,
        open_chrome(directory) as browser,
    ):
        trace_browser_http(browser)
        resize(browser, 1366, 900)
        yield browser, origin, usage, issuer, state_file
    assert_no_token((directory / "dashboard.log").read_text(encoding="utf-8", errors="replace"), "看板日志")


def assert_no_token(text: str, where: str) -> None:
    if any(secret in text for secret in SECRETS):
        pytest.fail(f"{where} 泄露了完整测试令牌")


def accounts(origin: str) -> dict[str, dict[str, Any]]:
    with LOOPBACK_HTTP.open(origin + "api/accounts", timeout=5) as response:
        assert response.status == 200
        assert_no_token(str(response.headers), "GET /api/accounts 响应头")
        raw = response.read().decode("utf-8")
    assert_no_token(raw, "GET /api/accounts")
    rows = json.loads(raw)["accounts"]
    assert isinstance(rows, list) and all(isinstance(row["id"], str) and row["id"] for row in rows)
    by_id = {row["id"]: row for row in rows}
    assert len(by_id) == len(rows), "每条账号记录应有独立标识"
    return by_id


def assert_browser_no_token(browser: Browser) -> None:
    leaked = observe(browser, f"""sessionStorage.getItem('codex-contract-leak') === '1' ||
        {json.dumps(SECRETS)}.some(secret => location.href.includes(secret) ||
            document.documentElement.outerHTML.includes(secret) ||
            [...document.querySelectorAll('input,textarea')].some(field => field.value.includes(secret)))""")
    assert not leaked, "浏览器收到的 HTTP 响应、页面或表单泄露了完整令牌"


def open_codex_add(browser: Browser, origin: str) -> None:
    open_entry(browser, settings(origin), SETTINGS)
    assert browser.click_when_ready(r"添加(?:第一条)?订阅$"), "配置管理应能打开添加订阅"
    assert wait_for(browser, "headings.includes('添加订阅')"), "应进入添加订阅"
    set_field(browser, "provider", "codex")
    assert wait_for(browser, f"""shown('main button, main a[href], main [role=button]').some(control =>
        new RegExp({json.dumps(DEVICE_ENTRY)}).test(control.getAttribute('aria-label') || control.innerText.trim()))"""), (
        "添加 Codex 应保留设备码授权入口"
    )


def click_local_bind(browser: Browser) -> None:
    assert browser.click_when_ready(LOCAL_BIND), "AC-11 添加 Codex 缺少可点击的「一键绑定本机已登录 Codex」入口"


def assert_windows(row: dict[str, Any], remaining: tuple[int, int]) -> None:
    assert (row.get("provider"), row.get("connection"), row.get("failed", False)) == ("codex", "connected", False)
    for label, percent, epoch in zip((SHORT_WINDOW, LONG_WINDOW), remaining, (RESET_5H, RESET_WEEK)):
        windows = [window for window in row["windows"] if label.search(window["label"])]
        assert len(windows) == 1, f"公开账号数据应有独立的额度窗口 {label.pattern!r}"
        assert windows[0]["remaining"] == percent
        reset = datetime.fromisoformat(windows[0]["reset"])
        assert reset.tzinfo is not None and reset.timestamp() == epoch, "API 应保存对应窗口的官方重置时刻"


def assert_overview(browser: Browser, row: dict[str, Any], remaining: tuple[int, int]) -> None:
    text = card_text(browser, row["name"])
    assert re.search(CONNECTED, text), "总览应展示已连接的 Codex 账号"
    short, weekly = SHORT_WINDOW.search(text), LONG_WINDOW.search(text)
    assert short and weekly, "总览应展示 5 小时及每周额度窗口"
    if short.start() < weekly.start():
        window_texts = (text[short.start():weekly.start()], text[weekly.start():])
    else:
        window_texts = (text[short.start():], text[weekly.start():short.start()])
    for window, percent, epoch in zip(window_texts, remaining, (RESET_5H, RESET_WEEK)):
        clock = datetime.fromtimestamp(epoch).strftime("%H:%M")
        assert has_percent(window, percent) and clock in window and "重置" in window, "总览应展示该窗口的余量和重置时间"


def bind_local(browser: Browser, origin: str) -> dict[str, Any]:
    open_codex_add(browser, origin)
    click_local_bind(browser)
    assert wait_for(browser, "JSON.parse(sessionStorage.getItem('codex-contract-writes') ?? '[]').some(s => s >= 200 && s < 300)"), (
        "一键绑定应通过公开 HTTP 写入成功"
    )
    assert_browser_no_token(browser)
    rows = accounts(origin)
    assert len(rows) == 1, "一键绑定应自动创建一条账号记录"
    row = next(iter(rows.values()))
    assert isinstance(row["name"], str) and row["name"], "本机绑定应自动生成可见账号名称"
    assert_windows(row, (78, 37))
    return row


def test_ac11_local_cli_binds_and_shows_both_quota_windows(tmp_path: Path) -> None:
    with dashboard(tmp_path) as (browser, origin, usage, issuer, _):
        row = bind_local(browser, origin)
        assert usage.take_requests() == {(LOCAL, True)}, "首次查询应使用隔离 auth.json 的令牌和账户头"
        assert not issuer.snapshot(), "本机绑定应免设备码授权"
        open_entry(browser, origin, OVERVIEW)
        assert wait_for(browser, main_matches(re.escape(row["name"]))), "总览应显示刚绑定的本机账号"
        assert_browser_no_token(browser)
        assert_overview(browser, row, (78, 37))
        with LOOPBACK_HTTP.open(settings(origin), timeout=5) as response:
            assert response.status == 200
            assert_no_token(str(response.headers), "配置管理页面响应头")
            assert_no_token(response.read().decode("utf-8"), "配置管理页面 HTML 响应")


@pytest.mark.parametrize(("auth_contents", "reason"), [
    pytest.param(None, r"找不到|未找到|不存在|未检测到.{0,16}(?:登录|凭据|文件)|"
                 r"(?:缺少|没有).{0,16}(?:登录|凭据|文件)|未(?:在本机)?登录", id="missing-file"),
    pytest.param('{"tokens":', r"损坏|无法解析|解析失败|格式.{0,10}(?:错误|无效|不正确|不合法)|"
                 r"(?:无效的|不是有效的?).{0,8}JSON", id="broken-json"),
    pytest.param(json.dumps({"tokens": {"account_id": LOCAL, "refresh_token": LOCAL_REFRESH}}),
                 r"(?:缺少|缺失|没有|未找到|未检测到|无(?:有效|可用)|无效).{0,20}(?:令牌|token)|"
                 r"(?:令牌|token).{0,20}(?:缺失|无效|不可用|不存在|为空)", id="missing-token"),
])
def test_ac11_invalid_cli_credentials_explain_failure_without_creating_account(
    tmp_path: Path, auth_contents: str | None, reason: str,
) -> None:
    with dashboard(tmp_path, auth_contents) as (browser, origin, usage, issuer, state_file):
        before = json.loads(state_file.read_text(encoding="utf-8"))
        open_codex_add(browser, origin)
        click_local_bind(browser)
        assert wait_for(browser, f"new RegExp({json.dumps(reason)}, 'i').test(document.body.innerText)"), (
            "页面应显示与本机凭据故障类型相符的中文原因"
        )
        assert_browser_no_token(browser)
        assert not accounts(origin), "绑定失败后公开列表应保持为空"
        assert json.loads(state_file.read_text(encoding="utf-8"))["accounts"] == before["accounts"], (
            "绑定失败后 state.json 应保留原有账号列表"
        )
        assert not usage.take_requests() and not issuer.snapshot(), "无法取得有效凭据时应在本机拒绝绑定"


def test_ac11_local_and_device_accounts_refresh_rename_and_delete_independently(tmp_path: Path) -> None:
    with dashboard(tmp_path) as (browser, origin, usage, issuer, state_file):
        local = bind_local(browser, origin)
        local_id = local["id"]
        assert usage.take_requests() == {(LOCAL, True)}

        open_codex_add(browser, origin)
        if not observe(browser, f"shown({json.dumps(ACCOUNT_NAME)}).length"):
            assert browser.click_control(DEVICE_ENTRY), "应可选择设备码授权"
            assert wait_for(browser, f"shown({json.dumps(ACCOUNT_NAME)}).length"), "应可填写设备码账号名称"
        type_into(browser, ACCOUNT_NAME, DEVICE_NAME)
        assert browser.click_control(DEVICE_ENTRY), "应可提交第二个 Codex 账号并进入设备码授权"
        assert wait_for(browser, "headings.includes('连接 Codex 账号')"), "应进入设备码授权页"
        pending = accounts(origin)
        assert pending.get(local_id) == local and len(pending) == 2, "新增设备码账号应保留原本机绑定"
        device_id = next(account_id for account_id in pending if account_id != local_id)
        device = pending[device_id]
        assert device["name"] == DEVICE_NAME
        assert_auth_route(browser, DEVICE_NAME, device_id)
        start_authorization(browser, issuer, DEVICE_NAME, FIRST)
        issuer.resolve(FIRST, "approved")
        browser.click_control(CHECK)
        assert issuer.received(Request("POST", EXCHANGE_PATH, True, identity=FIRST.user_code)), "应完成既有设备码换取令牌"
        assert wait_for(browser, main_matches(CONNECTED)), "第二个账号应连接成功"
        assert_browser_no_token(browser)
        assert usage.take_requests() == {(DEVICE, True)}, "设备码授权后的查询应使用该账号的独立令牌"
        both = accounts(origin)
        assert both[local_id] == local
        assert_windows(both[device_id], (59, 86))

        view(browser, OVERVIEW)
        usage.used = {LOCAL: (31, 48), DEVICE: (15, 74)}
        refresh_now(browser)
        assert usage.take_requests() == {(LOCAL, True), (DEVICE, True)}, "刷新应分别使用两个账号的凭据"
        both = accounts(origin)
        for account_id, remaining in ((local_id, (69, 52)), (device_id, (85, 26))):
            assert_windows(both[account_id], remaining)
            assert_overview(browser, both[account_id], remaining)
        assert_browser_no_token(browser)

        for account_id, other_id, new_name in ((local_id, device_id, "本机绑定已改名"), (device_id, local_id, "设备码账号已改名")):
            open_entry(browser, settings(origin), SETTINGS)
            account_action(browser, both[account_id]["name"], both[other_id]["name"], r"^编辑$")
            type_into(browser, ACCOUNT_NAME, new_name)
            submit(browser)
            assert wait_for(browser, "headings.includes('配置管理')"), "改名应返回配置管理"
            renamed = accounts(origin)
            assert renamed.keys() == both.keys() and renamed[account_id]["name"] == new_name
            assert renamed[other_id] == both[other_id], "改名不得更改另一账号"
            both = renamed
        assert_browser_no_token(browser)

        deleted_name, kept_name = both[local_id]["name"], both[device_id]["name"]
        open_entry(browser, settings(origin), SETTINGS)
        account_action(browser, deleted_name, kept_name, r"^删除$")
        assert browser.click_when_ready(r"^确认删除$"), "应能确认删除所选本机绑定账号"
        assert wait_for(browser, f"!document.querySelector('main')?.innerText.includes({json.dumps(deleted_name)})")
        assert accounts(origin) == {device_id: both[device_id]}, "删除本机账号应保留设备码账号的配置和缓存"
        assert {row["id"] for row in json.loads(state_file.read_text(encoding="utf-8"))["accounts"]} == {device_id}

        open_entry(browser, origin, OVERVIEW)
        usage.used = {LOCAL: (31, 48), DEVICE: (26, 38)}
        refresh_now(browser)
        assert usage.take_requests() == {(DEVICE, True)}, "删除之后只刷新保留下来的设备码账号"
        survivor = accounts(origin)
        assert survivor.keys() == {device_id} and survivor[device_id]["name"] == kept_name
        assert_windows(survivor[device_id], (74, 62))
        assert_overview(browser, survivor[device_id], (74, 62))
        assert not card_text(browser, deleted_name)
        assert_browser_no_token(browser)
