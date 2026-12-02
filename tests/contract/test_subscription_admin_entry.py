"""订阅管理 AC-04 的首次使用空态及共用浏览器导航辅助。"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from deepseek_source import DeepSeekSource
from test_deepseek_balance import Browser, open_chrome, poll, run_dashboard


FIRST_SUBSCRIPTION = "添加第一条订阅"
OVERVIEW = "订阅总览"
SETTINGS = "配置管理"

VISIBLE_UI = """
    const shown = (selector, root = document) => [...root.querySelectorAll(selector)].filter(
        element => element.getClientRects().length && getComputedStyle(element).visibility === 'visible'
    );
    const headings = shown('h1,h2,h3,h4,h5,h6,[role=heading]').map(element => element.innerText.trim());
    const accountCards = shown('main article, main [role=article], main section[data-source]')
        .map(element => element.innerText.trim().split('\\n')[0]);
"""


@pytest.fixture
def empty_dashboard(tmp_path: Path) -> Iterator[tuple[Browser, str]]:
    # The shared runner defaults to a funded-source fixture. Supply no provider credentials here.
    no_provider = "http://127.0.0.1:1"
    with (
        run_dashboard(
            DeepSeekSource(no_provider),
            tmp_path,
            QUOTA_STATE_FILE=str(tmp_path / "new-state.json"),
            DEEPSEEK_API_KEY="",
            MIMO_API_KEY="",
            QUOTA_CODEX_ACCESS_TOKEN="",
            QUOTA_MIMO_BASE_URL=no_provider,
            QUOTA_CODEX_BASE_URL=no_provider,
        ) as origin,
        open_chrome(tmp_path) as browser,
    ):
        yield browser, origin


def observe(browser: Browser, expression: str) -> Any:
    return browser.evaluate(f"(() => {{ {VISIBLE_UI} return ({expression}); }})()")


def wait_for(browser: Browser, condition: str) -> bool:
    def probe() -> str:
        try:
            return "ready" if observe(browser, condition) else ""
        except RuntimeError as error:
            # 页面导航过程中，Chrome 可能在两次 CDP 调用间切换 JavaScript 上下文。
            if "context was destroyed" in str(error) or "Cannot find context" in str(error):
                return ""
            raise

    return bool(poll(probe, bool))


def page_details(browser: Browser) -> str:
    return str(observe(browser, """({url: location.href, title: document.title, headings, accountCards,
        firstSubscriptionAction: shown('button, [role=button], a[href]').some(control =>
            (control.getAttribute('aria-label') || control.innerText.trim()) === '添加第一条订阅')})"""))


def open_entry(browser: Browser, url: str, heading: str | None = None) -> None:
    result = browser.call("Page.navigate", url=url)
    if result.get("errorText"):
        pytest.fail(f"Chrome 无法打开 {url}，导航错误 {result['errorText']}")
    ready = f"location.href === new URL({json.dumps(url)}).href && document.readyState === 'complete'"
    if heading is not None:
        ready += f" && headings.includes({json.dumps(heading)})"
    if not wait_for(browser, ready):
        pytest.fail(f"Chrome 未完成加载 {url}，实际页面 {page_details(browser)}")


def test_ac04_first_use_overview_starts_adding_a_subscription(empty_dashboard: tuple[Browser, str]) -> None:
    browser, origin = empty_dashboard
    open_entry(browser, origin, OVERVIEW)
    assert wait_for(browser, "headings.some(text => /还没有订阅|暂无订阅|尚未配置订阅/.test(text))"), (
        f"空库应显示首次使用空态，实际页面 {page_details(browser)}"
    )
    assert not observe(browser, "accountCards.length"), f"空库出现预置账号卡片 {page_details(browser)}"
    assert not observe(browser, """document.body.innerText.includes('ChatGPT 聊天') ||
        shown('a[href]').some(link => new URL(link.href).hostname === 'chatgpt.com'
            && new URL(link.href).pathname === '/')"""), "空总览出现旧版 ChatGPT 聊天卡片或聊天入口"

    assert browser.click_control(f"^{FIRST_SUBSCRIPTION}$"), f"空态应有可点击的「{FIRST_SUBSCRIPTION}」"
    assert wait_for(browser, """headings.includes('添加订阅') && shown('select:not(:disabled)').some(select =>
        ['Codex', 'DeepSeek', 'MiMo'].every(platform =>
            [...select.options].some(option => option.text.trim() === platform && !option.disabled)))"""), (
        f"点击后应进入可选择平台的添加订阅流程，实际页面 {page_details(browser)}"
    )
