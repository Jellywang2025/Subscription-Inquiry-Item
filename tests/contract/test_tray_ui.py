"""AC-13：经本机 HTTP 与 356 px Chrome 浮窗验收缓存、主题、交互和宿主桥接。"""

import http.client
import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import urljoin, urlsplit

import pytest

from deepseek_source import BALANCE_PATH, DeepSeekSource
from test_deepseek_balance import Browser, balance, open_chrome, run_dashboard
from test_mimo_balance import MIMO_PATH, official_balance
from test_subscription_admin_entry import open_entry, wait_for


CODEX = "额度主账号"
DEEPSEEK = "文字调用账号"
MIMO = "语音调用账号"
STALE_MIMO = "保留上次数据的账号"
GOOGLE = "Google AI"
EXTRA_ACCOUNTS = tuple(f"备用订阅 {index:02d} · 长名称用于窄窗布局" for index in range(1, 13))
CARDS = {
    CODEX: ("72%", "34%"),
    DEEPSEEK: ("28.64",),
    MIMO: ("16.80",),
    STALE_MIMO: ("32.47",),
    GOOGLE: ("68%",),
    **{name: ("11.39",) for name in EXTRA_ACCOUNTS},
}
NAMES = json.dumps(list(CARDS))
LOCAL_ACCOUNT_NAMES = json.dumps([name for name in CARDS if name != GOOGLE])
FAILURE = "官方接口返回 HTTP 503"
USAGE_PATH = "/backend-api/wham/usage"
GOOGLE_ONE = "https://one.google.com/ai/activity"
GEMINI_APPS = "https://gemini.google.com/"
VIEWPORT = {"width": 356, "height": 384, "deviceScaleFactor": 1, "mobile": False}
SHANGHAI = timezone(timedelta(hours=8))
CLOCK = re.compile(r"(?<!\d)\d{1,2}[:：]\d{2}(?!\d)")
RefreshRequest = tuple[str, str, str]


def account(provider: str, name: str, **cache: object) -> dict[str, object]:
    return {"provider": provider, "name": name, "connection": "connected", "failed": False, "error": "", **cache}


def cached_balance(amount: str, description: str) -> list[dict[str, str]]:
    return [{"currency": "CNY", "value": amount, "description": description}]


@dataclass
class TrayDashboard:
    origin: str
    cached_at: datetime
    failed_account_updated_at: datetime
    snapshot_observed_at: datetime
    requests: list[RefreshRequest]
    lock: Lock
    refresh_arrived: Event
    release_refresh: Event

    def upstream_requests(self) -> list[RefreshRequest]:
        with self.lock:
            return list(self.requests)

    def get(self, path: str) -> tuple[int, str, str, bytes]:
        connection = http.client.HTTPConnection(urlsplit(self.origin).netloc, timeout=5)
        try:
            connection.request("GET", path)
            with connection.getresponse() as response:
                return (response.status, response.getheader("Location", ""),
                        response.getheader("Content-Type", ""), response.read())
        finally:
            connection.close()


