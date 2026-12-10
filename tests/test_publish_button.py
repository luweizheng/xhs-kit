"""发布按钮测试（需要浏览器）

验证 _click_publish_button / _click_shadow_publish_button 在发布按钮
移进 xhs-publish-btn 的 closed Shadow DOM 后的行为（见 issue #1）。
测试用本地拦截的模拟页面，不访问真实小红书、不需要登录、不发帖。

运行：pytest tests/test_publish_button.py --with-browser
"""

import pytest
from playwright.async_api import async_playwright

from xhs_kit.po.publish import PublishAction

MOCK_HTML = "<html><head><title>mock</title></head><body>mock</body></html>"


async def open_mock_page(p):
    """打开一个本地拦截的模拟页面。"""
    browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
    page = await browser.new_page()

    async def _fulfill_mock(route):
        await route.fulfill(status=200, content_type="text/html", body=MOCK_HTML)

    await page.route("https://www.xiaohongshu.com/mock/publish", _fulfill_mock)
    await page.goto("https://www.xiaohongshu.com/mock/publish")
    return browser, page


SHADOW_SETUP_JS = """() => {
    const host = document.createElement('xhs-publish-btn');
    document.body.appendChild(host);
    const shadow = host.attachShadow({mode: 'closed'});
    shadow.innerHTML = '<div class="publish-page-publish-btn">'
        + '<button class="ce-btn white">暂存离开</button>'
        + '<button class="ce-btn bg-red">发布</button></div>';
    shadow.querySelector('button.bg-red').addEventListener('click', () => {
        window.__shadowPublishClicked = true;
        // 模拟点发布后调发笔记接口
        fetch('/web_api/sns/v2/note', {method: 'POST'}).catch(() => {});
    });
    shadow.querySelector('button.white').addEventListener('click', () => {
        window.__shadowDraftClicked = true;
    });
}"""


async def route_note_api(page):
    """把发笔记接口拦截成本地 200，模拟发布成功。"""

    async def _fulfill_note(route):
        await route.fulfill(status=200, content_type="application/json",
                            body='{"code": 0}')

    await page.route("**/web_api/sns/v2/note", _fulfill_note)


@pytest.mark.browser
@pytest.mark.asyncio
class TestShadowPublishButton:
    """_click_shadow_publish_button：穿透 closed Shadow DOM 点发布按钮"""

    async def test_clicks_publish_button_inside_closed_shadow_dom(self):
        """Shadow DOM 里的红色“发布”按钮被点到，“暂存离开”没被点"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(p)
            try:
                await page.evaluate(SHADOW_SETUP_JS)
                await PublishAction(None)._click_shadow_publish_button(page)
                assert await page.evaluate("window.__shadowPublishClicked === true")
                assert await page.evaluate("window.__shadowDraftClicked !== true")
            finally:
                await browser.close()

    async def test_raises_when_no_shadow_host(self):
        """没有 xhs-publish-btn 时应明确报错，而不是静默失败"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(p)
            try:
                with pytest.raises(Exception, match="xhs-publish-btn"):
                    await PublishAction(None)._click_shadow_publish_button(page)
            finally:
                await browser.close()


@pytest.mark.browser
@pytest.mark.asyncio
class TestClickPublishButton:
    """_click_publish_button：旧选择器优先，找不到再走 CDP"""

    async def test_old_selector_first(self):
        """light DOM 里有旧选择器时直接点它，不进 Shadow DOM"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(p)
            try:
                await route_note_api(page)
                await page.evaluate("""() => {
                    const wrap = document.createElement('div');
                    wrap.className = 'publish-page-publish-btn';
                    wrap.innerHTML = '<button class="bg-red">发布</button>';
                    document.body.appendChild(wrap);
                    wrap.querySelector('button').addEventListener('click', () => {
                        window.__oldSelectorClicked = true;
                        fetch('/web_api/sns/v2/note', {method: 'POST'}).catch(() => {});
                    });
                }""")
                await PublishAction(None)._click_publish_button(page)
                assert await page.evaluate("window.__oldSelectorClicked === true")
            finally:
                await browser.close()

    async def test_falls_back_to_shadow_dom(self):
        """light DOM 里没有旧选择器时，走 CDP 点 Shadow DOM 里的发布按钮"""
        async with async_playwright() as p:
            browser, page = await open_mock_page(p)
            try:
                await route_note_api(page)
                await page.evaluate(SHADOW_SETUP_JS)
                await PublishAction(None)._click_publish_button(page)
                assert await page.evaluate("window.__shadowPublishClicked === true")
            finally:
                await browser.close()
