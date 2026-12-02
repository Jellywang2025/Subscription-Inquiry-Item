"""AC-10：从本机 CLI、HTTP 和浏览器验证免登录、安全边界与 0.2.0 状态兼容。"""

import http.client
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import pytest

from deepseek_source import DeepSeekSource
from test_deepseek_balance import Browser, open_chrome, poll, run_dashboard


SEARCH_TERM = "青岚 & A+B"
FILTERED_OVERVIEW = "/?" + urlencode({"platform": "deepseek", "q": SEARCH_TERM})
SETTINGS_PAGE = "/?view=settings"
DEEPSEEK_ID = "legacy-deepseek"
LEGACY_MINUTES = 30
LEGACY_STATE = {
    "accounts": [
        {
            "id": DEEPSEEK_ID,
            "provider": "deepseek",
            "name": SEARCH_TERM,
            "key": "fixture-deepseek-DS17",
            "key_tail": "DS17",
            "connection": "connected",
            "updated": "2026-11-24T09:13:15+08:00",
            "failed": False,
            "error": "",
            "balances": [
                {"currency": "CNY", "value": "21.75", "description": "充值 ¥20.00 · 赠金 ¥1.75"},
                {"currency": "USD", "value": "3.10", "description": "充值 $3.00 · 赠金 $0.10"},
            ],
        },
        {
            "id": "legacy-mimo",
            "provider": "mimo",
            "name": "旧版 MiMo",
            "key": "fixture-mimo-MM28",
            "key_tail": "MM28",
            "connection": "connected",
            "updated": "2026-11-24T09:14:16+08:00",
            "failed": False,
            "error": "",
            "balances": [
                {"currency": "CNY", "value": "8.50", "description": "现金 ¥8.00 · 赠金 ¥1.00 · 可用授信 ¥0.00 · 冻结 ¥0.50"},
            ],
        },
        {
            "id": "legacy-codex",
            "provider": "codex",
            "name": "旧版 Codex",
            "token": "fixture-codex-token",
            "connection": "connected",
            "updated": "2026-11-24T09:15:17+08:00",
            "failed": False,
            "error": "",
            "plan": "Plus",
            "amount": "20",
            "currency": "USD",
            "cycle": "月付",
            "renewal": "2026-12-20",
            "windows": [
                {"label": "5 小时窗口", "remaining": 42, "reset": "2026-11-24T14:00:00+08:00"},
                {"label": "每周窗口", "remaining": 68, "reset": "2026-11-30T08:00:00+08:00"},
            ],
        },
    ],
    "settings": {"refresh_interval_minutes": LEGACY_MINUTES},
}
SECRET_FIELDS = {"key", "token"}
INTERVAL_PATH = "/api/settings/refresh-interval"
WRITE_REQUESTS = [
    pytest.param("POST", "/api/accounts", {"name": "测试订阅", "provider": "codex"}, id="create"),
    pytest.param("POST", "/api/refresh", None, id="refresh"),
    pytest.param("POST", INTERVAL_PATH, {"minutes": 10}, id="interval"),
    pytest.param("DELETE", f"/api/accounts/{DEEPSEEK_ID}", None, id="delete"),
]


@dataclass(frozen=True)
class Response:
    status: int
    location: str
    body: bytes

    def require_status(self, expected: int) -> None:
        assert self.status == expected, f"跳转目标 {self.location!r}"


@dataclass(frozen=True)
class Dashboard:
    origin: str
    port: int
    state_file: Path

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        payload: dict[str, object] | None = None,
    ) -> Response:
        request_headers = dict(headers or {})
        body = None
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        # 目标始终是本次测试服务，且 HTTP 客户端不自动跟随重定向。
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=request_headers)
            response = connection.getresponse()
            return Response(response.status, response.getheader("Location", ""), response.read())
        finally:
            connection.close()


