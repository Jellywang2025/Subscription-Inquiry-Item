"""04 票实现侧浏览器测试：在快照接口边界提供可控回执。"""

import http.client
import json
from urllib.parse import urlsplit

import pytest

from test_deepseek_balance import Browser
from test_tray_ui import (CODEX, GEMINI_APPS, GOOGLE_ONE, STALE_MIMO, TrayDashboard, chrome,
                          click, expect, open_details, open_tray, theme, tray_dashboard, tray_js)


def test_tray_head_reports_the_html_representation(tray_dashboard: TrayDashboard) -> None:
    status, _, content_type, body = tray_dashboard.get('/tray')
    assert status == 200
    connection = http.client.HTTPConnection(urlsplit(tray_dashboard.origin).netloc, timeout=5)
    try:
        connection.request('HEAD', '/tray')
        with connection.getresponse() as response:
            assert response.status == status
            assert response.getheader('Content-Type') == content_type
            assert response.getheader('Content-Length') == str(len(body))
    finally:
        connection.close()


@pytest.mark.parametrize(("scheme", "danger", "warning"), [
    ("dark", "rgb(242, 139, 130)", "rgb(240, 194, 123)"),
    ("light", "rgb(182, 59, 54)", "rgb(201, 122, 22)"),
], ids=["dark", "light"])
def test_tray_distinguishes_failure_colors_from_low_quota(
    tray_dashboard: TrayDashboard, chrome: Browser, scheme: str, danger: str, warning: str,
) -> None:
    chrome.call("Page.enable")
    chrome.call("Page.addScriptToEvaluateOnNewDocument", source="""
        const trayFetch = window.fetch.bind(window);
        window.fetch = (path, options) => path === '/api/refresh'
            ? Promise.resolve(new Response(null, {status: 503})) : trayFetch(path, options);
    """)
    theme(chrome, scheme)
    open_tray(chrome, tray_dashboard)
    codex, stale = json.dumps(CODEX), json.dumps(STALE_MIMO)
    expect(chrome, f"shown(card({stale})?.querySelector('.card-notice')) && shown(card({codex})?.querySelector('.low'))",
           "应同时展示失败提示和低额预警")
    colors = chrome.evaluate(tray_js(f"""(() => {{
        const failed = card({stale});
        const low = card({codex}).querySelector('.low');
        return {{
            failureText: getComputedStyle(failed.querySelector('.card-notice')).color,
            failureDot: getComputedStyle(failed.querySelector('.dot')).backgroundColor,
            warningText: getComputedStyle(low.querySelector('.metric-value')).color,
            warningFill: getComputedStyle(low.querySelector('.fill')).backgroundColor,
        }};
    }})()"""))
    assert colors["failureText"] == colors["failureDot"] == danger
    assert colors["warningText"] == colors["warningFill"] == warning
    assert colors["failureText"] != colors["warningText"]

    click(chrome, "control(/^立即刷新$/)")
    expect(chrome, f"[...document.querySelectorAll('[role=status]')].some(element => shown(element) && "
           f"element.textContent.includes('刷新失败') && getComputedStyle(element).color === {json.dumps(danger)})",
           "刷新失败的全局提示应和卡内失败提示使用相同颜色")


def test_tray_renders_all_snapshot_buckets_and_only_official_links(
    tray_dashboard: TrayDashboard, chrome: Browser,
) -> None:
    snapshot = {
        "state": "ready",
        "observed_at": "2035-12-04T13:21:00+00:00",
        "buckets": [
            {"id": "gemini-weekly", "remaining_fraction": 0, "reset_in_seconds": 3600},
            {"id": "dynamic-model", "remaining_fraction": 0.625},
            {"id": "paused-model", "disabled": True, "remaining_fraction": 0.8},
            {"id": "count-model", "remaining_amount": 0},
        ],
        "official_links": [
            {"url": GEMINI_APPS}, "https://example.test/", {"href": GOOGLE_ONE},
        ],
    }
    chrome.call("Page.enable")
    chrome.call("Page.addScriptToEvaluateOnNewDocument", source=f"""
        window.traySnapshot = {json.dumps(snapshot)};
        const trayFetch = window.fetch.bind(window);
        window.fetch = (path, options) => {{
            if (path === '/api/google/snapshot') return Promise.resolve(Response.json(window.traySnapshot));
            if (path === '/api/refresh') return Promise.resolve(Response.json({{status: 'ok'}}));
            return trayFetch(path, options);
        }};
        window.trayOpened = [];
        window.open = (...args) => window.trayOpened.push(args);
    """)
    theme(chrome, "dark")
    open_tray(chrome, tray_dashboard)
    expect(chrome, "visibleText(toggle('Google AI')).includes('62.5%')", "应展示动态桶余量")
    assert chrome.evaluate("""[...document.querySelectorAll('.google-metric')].map(meter => meter.innerText.split(/\\s+/))""") == [
        ["gemini-weekly", "0%"], ["dynamic-model", "62.5%"], ["paused-model", "已停用"], ["count-model", "0"],
    ]
    chrome.evaluate("document.documentElement.dataset.theme = 'light'")
    expect(chrome, "getComputedStyle(heading()).color === 'rgb(21, 27, 35)'", "宿主覆盖应优先于系统主题")
    open_details(chrome, "Google AI")
    expect(chrome, "/gemini-weekly 重置.*22:21/.test(card('Google AI').innerText.replace(/\\s+/g, ' '))",
           "只有相对重置秒数时，应按快照接收时间计算重置时间")
    assert chrome.evaluate("document.querySelectorAll('.external-link').length") == 2
    for label in ("Gemini Apps", "Google One"):
        click(chrome, f"control(/{label}/, card('Google AI'))")
    assert chrome.evaluate("window.trayOpened") == [[GEMINI_APPS, "_blank", "noopener"], [GOOGLE_ONE, "_blank", "noopener"]]
    chrome.evaluate("window.traySnapshot = {state: 'invalid'}")
    click(chrome, "control(/^立即刷新$/)")
    expect(chrome, "detailsOpen('Google AI') && /上次接收的数据/.test(visibleText(card('Google AI'))) && "
           "/快照接收时间.*21:21/.test(visibleText(card('Google AI'))) && visibleText(toggle('Google AI')).includes('62.5%')",
           "读取到无效快照后应保留上一次的桶余量、接收时间和展开状态")


