"""首页推荐列表模块"""

import json
from playwright.async_api import Page
import logging

logger = logging.getLogger(__name__)

from xhs_kit.po.browser import BrowserManager
from xhs_kit.po.models import Feed, FeedsListResponse


# 等待首页推荐数据真正到达的页面条件。__INITIAL_STATE__ 几乎立刻就
# 存在，但 feed.feeds 的 _value 在慢网络下要十几秒才变成非空数组；
# 只等 state 出现就读，会读到 undefined/空数组而返回 0 条。
FEEDS_READY_JS = """() => {
    const st = window.__INITIAL_STATE__;
    if (!st || !st.feed) return false;
    const f = st.feed.feeds;
    const v = f && (f.value !== undefined ? f.value : f._value);
    return Array.isArray(v) && v.length > 0;
}"""


class FeedsListAction:
    """获取首页推荐列表"""

    XHS_HOME_URL = "https://www.xiaohongshu.com"

    def __init__(self, browser: BrowserManager):
        self.browser = browser

    async def get_feeds_list(self) -> FeedsListResponse:
        """获取首页推荐列表"""
        page = await self.browser.new_page()

        try:
            await page.goto(self.XHS_HOME_URL)
            await page.wait_for_load_state("load")

            # 等待推荐数据真正到达（见 FEEDS_READY_JS）。
            # 超时不抛错：真正空的推荐也应返回 0 条，而不是报错。
            try:
                await page.wait_for_function(FEEDS_READY_JS, timeout=60000)
            except Exception:
                logger.warning("首页推荐数据 60 秒内未出现，按现有内容提取")

            feeds = await self._extract_feeds(page)
            logger.info(f"获取到 {len(feeds)} 条首页推荐")
            
            return FeedsListResponse(feeds=feeds, count=len(feeds))
        finally:
            await page.close()
    
    async def _extract_feeds(self, page: Page) -> list[Feed]:
        """提取首页推荐列表"""
        result = await page.evaluate("""() => {
            if (window.__INITIAL_STATE__ &&
                window.__INITIAL_STATE__.feed &&
                window.__INITIAL_STATE__.feed.feeds) {
                const feeds = window.__INITIAL_STATE__.feed.feeds;
                const feedsData = feeds.value !== undefined ? feeds.value : feeds._value;
                if (feedsData) {
                    return JSON.stringify(feedsData);
                }
            }
            return "";
        }""")
        
        if not result:
            logger.warning("未找到首页推荐数据")
            return []
        
        try:
            raw_feeds = json.loads(result)
            feeds = []
            for item in raw_feeds:
                try:
                    note_card = item.get("note_card") or item.get("noteCard") or {}
                    user = note_card.get("user") or {}
                    interact_info = note_card.get("interact_info") or note_card.get("interactInfo") or {}
                    cover = note_card.get("cover") or {}
                    
                    feed = Feed(
                        id=item.get("id", ""),
                        model_type=item.get("model_type") or item.get("modelType") or "",
                        xsec_token=item.get("xsec_token") or item.get("xsecToken") or "",
                        display_title=note_card.get("display_title") or note_card.get("displayTitle") or "",
                        note_type=note_card.get("type") or "",
                        user_id=user.get("user_id") or user.get("userId") or "",
                        nickname=user.get("nickname") or user.get("nick_name") or "",
                        liked_count=str(interact_info.get("liked_count") or interact_info.get("likedCount") or "0"),
                        cover_url=cover.get("url_default") or cover.get("urlDefault") or "",
                    )
                    feeds.append(feed)
                except Exception as e:
                    logger.debug(f"解析 feed 失败: {e}")
                    continue
            return feeds
        except json.JSONDecodeError as e:
            logger.error(f"JSON 解析失败: {e}")
            return []