@pytest.fixture
def dashboard(tmp_path: Path) -> Iterator[Dashboard]:
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(LEGACY_STATE, ensure_ascii=False), encoding="utf-8")
    unavailable = "http://127.0.0.1:1"
    with run_dashboard(
        DeepSeekSource(unavailable),
        tmp_path,
        QUOTA_STATE_FILE=str(state_file),
        QUOTA_ADMIN_PASSWORD="",
        DEEPSEEK_API_KEY="",
        MIMO_API_KEY="",
        QUOTA_CODEX_ACCESS_TOKEN="",
        QUOTA_CODEX_BASE_URL=unavailable,
        QUOTA_CODEX_AUTH_BASE_URL=unavailable,
        QUOTA_MIMO_BASE_URL=unavailable,
        CODEX_HOME=str(tmp_path / "codex-home"),
        LOCALAPPDATA=str(tmp_path / "app-data"),
        QUOTA_REFRESH_TEST_SECONDS_PER_MINUTE="60",
    ) as url:
        port = urlsplit(url).port
        assert port is not None, url
        yield Dashboard(url.rstrip("/"), port, state_file)


@pytest.mark.parametrize(
    "path", ["/", "/api/accounts", "/api/settings", SETTINGS_PAGE, FILTERED_OVERVIEW],
)
def test_ac10_direct_get_returns_200(dashboard: Dashboard, path: str) -> None:
    dashboard.request("GET", path).require_status(200)


def test_ac10_localhost_host_is_accepted(dashboard: Dashboard) -> None:
    dashboard.request("GET", "/", headers={"Host": f"localhost:{dashboard.port}"}).require_status(200)


def test_ac10_login_page_is_retired(dashboard: Dashboard) -> None:
    response = dashboard.request("GET", "/login")
    if response.status in (404, 410):
        return
    if response.status in (301, 302, 303, 307, 308):
        target = urlsplit(urljoin(dashboard.origin + "/login", response.location))
        origin = urlsplit(dashboard.origin)
        assert (target.scheme, target.netloc, target.path) == (origin.scheme, origin.netloc, "/")
        return
    response.require_status(200)
    assert not re.search(rb"""type\s*=\s*["']?password\b""", response.body, re.IGNORECASE), (
        "旧 /login 仍提供管理员口令表单"
    )


def _browser_page(browser: Browser, origin: str) -> str:
    try:
        return browser.evaluate(f"""(() => {{
            if (location.origin !== {json.dumps(origin)} || document.readyState !== 'complete') return '';
            const visible = selector => [...document.querySelectorAll(selector)].filter(
                element => element.getClientRects().length && getComputedStyle(element).visibility === 'visible'
            );
            const text = elements => elements.map(element =>
                (element.getAttribute('aria-label') || element.innerText).trim()
            );
            const headings = text(visible('main :is(h1,h2,h3,[role=heading])'));
            const login = visible('form input[type=password], form[action="/login"]').length > 0;
            if (!headings.length && !login) return '';
            return JSON.stringify({{
                url: location.href, headings, login,
                navigation: text(visible('nav a[href], nav button')),
                logout: visible('a[href], button, [role=button], input[type=submit]').some(
                    control => /退出\\s*登录|登出/.test(
                        control.getAttribute('aria-label') || control.innerText || control.value || ''
                    ) || (control.href && new URL(control.href).pathname === '/logout')
                ),
                searches: visible('main input[type=search], main [role=searchbox]').map(input => input.value),
                platforms: visible('main select').map(select => select.value)
            }});
        }})()""")
    except RuntimeError as error:
        if "context was destroyed" in str(error) or "Cannot find context" in str(error):
            return ""
        raise


