"""等待条件测试（需要浏览器）

验证登录完成判定（LOGIN_COMPLETE_JS）和推荐/搜索数据等待条件
（FEEDS_READY_JS、SEARCH_READY_JS）在各种模拟页面状态下的行为。
测试用本地拦截的模拟页面，不访问真实小红书、不需要登录。

运行：pytest tests/test_wait_conditions.py --with-browser
"""

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from xhs_kit.po.feeds import FEEDS_READY_JS
from xhs_kit.po.login import LOGIN_COMPLETE_JS, LoginAction
from xhs_kit.po.search import SEARCH_READY_JS


MOCK_HTML = "<html><head><title>mock</title></head><body>mock</body></html>"


async def open_mock_page(p, path, state=None):
    """打开一个本地拦截的模拟页面。

    location.pathname 为 path，window.__INITIAL_STATE__ 为 state。
    state 是 Python dict，会被序列化成页面里的同名 JS 对象。
    """
    browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
    page = await browser.new_page()

    async def _fulfill_mock(route):
        await route.fulfill(status=200, content_type="text/html", body=MOCK_HTML)

    # 注意：Playwright glob 里 * 不匹配 /，所以 pattern 末尾必须是确切 URL
    # 或 **（如 **/mock/**），写 **/mock* 匹配不到 /mock/explore。
    await page.route(f"https://www.xiaohongshu.com/mock{path}", _fulfill_mock)
    await page.goto(f"https://www.xiaohongshu.com/mock{path}")
    if state is not None:
        await page.evaluate("(s) => { window.__INITIAL_STATE__ = s; }", state)
    return browser, page


@pytest.mark.browser
@pytest.mark.asyncio
class TestLoginComplete:
    """LOGIN_COMPLETE_JS：只有“不在 /login”且“userInfo 里有真实昵称”才算登录完成"""

    async def test_login_page_with_nickname_is_not_complete(self):
        """在 /login 上，即使有昵称也不算登录完成（扫码回执刚到时的状态）"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p, "/login", {"user": {"userInfo": {"nickname": "testuser"}}}
            )
            try:
                assert await page.evaluate(LOGIN_COMPLETE_JS) is False
            finally:
                await browser.close()

    async def test_explore_with_nickname_ref_is_complete(self):
        """在 /explore 上，userInfo 是含昵称的 Vue ref，算登录完成"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p,
                "/explore",
                {
                    "user": {
                        "loggedIn": {"__v_isRef": True, "_value": True},
                        "userInfo": {
                            "__v_isRef": True,
                            "_value": {"nickname": "testuser"},
                        },
                    }
                },
            )
            try:
                assert await page.evaluate(LOGIN_COMPLETE_JS) is True
                # 同时验证 Python 封装 is_login_complete 走同一条判断
                assert await LoginAction(None).is_login_complete(page) is True
            finally:
                await browser.close()

    async def test_explore_with_plain_user_info_is_complete(self):
        """userInfo 是普通对象（非 ref）时同样能识别"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p, "/explore", {"user": {"userInfo": {"nickname": "testuser"}}}
            )
            try:
                assert await page.evaluate(LOGIN_COMPLETE_JS) is True
            finally:
                await browser.close()

    async def test_explore_logged_in_but_no_nickname_is_not_complete(self):
        """核心回归用例：loggedIn 已为 true，但 userInfo 里还没有昵称，
        之前只看 loggedIn/URL 的判断会在这里误报登录成功"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p,
                "/explore",
                {
                    "user": {
                        "loggedIn": {"__v_isRef": True, "_value": True},
                        "userInfo": {"__v_isRef": True, "_value": None},
                    }
                },
            )
            try:
                assert await page.evaluate(LOGIN_COMPLETE_JS) is False
                assert await LoginAction(None).is_login_complete(page) is False
            finally:
                await browser.close()

    async def test_explore_without_user_info_is_not_complete(self):
        """userInfo 缺失时不算登录完成"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(p, "/explore", {"user": {}})
            try:
                assert await page.evaluate(LOGIN_COMPLETE_JS) is False
            finally:
                await browser.close()


@pytest.mark.browser
@pytest.mark.asyncio
class TestFeedsReady:
    """FEEDS_READY_JS / SEARCH_READY_JS：等解包后的数组真正非空"""

    async def test_feeds_ready_after_delayed_load(self):
        """数据晚到 2 秒，等待条件仍能等到它（旧逻辑只等 state 出现会读空）"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p,
                "/explore",
                {"feed": {"feeds": {"__v_isRef": True, "_value": []}}},
            )
            try:
                await page.evaluate(
                    "() => { setTimeout(() => {"
                    " window.__INITIAL_STATE__.feed.feeds._value.push({id: '1'});"
                    " }, 2000); }"
                )
                await page.wait_for_function(FEEDS_READY_JS, timeout=10000)
            finally:
                await browser.close()

    async def test_feeds_not_ready_when_still_empty(self):
        """数组一直为空时，等待条件不满足（应超时，而不是误判有数据）"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p,
                "/explore",
                {"feed": {"feeds": {"__v_isRef": True, "_value": []}}},
            )
            try:
                with pytest.raises(PlaywrightTimeoutError):
                    await page.wait_for_function(FEEDS_READY_JS, timeout=2000)
            finally:
                await browser.close()

    async def test_search_ready_after_delayed_load(self):
        """搜索结果晚到时同样能等到"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(
                p,
                "/search",
                {"search": {"feeds": {"__v_isRef": True, "_value": []}}},
            )
            try:
                await page.evaluate(
                    "() => { setTimeout(() => {"
                    " window.__INITIAL_STATE__.search.feeds._value.push({id: '1'});"
                    " }, 2000); }"
                )
                await page.wait_for_function(SEARCH_READY_JS, timeout=10000)
            finally:
                await browser.close()