def test_tray_handles_missing_snapshot_and_deduplicates_host_refresh(
    tray_dashboard: TrayDashboard, chrome: Browser,
) -> None:
    chrome.call("Page.enable")
    chrome.call("Page.addScriptToEvaluateOnNewDocument", source="""
        window.chrome.webview = {
            postMessage() {},
            addEventListener(type, callback) { window.trayHostMessage = callback; },
        };
        window.trayRequests = [];
        window.fetch = (path, {method = 'GET'} = {}) => {
            window.trayRequests.push([method, path]);
            if (path === '/api/accounts') return Promise.resolve(Response.json({accounts: []}));
            if (path === '/api/google/snapshot') return Promise.resolve(new Response(null, {status: 404}));
            return new Promise(resolve => { window.trayRelease = () => resolve(Response.json({status: 'ok'})); });
        };
    """)
    open_tray(chrome, tray_dashboard)
    expect(chrome, "visibleText(toggle('Google AI')).includes('暂无快照') && !!control(/前往配置管理/)",
           "接口返回 404 时应保留 Google 网页入口及空账号引导")
    open_details(chrome, "Google AI")
    expect(chrome, "!!control(/Google One/, card('Google AI')) && !!control(/Gemini Apps/, card('Google AI'))",
           "两项官方入口应始终可用")
    initial = [["GET", "/api/accounts"], ["GET", "/api/google/snapshot"]]
    assert chrome.evaluate("window.trayRequests") == initial
    chrome.evaluate("window.trayHostMessage({data: {type: 'refresh'}}); window.refreshTray();")
    expect(chrome, "window.trayRequests.length === 3 && !!control(/刷新中/)", "宿主的并发触发应共用一次刷新")
    chrome.evaluate("window.trayRelease()")
    expect(chrome, "window.trayRequests.length === 5 && !!control(/立即刷新/)", "刷新后应重读两项缓存")
    assert chrome.evaluate("window.trayRequests") == [*initial, ["POST", "/api/refresh"], *initial]


def test_tray_signals_ready_and_can_retry_after_cache_render_error(
    tray_dashboard: TrayDashboard, chrome: Browser,
) -> None:
    chrome.call("Page.enable")
    chrome.call("Page.addScriptToEvaluateOnNewDocument", source="""
        window.trayMessages = [];
        window.chrome.webview = {postMessage(message) { window.trayMessages.push(message); }};
        window.trayAccounts = [{id: 'codex', provider: 'codex', name: '本机号', windows: [null]}];
        window.trayRefreshes = 0;
        window.fetch = (path) => {
            if (path === '/api/accounts') return Promise.resolve(Response.json({accounts: window.trayAccounts}));
            if (path === '/api/google/snapshot') return Promise.resolve(new Response(null, {status: 404}));
            ++window.trayRefreshes;
            return Promise.resolve(Response.json({status: 'ok'}));
        };
    """)
    open_tray(chrome, tray_dashboard)
    expect(chrome, "window.trayMessages.some(message => message.type === 'ready') && "
           "document.body.innerText.includes('读取缓存失败') && !control(/^立即刷新$/)?.disabled",
           "异常缓存也应显示浮窗、提示失败并允许运行刷新")
    assert chrome.evaluate("window.trayRefreshes") == 0
    chrome.evaluate("window.trayAccounts = [{id: 'codex', provider: 'codex', name: '本机号', windows: []}]")
    click(chrome, "control(/^立即刷新$/)")
    expect(chrome, "detailsOpen('本机号') && !document.body.innerText.includes('读取缓存失败')",
           "手动刷新应清除读取提示并显示恢复后的账号")
    assert chrome.evaluate("window.trayRefreshes") == 1
    chrome.evaluate("window.trayAccounts = [{id: 'replacement', provider: 'codex', name: '新账号', windows: []}]")
    click(chrome, "control(/^立即刷新$/)")
    expect(chrome, "detailsOpen('新账号')", "已展开账号被移除后应展开当前首张 Codex 卡片")
    click(chrome, "toggle('新账号')")
    click(chrome, "control(/^立即刷新$/)")
    expect(chrome, "window.trayRefreshes === 3 && !!control(/^立即刷新$/) && !detailsOpen('新账号')",
           "刷新后应保留用户主动收起的状态")