@pytest.fixture
def tray_dashboard(tmp_path: Path) -> Iterator[TrayDashboard]:
    cached_at = datetime.now(SHANGHAI).replace(second=0, microsecond=0) - timedelta(hours=9)
    failed_at = cached_at - timedelta(minutes=19)
    accounts = [
        account("codex", CODEX, id="codex-main", token="fixture-codex", plan="Plus", amount="20", currency="USD",
                cycle="月付", renewal="2035-12-18", updated=cached_at.isoformat(), windows=[
                    {"label": "5 小时窗口", "remaining": 72, "reset": "2035-12-04T19:43:00+08:00"},
                    {"label": "每周窗口", "remaining": 34, "reset": "2035-12-05T08:17:00+08:00"},
                ]),
        account("deepseek", DEEPSEEK, id="deepseek-main", key="fixture-deepseek", updated=cached_at.isoformat(),
                balances=cached_balance("28.64", "充值 ¥24.14 · 赠金 ¥4.50")),
        account("mimo", MIMO, id="mimo-main", key="fixture-mimo", updated=cached_at.isoformat(),
                balances=cached_balance("16.80", "现金 ¥12.40 · 赠金 ¥4.00 · 可用授信 ¥2.46 · 冻结 ¥2.06")),
        account("mimo", STALE_MIMO, id="mimo-stale", key="fixture-mimo-stale", updated=failed_at.isoformat(),
                balances=cached_balance("32.47", "现金 ¥30.00 · 赠金 ¥3.00 · 可用授信 ¥0.00 · 冻结 ¥0.53"),
                failed=True, error=FAILURE),
    ]
    accounts.extend(
        account("deepseek", name, id=f"deepseek-extra-{index}", key=f"fixture-extra-{index}",
                updated=cached_at.isoformat(), balances=cached_balance("11.39", "充值 ¥10.00 · 赠金 ¥1.39"))
        for index, name in enumerate(EXTRA_ACCOUNTS)
    )
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"accounts": accounts, "settings": {"refresh_interval_minutes": 60}}), "utf-8")
    snapshot_file = tmp_path / "google-snapshot.json"
    observed_at = datetime.now(UTC).replace(microsecond=0)
    snapshot_file.write_text(json.dumps({
        "schema_version": 1,
        "source": "antigravity_cli_statusline",
        "observed_at": observed_at.isoformat(),
        "quota": {"gemini-weekly": {"remaining_fraction": 0.68, "reset_time": "2035-12-04T13:21:00+00:00"}},
    }), "utf-8")

    lock = Lock()
    requests: list[RefreshRequest] = []
    refresh_arrived = Event()
    release_refresh = Event()

    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            authorization = self.headers.get("Authorization", "")
            with lock:
                requests.append((self.command, self.path, authorization))
            if self.path == BALANCE_PATH:
                if authorization == "Bearer fixture-deepseek":
                    refresh_arrived.set()
                    if not release_refresh.wait(8):
                        self.send_error(504)
                        return
                payload = {"is_available": True, "balance_infos": [balance("CNY", "73.19", "68.69", "4.50")]}
            elif self.path == MIMO_PATH:
                if authorization == "Bearer fixture-mimo-stale":
                    self.send_error(503)
                    return
                payload = official_balance()
            elif self.path == USAGE_PATH:
                payload = {"rate_limit": {"primary_window": {"used_percent": 22, "limit_window_seconds": 18000},
                                          "secondary_window": {"used_percent": 11, "limit_window_seconds": 604800}}}
            else:
                self.send_error(404)
                return
            response = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        do_POST = do_GET

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Upstream) as upstream:
        thread = Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        source = f"http://127.0.0.1:{upstream.server_port}"
        try:
            with run_dashboard(
                DeepSeekSource(source), tmp_path,
                QUOTA_STATE_FILE=str(state_file), QUOTA_GOOGLE_SNAPSHOT_FILE=str(snapshot_file),
                QUOTA_CODEX_BASE_URL=f"{source}/backend-api", QUOTA_CODEX_AUTH_BASE_URL=source,
                QUOTA_MIMO_BASE_URL=source, QUOTA_REFRESH_TEST_SECONDS_PER_MINUTE="60",
                QUOTA_CODEX_ACCESS_TOKEN="", DEEPSEEK_API_KEY="", MIMO_API_KEY="",
                CODEX_HOME=str(tmp_path / "codex-home"), LOCALAPPDATA=str(tmp_path / "app-data"),
            ) as url:
                yield TrayDashboard(
                    url.rstrip("/"), cached_at, failed_at, observed_at, requests, lock, refresh_arrived, release_refresh,
                )
        finally:
            release_refresh.set()
            upstream.shutdown()
            thread.join(timeout=5)