@pytest.mark.parametrize(
    ("path", "heading"),
    [
        pytest.param("/", "订阅总览", id="overview"),
        pytest.param(SETTINGS_PAGE, "配置管理", id="settings"),
        pytest.param(FILTERED_OVERVIEW, "订阅总览", id="filtered-overview"),
    ],
)
def test_ac10_browser_renders_direct_entry_without_login(
    dashboard: Dashboard, tmp_path: Path, path: str, heading: str,
) -> None:
    url = dashboard.origin + path
    with open_chrome(tmp_path) as browser:
        navigation = browser.call("Page.navigate", url=url)
        assert not navigation.get("errorText"), navigation
        observed = poll(lambda: _browser_page(browser, dashboard.origin), bool)
        assert observed, f"Chrome 未渲染 {url}"
        page = json.loads(observed)

    actual, expected = urlsplit(page["url"]), urlsplit(url)
    assert (actual.path, parse_qs(actual.query)) == (expected.path, parse_qs(expected.query)), page
    assert heading in page["headings"], page
    assert {"订阅总览", "配置管理"}.issubset(page["navigation"]), page
    assert not page["login"] and not page["logout"], page
    if path == FILTERED_OVERVIEW:
        assert SEARCH_TERM in page["searches"] and "deepseek" in page["platforms"], page


def test_ac10_non_loopback_host_is_denied_on_read(dashboard: Dashboard) -> None:
    dashboard.request("GET", "/api/accounts", headers={"Host": "external.example"}).require_status(403)


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Host": "external.example"}, id="non-loopback-host"),
        pytest.param({"Origin": "https://external.example"}, id="cross-site-origin"),
        pytest.param({"Referer": "https://external.example/page"}, id="cross-site-referer"),
    ],
)
@pytest.mark.parametrize(("method", "path", "payload"), WRITE_REQUESTS)
def test_ac10_untrusted_write_is_denied_without_changing_state(
    dashboard: Dashboard, method: str, path: str, payload: dict[str, object] | None, headers: dict[str, str],
) -> None:
    before = dashboard.state_file.read_bytes()
    response = dashboard.request(method, path, headers=headers, payload=payload)
    unchanged = dashboard.state_file.read_bytes() == before
    assert (response.status, unchanged) == (403, True), f"跳转目标 {response.location!r}"


@pytest.mark.parametrize("include_origin", [True, False], ids=["same-origin", "no-origin"])
@pytest.mark.parametrize(("method", "path", "payload"), WRITE_REQUESTS)
def test_ac10_local_write_is_allowed(
    dashboard: Dashboard, method: str, path: str, payload: dict[str, object] | None, include_origin: bool,
) -> None:
    headers = {"Origin": dashboard.origin} if include_origin else {}
    response = dashboard.request(method, path, headers=headers, payload=payload)
    response.require_status(200)
    assert json.loads(response.body)["status"] == "ok"
    if path == INTERVAL_PATH:
        settings = dashboard.request("GET", "/api/settings")
        settings.require_status(200)
        assert json.loads(settings.body)["refresh_interval_minutes"] == 10
        assert json.loads(dashboard.state_file.read_bytes())["settings"]["refresh_interval_minutes"] == 10


def test_ac10_legacy_accounts_and_settings_are_read_without_login(dashboard: Dashboard) -> None:
    accounts = dashboard.request("GET", "/api/accounts")
    settings = dashboard.request("GET", "/api/settings")
    accounts.require_status(200)
    settings.require_status(200)
    public_accounts = json.loads(accounts.body)
    public_settings = json.loads(settings.body)
    assert public_accounts["status"] == public_settings["status"] == "ok"
    assert public_settings["refresh_interval_minutes"] == LEGACY_MINUTES

    expected: list[dict[str, Any]] = LEGACY_STATE["accounts"]
    rows = public_accounts["accounts"]
    assert len(rows) == len(expected)
    visible_by_id = {row["id"]: row for row in rows}
    saved_by_id = {row["id"]: row for row in json.loads(dashboard.state_file.read_bytes())["accounts"]}
    for legacy in expected:
        visible = visible_by_id[legacy["id"]]
        saved = saved_by_id[legacy["id"]]
        for field, value in legacy.items():
            assert saved[field] == value
            if field in SECRET_FIELDS:
                assert field not in visible and value.encode("utf-8") not in accounts.body
            else:
                assert visible[field] == value
