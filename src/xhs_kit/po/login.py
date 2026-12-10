"""登录模块"""

import asyncio
from typing import Optional
from playwright.async_api import Page
import logging

logger = logging.getLogger(__name__)

from xhs_kit.po.browser import BrowserManager
from xhs_kit.po.models import LoginStatus, LoginQrcodeResponse


# 判定“登录真正完成”的页面条件。
#
# 只看 URL 或登录元素会误判：扫码回执到达时 web_session 就已变化、
# __INITIAL_STATE__.user.loggedIn 也可能在昵称仍为 null 时就为 true，
# 且页面还会慢慢重定向回登录墙。只有同时满足才算登录成功：
#   1. 页面不在 /login（已到 /explore 等登录后页面）；
#   2. __INITIAL_STATE__.user.userInfo 里有真实昵称。
# 注意：当前页面上 userInfo 是 Vue ref，真实数据在 _value 里，
# 直接读 userInfo.nickname 会一直是 undefined，所以要先解包。
LOGIN_COMPLETE_JS = """() => {
    if (location.pathname.includes('/login')) return false;
    const st = window.__INITIAL_STATE__;
    if (!st || !st.user) return false;
    let info = st.user.userInfo;
    if (info && info.__v_isRef) info = info._value;
    if (!info) return false;
    const nickname = info.nickname || info.name;
    return typeof nickname === 'string' && nickname.length > 0;
}"""


class LoginAction:
    """登录操作"""

    XHS_URL = "https://www.xiaohongshu.com/explore"
    QRCODE_SELECTOR = ".login-container .qrcode-img"

    def __init__(self, browser: BrowserManager):
        self.browser = browser

    async def is_login_complete(self, page: Page) -> bool:
        """按页面真实状态判断登录是否真正完成。

        见 LOGIN_COMPLETE_JS：只看 URL、登录元素或 user.loggedIn
        都会误判（扫码回执到达时这些信号就已出现，但登录流程还没走完，
        页面随后还可能重定向回登录墙）。页面状态异常时返回 False，不抛错。
        """
        try:
            return bool(await page.evaluate(LOGIN_COMPLETE_JS))
        except Exception as e:
            logger.debug(f"判断登录完成状态失败: {e}")
            return False
    
    def has_cookies(self) -> bool:
        """快速检查是否有 cookies 文件（不打开浏览器）"""
        from xhs_kit.po.cookies import get_cookies_file_path
        return get_cookies_file_path().exists()
    
    async def check_login_status(self, quick: bool = False) -> LoginStatus:
        """检查登录状态
        
        Args:
            quick: 如果为 True，只检查 cookies 文件是否存在，不打开浏览器验证
        """
        if quick:
            # 快速检查：只看 cookies 文件是否存在
            return LoginStatus(is_logged_in=self.has_cookies())
        
        page = await self.browser.new_page()
        try:
            await page.goto(self.XHS_URL)
            await page.wait_for_load_state("load")
            await asyncio.sleep(3)
            
            # 按页面真实状态检查（多次尝试，页面重定向到登录墙需要时间）
            for _ in range(5):
                if await self.is_login_complete(page):
                    return LoginStatus(is_logged_in=True)
                await asyncio.sleep(1)

            return LoginStatus(is_logged_in=False)
        finally:
            await page.close()
    
    async def get_login_qrcode(self) -> LoginQrcodeResponse:
        """获取登录二维码
        
        返回二维码图片的 base64 数据，并在后台等待扫码登录
        """
        page = await self.browser.new_page()
        
        await page.goto(self.XHS_URL)
        await page.wait_for_load_state("load")
        await asyncio.sleep(2)
        
        # 检查是否已登录
        if await self.is_login_complete(page):
            await page.close()
            return LoginQrcodeResponse(
                timeout="0s",
                is_logged_in=True,
                img=None
            )
        
        # 获取二维码图片
        qrcode_elem = page.locator(self.QRCODE_SELECTOR)
        img_src = await qrcode_elem.get_attribute("src")
        
        if not img_src:
            await page.close()
            raise Exception("无法获取二维码图片")
        
        # 启动后台任务等待登录
        timeout_seconds = 240
        asyncio.create_task(self._wait_for_login(page, timeout_seconds))
        
        return LoginQrcodeResponse(
            timeout=f"{timeout_seconds}s",
            is_logged_in=False,
            img=img_src
        )
    
    async def _wait_for_login(self, page: Page, timeout: int) -> bool:
        """等待扫码登录完成"""
        try:
            # 轮询检测登录完成（见 LOGIN_COMPLETE_JS：只看 URL 或登录元素会误判）
            for _ in range(timeout * 2):  # 每 0.5 秒检查一次
                await asyncio.sleep(0.5)
                if await self.is_login_complete(page):
                    logger.info("登录成功")
                    await self.browser.save_cookies(page)
                    await page.close()
                    return True
            
            logger.warning("登录超时")
            await page.close()
            return False
        except Exception as e:
            logger.error(f"等待登录时出错: {e}")
            try:
                await page.close()
            except:
                pass
            return False
    
    async def login_interactive(self) -> bool:
        """交互式登录（非 headless 模式下使用）
        
        打开浏览器，等待用户扫码登录
        返回 True 表示已登录（包括之前已登录和本次登录成功）
        """
        logger.info("login_interactive 被调用，准备打开浏览器")
        page = await self.browser.new_page()
        logger.info("login_interactive: 浏览器页面已创建")
        
        try:
            await page.goto(self.XHS_URL)
            await page.wait_for_load_state("load")
            await asyncio.sleep(2)
            
            # 检查是否已登录
            if await self.is_login_complete(page):
                logger.info("已经登录，无需重复登录")
                return True

            logger.info("请扫描二维码登录...")

            # 等待登录真正完成，最多 4 分钟
            try:
                await page.wait_for_function(LOGIN_COMPLETE_JS, timeout=240000)
                logger.info("登录成功")
                await self.browser.save_cookies(page)
                return True
            except Exception:
                logger.warning("登录超时")
                return False
        finally:
            await page.close()