class TrayAssets(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.assets: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        source = attributes.get("src") if tag == "script" else attributes.get("href")
        if source and (tag == "script" or (tag == "link" and attributes.get("rel") == "stylesheet")):
            self.assets[Path(urlsplit(source).path).name] = source


def test_ac13_get_tray_serves_distinct_resources_without_login(tray_dashboard: TrayDashboard) -> None:
    status, location, content_type, html = tray_dashboard.get("/tray")
    assert status == 200 and not location, f"GET /tray 应免登录直达，实际 HTTP {status}，Location={location!r}"
    assert "text/html" in content_type
    assets = TrayAssets()
    assets.feed(html.decode("utf-8"))
    for name, mime in (("tray.css", "text/css"), ("tray.js", "javascript")):
        assert name in assets.assets, f"/tray 缺少 {name} 引用"
        url = urlsplit(urljoin(f"{tray_dashboard.origin}/tray", assets.assets[name]))
        assert url.netloc == urlsplit(tray_dashboard.origin).netloc, f"资源应由同一服务提供：{url.geturl()}"
        target = url.path + (f"?{url.query}" if url.query else "")
        status, _, content_type, body = tray_dashboard.get(target)
        assert status == 200 and mime in content_type and body.strip(), (name, status, content_type)


# 沿用核准稿的可访问摘要与卡片语义。按实际布局过滤折叠区中裁切的文字。
TRAY_DOM = """
    const shown = element => element?.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
        && element.getBoundingClientRect().height > 0;
    const visibleText = root => {
        if (!shown(root)) return '';
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const result = [];
        const range = document.createRange();
        for (let node; (node = walker.nextNode());) {
            if (!node.textContent.trim() || !shown(node.parentElement)) continue;
            range.selectNodeContents(node);
            const rect = range.getBoundingClientRect();
            if (!rect.height) continue;
            let clipped = false;
            for (let element = node.parentElement; element !== root; element = element.parentElement) {
                const box = element.getBoundingClientRect();
                if (/hidden|clip/.test(getComputedStyle(element).overflowY)
                    && (rect.top >= box.bottom || rect.bottom <= box.top)) {
                    clipped = true;
                    break;
                }
            }
            if (!clipped) result.push(node.textContent.trim());
        }
        return result.join(' ');
    };
    const nameOf = element => element.getAttribute('aria-label') || element.title || element.innerText?.trim() || '';
    const control = (label, root = document) => [...root.querySelectorAll('button, [role=button], summary, a[href]')]
        .find(element => shown(element) && label.test(nameOf(element)));
    const toggles = name => [...document.querySelectorAll('button[aria-expanded], [role=button][aria-expanded], summary')]
        .filter(element => shown(element) && visibleText(element).includes(name));
    const toggle = name => toggles(name)[0];
    const card = name => toggle(name)?.closest('article, [role=article], details, li') || toggle(name)?.parentElement;
    const detailsOpen = name => toggle(name)?.matches('summary')
        ? toggle(name).parentElement.open : toggle(name)?.getAttribute('aria-expanded') === 'true';
    const heading = () => [...document.querySelectorAll('body *')].find(element =>
        shown(element) && element.innerText?.trim() === '订阅用量'
        && ![...element.children].some(child => child.innerText?.trim() === '订阅用量'));
    const topbar = () => {
        const refresh = control(/^(?:立即刷新|刷新中|正在刷新)[….]*$/);
        for (let parent = heading(); parent; parent = parent.parentElement) {
            if (refresh && parent.contains(refresh)) return parent;
        }
    };
    const size = () => [innerWidth, document.documentElement.scrollWidth, document.documentElement.clientWidth];
"""


def tray_js(expression: str) -> str:
    return f"(() => {{ {TRAY_DOM} return ({expression}); }})()"


def expect(browser: Browser, condition: str, message: str) -> None:
    assert wait_for(browser, tray_js(condition)), message


@pytest.fixture
def chrome(tmp_path: Path) -> Iterator[Browser]:
    with open_chrome(tmp_path) as browser:
        browser.call("Emulation.setDeviceMetricsOverride", **VIEWPORT)
        browser.call("Emulation.setTimezoneOverride", timezoneId="Asia/Shanghai")
        browser.call("Page.addScriptToEvaluateOnNewDocument", source="""
            (() => {
                window.trayContractDialogs = [];
                for (const kind of ['alert', 'confirm', 'prompt']) {
                    window[kind] = (...args) => { window.trayContractDialogs.push([kind, ...args]); return false; };
                }
            })();
        """)
        yield browser


def theme(browser: Browser, scheme: str) -> None:
    browser.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])


def open_tray(browser: Browser, dashboard: TrayDashboard) -> None:
    open_entry(browser, f"{dashboard.origin}/tray")
    status = browser.evaluate("performance.getEntriesByType('navigation')[0]?.responseStatus")
    assert status == 200, f"Chrome 导航 /tray 应直接返回 HTTP 200，实际 {status!r}"
    expect(browser, "!!heading()", "/tray 应显示「订阅用量」顶栏")


def wait_for_cards(browser: Browser, names: str = LOCAL_ACCOUNT_NAMES) -> None:
    expect(browser, f"{names}.every(name => toggles(name).length === 1)", "应各自渲染预置的订阅卡片")


def click(browser: Browser, expression: str) -> None:
    point = browser.evaluate(tray_js(f"""(() => {{
        const element = {expression};
        if (!shown(element) || element.matches(':disabled, [aria-disabled=true]')) return null;
        element.scrollIntoView({{block: 'nearest', behavior: 'instant'}});
        const rect = element.getBoundingClientRect();
        return {{x: rect.left + rect.width / 2, y: rect.top + rect.height / 2}};
    }})()"""))
    assert point is not None, f"未找到可点击控件 {expression}"
    browser.call("Input.dispatchMouseEvent", type="mousePressed", button="left", clickCount=1, **point)
    browser.call("Input.dispatchMouseEvent", type="mouseReleased", button="left", clickCount=1, **point)


def assert_no_dialogs(browser: Browser) -> None:
    expect(browser, "!window.trayContractDialogs.length && ![...document.querySelectorAll("
           "'dialog[open], [role=alertdialog], [role=dialog][aria-modal=true]')].some(shown)",
           f"浮窗不应打断用户，浏览器弹窗调用 {browser.evaluate('window.trayContractDialogs')!r}")


def test_ac13_initial_tray_reads_all_cached_cards_without_refresh(tray_dashboard: TrayDashboard, chrome: Browser) -> None:
    started = time.monotonic()
    open_tray(chrome, tray_dashboard)
    wait_for_cards(chrome, NAMES)
    assert time.monotonic() - started < 2, "本机浮窗应在 2 秒内完成缓存渲染"
    summaries = chrome.evaluate(tray_js(f"Object.fromEntries({NAMES}.map(name => [name, visibleText(toggle(name))]))"))
    for name, values in CARDS.items():
        assert all(value in summaries[name] for value in values), (name, summaries[name], values)
    for name, provider in ((CODEX, "Codex"), (DEEPSEEK, "DeepSeek"), (MIMO, "MiMo")):
        assert provider in summaries[name], (name, summaries[name])
    # 给首帧后的延迟任务一次执行机会，计数以实际到达的回环数据源为准。
    assert not tray_dashboard.refresh_arrived.wait(0.5)
    assert tray_dashboard.upstream_requests() == [], "首次打开浮窗时不应请求任何上游数据源"
    assert_no_dialogs(chrome)


def open_details(browser: Browser, name: str) -> None:
    quoted = json.dumps(name)
    if browser.evaluate(tray_js(f"detailsOpen({quoted})")):
        click(browser, f"toggle({quoted})")
        expect(browser, f"!detailsOpen({quoted})", f"{name} 无法收起")
    click(browser, f"toggle({quoted})")
    expect(browser, f"detailsOpen({quoted})", f"{name} 无法就地展开")


def assert_details(browser: Browser, name: str, patterns: tuple[str, ...]) -> str:
    card_text = f"visibleText(card({json.dumps(name)}))"
    expect(browser, f"{json.dumps(patterns)}.every(pattern => new RegExp(pattern).test({card_text}))",
           f"{name} 明细应包含 {patterns!r}，卡片 {browser.evaluate(tray_js(card_text))!r}")
    return card_text


@pytest.mark.parametrize(("name", "details"), [
    (CODEX, (r"5\s*小时.*重置.*19[:：]43", r"(?:本周|每周).*重置.*0?8[:：]17", r"套餐\s*[:：]?\s*Plus",
             r"续费(?:日|时间)?\s*[:：]?\s*2035[-/年]12[-/月]18")),
    (DEEPSEEK, (r"充值(?:余额)?\s*[:：]?\s*[¥￥]?\s*24\.14", r"赠金(?:余额)?\s*[:：]?\s*[¥￥]?\s*4\.50")),
    (MIMO, (r"现金(?:余额)?\s*[:：]?\s*[¥￥]?\s*12\.40", r"赠金(?:余额)?\s*[:：]?\s*[¥￥]?\s*4\.00",
            r"授信\s*[:：]?\s*[¥￥]?\s*2\.46", r"冻结(?:金额)?\s*[:：]?\s*[¥￥]?\s*2\.06")),
    (GOOGLE, (r"重置.*21[:：]21", r"来源.*(?:状态栏|CLI|Antigravity)", r"Google One", r"Gemini Apps")),
], ids=["codex", "deepseek", "mimo", "google"])
def test_ac13_each_card_expands_and_collapses_in_place(
    tray_dashboard: TrayDashboard, chrome: Browser, name: str, details: tuple[str, ...],
) -> None:
    open_tray(chrome, tray_dashboard)
    wait_for_cards(chrome, json.dumps([name]))
    open_details(chrome, name)
    if name == GOOGLE:
        observed = success_clock(tray_dashboard.snapshot_observed_at.astimezone(SHANGHAI))
        details += (rf"快照接收时间.*{observed}",)
    card_text = assert_details(chrome, name, details)
    quoted = json.dumps(name)
    assert chrome.evaluate(tray_js(f"{NAMES}.filter(detailsOpen)")) == [name], "手风琴只应展开当前卡片"
    click(chrome, f"toggle({quoted})")
    expect(chrome, f"!detailsOpen({quoted}) && {json.dumps(details)}.every(pattern => !new RegExp(pattern).test({card_text}))",
           f"{name} 再次点击后应隐藏明细并保留摘要")
    assert chrome.evaluate("location.pathname") == "/tray"


@pytest.mark.parametrize(("scheme", "text", "surface", "warning"), [
    ("dark", "rgb(245, 247, 249)", "rgb(30, 35, 41)", "rgb(240, 194, 123)"),
    ("light", "rgb(21, 27, 35)", "rgb(243, 246, 250)", "rgb(201, 122, 22)"),
], ids=["dark", "light"])
def test_ac13_auto_theme_and_solid_backdrop(
    tray_dashboard: TrayDashboard, chrome: Browser, scheme: str, text: str, surface: str, warning: str,
) -> None:
    theme(chrome, "light" if scheme == "dark" else "dark")
    open_tray(chrome, tray_dashboard)
    wait_for_cards(chrome)
    previous_text = chrome.evaluate(tray_js("getComputedStyle(heading()).color"))
    theme(chrome, scheme)
    expect(chrome, f"matchMedia('(prefers-color-scheme: {scheme})').matches && "
           f"getComputedStyle(heading()).color === {json.dumps(text)}", f"{scheme} 顶栏文字应自动切换为 {text}")
    assert previous_text != text, "切换系统主题前后应为两套浮窗外观"
    assert chrome.evaluate("[document.documentElement, document.body].every(element => {"
                           " const style = getComputedStyle(element);"
                           " return style.backgroundColor === 'rgba(0, 0, 0, 0)' && style.backgroundImage === 'none'; })"), (
        "默认 DOM 根背景应保持透明"
    )
    panel_styles = """(() => {
        const result = [];
        for (let element = topbar(); element; element = element.parentElement) {
            if (!element.contains(card(%s))) continue;
            for (const pseudo of [null, '::before', '::after']) {
                const style = getComputedStyle(element, pseudo);
                if (pseudo && /^(none|normal)$/.test(style.content)) continue;
                result.push([style.backgroundColor, style.backgroundImage]);
            }
        }
        return result;
    })()""" % json.dumps(CODEX)
    panel = chrome.evaluate(tray_js(panel_styles))
    rgba = [tuple(map(float, match)) for background in panel for value in background for match in re.findall(
        r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", value,
    ) if 0 < float(match[3]) < 1]
    assert rgba and all((sum(color[:3]) / 3 < 128) == (scheme == "dark") for color in rgba), (
        f"{scheme} 应显示同主题半透明浮窗表面，实际 {panel!r}"
    )
    quoted = json.dumps(CODEX)
    assert chrome.evaluate(tray_js(f"""(() => {{
        const summary = toggle({quoted});
        const low = [...summary.querySelectorAll('*')].find(element => visibleText(element) === '34%');
        for (let meter = low; meter && !visibleText(meter).includes('72%'); meter = meter.parentElement) {{
            if ([meter, ...meter.querySelectorAll('*')].some(element => {{
                if (!shown(element)) return false;
                const style = getComputedStyle(element);
                return [style.color, style.backgroundColor, style.backgroundImage, style.fill, style.stroke]
                    .some(value => value.includes({json.dumps(warning)}));
            }})) return true;
        }}
        return false;
    }})()""")), f"34% 低额窗口应在卡片内使用 {scheme} 暖色 {warning}"
    chrome.evaluate("document.documentElement.setAttribute('data-backdrop', 'solid')")
    expect(chrome, f"({panel_styles}).some(([color]) => color === {json.dumps(surface)})",
           f"{scheme} 实色退让表面应为 {surface}")
    assert chrome.evaluate(tray_js("getComputedStyle(heading()).color")) == text
    assert_no_dialogs(chrome)


def test_ac13_narrow_tray_scrolls_its_list_without_horizontal_overflow(tray_dashboard: TrayDashboard, chrome: Browser) -> None:
    open_tray(chrome, tray_dashboard)
    wait_for_cards(chrome)
    layout = chrome.call("Runtime.evaluate", awaitPromise=True, returnByValue=True, expression=f"""
        (async () => {{
            {TRAY_DOM}
            const first = card({json.dumps(CODEX)});
            const last = card({json.dumps(EXTRA_ACCOUNTS[-1])});
            let list = first?.parentElement;
            while (list && list !== document.body && !(list.contains(last)
                && /auto|scroll/.test(getComputedStyle(list).overflowY)
                && list.scrollHeight > list.clientHeight)) list = list.parentElement;
            if (!list || list === document.body || list.contains(topbar())) return null;
            const maximum = list.scrollHeight - list.clientHeight;
            const before = size();
            const offsets = new Set();
            list.scrollTo({{top: maximum, behavior: 'smooth'}});
            for (let frame = 0; frame < 75; frame++) {{
                await new Promise(resolve => requestAnimationFrame(resolve));
                offsets.add(list.scrollTop);
                if (list.scrollTop >= maximum - 1) break;
            }}
            return {{before, after: size(), y: list.scrollTop, maximum, offsets: [...offsets],
                pageY: window.scrollY, contentWidth: list.scrollWidth, visibleWidth: list.clientWidth}};
        }})()
    """)
    assert "exceptionDetails" not in layout, layout
    metrics = layout["result"].get("value")
    assert metrics, "超屏账号应由独立列表滚动，顶栏应留在列表外"
    for width, scroll_width, client_width in (metrics["before"], metrics["after"]):
        assert width == 356 and scroll_width <= client_width, metrics
    assert metrics["contentWidth"] <= metrics["visibleWidth"], metrics
    assert metrics["pageY"] == 0 and metrics["y"] >= metrics["maximum"] - 1, metrics
    assert len({offset for offset in metrics["offsets"] if 0 < offset < metrics["maximum"]}) >= 2, metrics


def success_clock(stamp: datetime) -> str:
    return rf"(?<!\d)0?{stamp.hour}[:：]{stamp.minute:02d}(?!\d)"


def assert_stale_card(browser: Browser, dashboard: TrayDashboard) -> None:
    open_details(browser, STALE_MIMO)
    assert_details(browser, STALE_MIMO, (r"32\.47", re.escape(FAILURE), success_clock(dashboard.failed_account_updated_at)))
    assert FAILURE not in browser.evaluate(tray_js(f"visibleText(card({json.dumps(MIMO)}))")), "失败提示不得扩散到正常卡片"
    assert_no_dialogs(browser)


def test_ac13_refresh_updates_sync_and_balance_and_retains_failed_card(tray_dashboard: TrayDashboard, chrome: Browser) -> None:
    open_tray(chrome, tray_dashboard)
    wait_for_cards(chrome)
    assert_stale_card(chrome, tray_dashboard)
    before = CLOCK.search(chrome.evaluate(tray_js("visibleText(topbar())")))
    assert before and re.search(success_clock(tray_dashboard.cached_at), before[0]), "顶栏应显示缓存的成功同步时间"
    assert tray_dashboard.upstream_requests() == []
    click(chrome, "control(/^立即刷新$/)")
    try:
        assert tray_dashboard.refresh_arrived.wait(4), "点击「立即刷新」后，上游未收到实际查询"
        expect(chrome, """[...topbar().querySelectorAll('button, [role=button]')].some(button => shown(button) && (
            /刷新中|正在刷新/.test(nameOf(button)) ||
            (nameOf(button) === '立即刷新' && (button.matches(':disabled, [aria-busy=true], [aria-disabled=true]')
              || button.getAnimations({subtree: true}).some(animation => animation.playState === 'running')))))""",
               "上游响应挂起时，立即刷新按钮应显示加载态")
    finally:
        tray_dashboard.release_refresh.set()
    quoted = json.dumps(DEEPSEEK)
    expect(chrome, f"visibleText(toggle({quoted})).includes('73.19') && !visibleText(toggle({quoted})).includes('28.64')",
           "刷新后 DeepSeek 卡片应更新为受控上游新余额 ¥73.19")
    status, _, _, body = tray_dashboard.get("/api/accounts")
    assert status == 200
    refreshed = next(row for row in json.loads(body)["accounts"] if row["name"] == DEEPSEEK)
    refreshed_at = datetime.fromisoformat(refreshed["updated"]).astimezone(SHANGHAI)
    assert refreshed_at > tray_dashboard.cached_at
    clock = json.dumps(success_clock(refreshed_at))
    expect(chrome, f"new RegExp({clock}).test(visibleText(topbar())) && !visibleText(topbar()).includes({json.dumps(before[0])})",
           "刷新成功后顶栏同步时间应与本次成功缓存对应")
    requests = tray_dashboard.upstream_requests()
    assert requests.count(("GET", BALANCE_PATH, "Bearer fixture-deepseek")) == 1, requests
    assert ("GET", MIMO_PATH, "Bearer fixture-mimo-stale") in requests, requests
    assert_stale_card(chrome, tray_dashboard)


def test_ac13_host_bridge_reports_ready_and_opens_only_the_requested_target(
    tray_dashboard: TrayDashboard, chrome: Browser,
) -> None:
    hook = chrome.call("Page.addScriptToEvaluateOnNewDocument", source=f"""
        (() => {{
            {TRAY_DOM}
            window.trayContractMessages = [];
            window.trayContractNavigation = [];
            window.chrome = window.chrome || {{}};
            window.chrome.webview = {{postMessage(message) {{
                if (typeof message === 'string') {{
                    try {{ message = JSON.parse(message); }} catch {{ /* 记录原消息供断言。 */ }}
                }}
                const rendered = !!heading() && Object.entries({json.dumps(CARDS)}).every(([name, values]) =>
                    toggles(name).length === 1 && values.every(value => visibleText(toggle(name)).includes(value)));
                window.trayContractMessages.push({{message, rendered}});
            }}}};
            window.open = url => {{ window.trayContractNavigation.push(String(url)); return null; }};
            window.addEventListener('click', event => {{
                const link = event.target.closest?.('a[href]');
                if (link && !event.defaultPrevented) {{
                    window.trayContractNavigation.push(link.href);
                    event.preventDefault();
                }}
            }});
        }})();
    """)
    assert hook.get("identifier"), hook
    chrome.call("Network.enable")
    chrome.call("Network.setBlockedURLs", urls=["https://one.google.com/*", "https://gemini.google.com/*"])
    open_tray(chrome, tray_dashboard)
    ready = "window.trayContractMessages.filter(record => (record.message?.type || record.message) === 'ready')"
    expect(chrome, f"({ready}).length > 0", "首帧渲染后应通知 WebView2 ready")
    assert chrome.evaluate(f"({ready}).map(record => record.rendered)") == [True], "ready 应只发送一次且早于它卡片须已完成布局"
    external = "window.trayContractMessages.filter(record => record.message?.type === 'openExternal').map(record => record.message.url)"
    click(chrome, "control(/^配置管理$/)")
    expect(chrome, f"({external}).length === 1", "配置管理应通过宿主发送 openExternal")
    config = chrome.evaluate(f"({external})[0]")
    assert config in {f"{tray_dashboard.origin}/", f"{tray_dashboard.origin}/?view=settings"}, config
    open_details(chrome, GOOGLE)
    for count, (label, url) in enumerate((("Google One", GOOGLE_ONE), ("Gemini Apps", GEMINI_APPS)), start=2):
        click(chrome, f"control(/{label}/, card({json.dumps(GOOGLE)}))")
        expect(chrome, f"({external}).length === {count} && ({external})[{count - 1}] === {json.dumps(url)}",
               f"{label} 应通过宿主发送 openExternal 和对应官方 URL {url}")
    assert chrome.evaluate("window.trayContractNavigation") == [], "存在 WebView2 宿主时应通过桥接打开外链"
    assert chrome.evaluate("location.pathname") == "/tray"
    assert_no_dialogs(chrome)
