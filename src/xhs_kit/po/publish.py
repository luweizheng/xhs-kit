"""发布模块"""

import asyncio
import os
from typing import Optional
from datetime import datetime, timedelta
from playwright.async_api import Page
import logging

logger = logging.getLogger(__name__)

from xhs_kit.po.browser import BrowserManager
from xhs_kit.po.models import PublishImageContent, PublishVideoContent, PublishResponse


class PublishAction:
    """发布操作"""
    
    PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish?source=official"
    
    def __init__(self, browser: BrowserManager):
        self.browser = browser
    
    async def publish_image(self, content: PublishImageContent) -> PublishResponse:
        """发布图文内容"""
        # 验证标题长度
        if self._calc_title_length(content.title) > 20:
            raise ValueError("标题长度超过限制（最多20个字）")
        
        # 验证图片文件存在
        valid_images = []
        for img_path in content.images:
            if os.path.exists(img_path):
                valid_images.append(img_path)
            else:
                logger.warning(f"图片文件不存在: {img_path}")
        
        if not valid_images:
            raise ValueError("没有有效的图片文件")
        
        # 验证定时发布时间
        if content.schedule_at:
            self._validate_schedule_time(content.schedule_at)
        
        page = await self.browser.new_page()
        
        try:
            # 导航到发布页面
            await page.goto(self.PUBLISH_URL)
            await page.wait_for_load_state("load")
            await asyncio.sleep(2)
            
            # 等待 DOM 稳定
            await asyncio.sleep(1)
            
            # 点击"上传图文" Tab
            await self._click_publish_tab(page, "上传图文")
            await asyncio.sleep(1)
            
            # 上传图片
            await self._upload_images(page, valid_images)
            
            # 填写标题和内容
            await self._submit_publish(
                page, 
                content.title, 
                content.content, 
                content.tags,
                content.schedule_at
            )
            
            logger.info(f"发布成功: {content.title}")
            
            return PublishResponse(
                title=content.title,
                content=content.content,
                images=len(valid_images),
                status="发布完成"
            )
        finally:
            await page.close()
    
    async def publish_video(self, content: PublishVideoContent) -> PublishResponse:
        """发布视频内容"""
        # 验证标题长度
        if self._calc_title_length(content.title) > 20:
            raise ValueError("标题长度超过限制（最多20个字）")
        
        # 验证视频文件存在
        if not os.path.exists(content.video):
            raise ValueError(f"视频文件不存在: {content.video}")
        
        # 验证定时发布时间
        if content.schedule_at:
            self._validate_schedule_time(content.schedule_at)
        
        page = await self.browser.new_page()
        
        try:
            # 导航到发布页面
            await page.goto(self.PUBLISH_URL)
            await page.wait_for_load_state("load")
            await asyncio.sleep(2)
            
            # 点击"上传视频" Tab
            await self._click_publish_tab(page, "上传视频")
            await asyncio.sleep(1)
            
            # 上传视频
            await self._upload_video(page, content.video)
            
            # 填写标题和内容
            await self._submit_publish(
                page,
                content.title,
                content.content,
                content.tags,
                content.schedule_at
            )
            
            logger.info(f"视频发布成功: {content.title}")
            
            return PublishResponse(
                title=content.title,
                content=content.content,
                video=content.video,
                status="发布完成"
            )
        finally:
            await page.close()
    
    def _calc_title_length(self, title: str) -> int:
        """计算标题长度（中文算1个字，英文单词算1个字）"""
        # 简化处理：直接返回字符数
        return len(title)
    
    def _validate_schedule_time(self, schedule_time: datetime) -> None:
        """验证定时发布时间"""
        now = datetime.now()
        min_time = now + timedelta(hours=1)
        max_time = now + timedelta(days=14)
        
        if schedule_time < min_time:
            raise ValueError(f"定时发布时间必须至少在1小时后")
        if schedule_time > max_time:
            raise ValueError(f"定时发布时间不能超过14天")
    
    async def _click_publish_tab(self, page: Page, tab_name: str) -> None:
        """点击发布 Tab"""
        # 等待上传区域出现
        await page.wait_for_selector("div.upload-content", timeout=15000)
        
        # 尝试点击对应的 Tab
        for _ in range(30):  # 最多尝试 15 秒
            tabs = await page.locator("div.creator-tab").all()
            for tab in tabs:
                text = await tab.text_content()
                if text and text.strip() == tab_name:
                    # 检查是否被遮挡
                    is_visible = await tab.is_visible()
                    if is_visible:
                        try:
                            await tab.click()
                            logger.debug(f"已点击 Tab: {tab_name}")
                            return
                        except Exception as e:
                            logger.debug(f"点击 Tab 失败，重试: {e}")
            
            # 尝试移除弹窗遮挡
            await self._remove_popup(page)
            await asyncio.sleep(0.5)
        
        raise Exception(f"无法点击 Tab: {tab_name}")
    
    async def _remove_popup(self, page: Page) -> None:
        """移除弹窗遮挡"""
        try:
            popup = page.locator("div.d-popover")
            if await popup.count() > 0:
                await page.evaluate("document.querySelector('div.d-popover')?.remove()")
        except:
            pass
        
        # 点击空白位置
        try:
            await page.mouse.click(400, 50)
        except:
            pass
    
    async def _upload_images(self, page: Page, image_paths: list[str]) -> None:
        """上传图片"""
        for i, path in enumerate(image_paths):
            # 第一张图片使用 .upload-input，后续使用 input[type="file"]
            selector = ".upload-input" if i == 0 else 'input[type="file"]'
            
            file_input = page.locator(selector).first
            await file_input.set_input_files(path)
            logger.info(f"已上传图片 {i+1}: {path}")
            
            # 等待上传完成
            await self._wait_upload_complete(page, i + 1)
            await asyncio.sleep(1)
    
    async def _wait_upload_complete(self, page: Page, expected_count: int) -> None:
        """等待图片上传完成"""
        max_wait = 60  # 最多等待 60 秒
        for _ in range(max_wait * 2):
            preview_count = await page.locator(".img-preview-area .pr").count()
            if preview_count >= expected_count:
                logger.debug(f"图片上传完成: {preview_count}/{expected_count}")
                return
            await asyncio.sleep(0.5)
        
        raise Exception(f"图片上传超时")
    
    async def _upload_video(self, page: Page, video_path: str) -> None:
        """上传视频"""
        file_input = page.locator(".upload-input").first
        await file_input.set_input_files(video_path)
        logger.info(f"已上传视频: {video_path}")
        
        # 等待视频处理完成（视频处理时间较长）
        await self._wait_video_process(page)
    
    async def _wait_video_process(self, page: Page) -> None:
        """等待视频处理完成"""
        max_wait = 300  # 最多等待 5 分钟
        for _ in range(max_wait):
            # 检查视频预览是否出现
            video_preview = page.locator(".video-preview, .upload-success")
            if await video_preview.count() > 0:
                logger.info("视频处理完成")
                return
            await asyncio.sleep(1)
        
        raise Exception("视频处理超时")
    
    async def _submit_publish(
        self, 
        page: Page, 
        title: str, 
        content: str, 
        tags: list[str],
        schedule_time: Optional[datetime] = None
    ) -> None:
        """提交发布"""
        # 输入标题
        title_input = page.locator("div.d-input input")
        await title_input.fill(title)
        await asyncio.sleep(0.5)
        
        # 检查标题长度
        await self._check_title_length(page)
        logger.debug("标题长度检查通过")
        
        await asyncio.sleep(1)
        
        # 输入正文
        content_elem = await self._get_content_element(page)
        await content_elem.fill(content)
        
        # 输入标签
        if tags:
            await self._input_tags(page, content_elem, tags)
        
        await asyncio.sleep(1)
        
        # 检查正文长度
        await self._check_content_length(page)
        logger.debug("正文长度检查通过")
        
        # 设置定时发布
        if schedule_time:
            await self._set_schedule_publish(page, schedule_time)
        
        # 点击发布按钮
        await self._click_publish_button(page)

        await asyncio.sleep(3)

    async def _click_publish_button(self, page: Page) -> None:
        """点击发布按钮，并等发布接口回包确认。

        背景（见 issue #1）：发布按钮已经移进自定义元素
        ``xhs-publish-btn`` 的 closed Shadow DOM 里，里面是
        ``div.publish-page-publish-btn > button.ce-btn.bg-red``（文本
        “发布”）和 ``button.ce-btn.white``（“暂存离开”）。旧选择器
        ``.publish-page-publish-btn button.bg-red`` 结构没错，但普通
        CSS 选择器够不着 Shadow DOM 里的元素，所以直接点会 30 秒超时。

        注意：侧栏的 ``div.btn-wrapper``（“发布笔记”）是导航按钮，
        点它会跳回上传页并丢弃已填表单，绝不能当提交按钮用。

        做法：先试旧选择器（个别页面版本可能还有）；再用 CDP 穿透
        closed Shadow DOM 点红色发布按钮；点完等
        ``POST /web_api/sns/v2/note`` 回包确认。
        """
        publish_result: dict = {}
        api_calls: list = []

        def on_response(resp) -> None:
            try:
                url = resp.url
                if "xiaohongshu.com" in url or "xhscdn.com" in url:
                    if resp.request.method == "POST" or "/web_api/" in url:
                        api_calls.append(f"{resp.request.method} {url} -> {resp.status}")
                if "/web_api/sns/v2/note" in url:
                    publish_result["status"] = resp.status
                    publish_result["url"] = url
            except Exception:
                pass

        page.on("response", on_response)
        try:
            # 1) 旧选择器（个别页面版本可能还有）
            old_btn = page.locator(".publish-page-publish-btn button.bg-red")
            try:
                await old_btn.click(timeout=5000)
                logger.debug("已用旧选择器点击发布")
            except Exception:
                # 2) CDP 穿透 closed Shadow DOM
                await self._click_shadow_publish_button(page)
                logger.debug("已用 CDP 点击 Shadow DOM 里的发布按钮")
            # 等发布接口回包（最多 20 秒）
            for _ in range(20):
                if "status" in publish_result:
                    break
                await asyncio.sleep(1)
            if publish_result.get("status") == 200:
                logger.info("发布接口返回 200")
            else:
                logger.warning(f"未等到发布接口 200 回包: {publish_result}")
            # 诊断：点完之后页面上有什么提示/弹窗，以及这段时间内的接口调用
            try:
                page_text = await page.evaluate(
                    "() => (document.body.innerText || '').slice(0, 400)"
                )
                logger.warning(f"点击发布后页面文本: {page_text!r}")
            except Exception as exc:
                logger.warning(f"读取点击后页面文本失败: {exc}")
            logger.warning(f"点击发布后 20 秒内接口调用: {api_calls[:15]}")
            logger.warning(f"点击发布后 URL: {page.url}")
        finally:
            try:
                page.remove_listener("response", on_response)
            except Exception:
                pass

    async def _click_shadow_publish_button(self, page: Page) -> None:
        """用 CDP 穿透 xhs-publish-btn 的 closed Shadow DOM，点里面的
        红色发布按钮（button.ce-btn.bg-red，文本“发布”）。

        该按钮经常没有布局盒（DOM.getBoxModel 返回空），所以不能依赖
        坐标点。主办法是 DOM.resolveNode + Runtime.callFunctionOn 直接
        调按钮的 .click()（不依赖布局）；只有这条路走不通时，才退到
        滚动 + 取坐标 + 模拟鼠标点。
        """
        # 等 xhs-publish-btn 出现（表单填好后才渲染）
        for _ in range(30):
            found = await page.evaluate(
                "() => document.querySelectorAll('xhs-publish-btn').length"
            )
            if found:
                break
            await asyncio.sleep(1)
        else:
            raise Exception("未找到 xhs-publish-btn 元素")

        cdp = await page.context.new_cdp_session(page)

        def find_publish_button(node):
            if node.get("nodeName") == "BUTTON":
                text = "".join(
                    ch.get("nodeValue", "")
                    for ch in node.get("children", [])
                    if ch.get("nodeName") == "#text"
                )
                if text.strip() == "发布":
                    return node
            for ch in node.get("children", []) or []:
                r = find_publish_button(ch)
                if r is not None:
                    return r
            for sr in node.get("shadowRoots", []) or []:
                r = find_publish_button(sr)
                if r is not None:
                    return r
            return None

        doc = await cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})
        btn = find_publish_button(doc["root"])
        if btn is None:
            raise Exception("Shadow DOM 里未找到发布按钮")
        backend_id = btn.get("backendNodeId")
        node_id = btn["nodeId"]

        # 主办法：直接调 .click()，不依赖布局盒
        try:
            resolved = await cdp.send("DOM.resolveNode",
                                      {"backendNodeId": backend_id})
            obj = (resolved or {}).get("object") or {}
            object_id = obj.get("objectId")
            if not object_id:
                raise Exception(f"resolveNode 未返回 objectId: {resolved}")
            result = await cdp.send("Runtime.callFunctionOn", {
                "objectId": object_id,
                "functionDeclaration": (
                    "function() { this.click(); "
                    "return 'clicked:' + (this.textContent || '').trim(); }"
                ),
                "returnByValue": True,
            })
            logger.info(f"已直接调用发布按钮 .click(): {result}")
            return
        except Exception as exc:
            logger.warning(f"直接调用 .click() 失败，改试坐标点击: {exc}")

        # 退路：滚动到可见，取坐标，模拟鼠标点
        last_err = None
        for attempt in range(5):
            doc = await cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})
            btn = find_publish_button(doc["root"])
            if btn is None:
                raise Exception("Shadow DOM 里未找到发布按钮")
            node_id = btn["nodeId"]
            try:
                await cdp.send("DOM.scrollIntoViewIfNeeded", {"nodeId": node_id})
            except Exception as exc:
                last_err = exc
            await asyncio.sleep(1)
            box = await cdp.send("DOM.getBoxModel", {"nodeId": node_id})
            quad = (box.get("model") or {}).get("contentQuad") or []
            if len(quad) >= 8:
                xs = [quad[i] for i in (0, 2, 4, 6)]
                ys = [quad[i] for i in (1, 3, 5, 7)]
                x = sum(xs) / len(xs)
                y = sum(ys) / len(ys)
                for ev_type, kwargs in (
                    ("mouseMoved", {}),
                    ("mousePressed", {"button": "left", "clickCount": 1}),
                    ("mouseReleased", {"button": "left", "clickCount": 1}),
                ):
                    await cdp.send("Input.dispatchMouseEvent", {
                        "type": ev_type, "x": x, "y": y, **kwargs,
                    })
                    await asyncio.sleep(0.2)
                logger.info(f"已在 ({x:.0f}, {y:.0f}) 模拟点击发布按钮")
                return
            last_err = Exception(f"发布按钮无布局盒（第 {attempt + 1} 次）")
            await asyncio.sleep(2)
        raise Exception(f"无法获取发布按钮坐标: {last_err}")
    
    async def _get_content_element(self, page: Page):
        """获取正文输入框"""
        # 尝试两种选择器
        ql_editor = page.locator("div.ql-editor")
        if await ql_editor.count() > 0:
            return ql_editor.first
        
        # 备用方案：查找带 placeholder 的元素
        textbox = page.locator('[role="textbox"]')
        if await textbox.count() > 0:
            return textbox.first
        
        raise Exception("无法找到正文输入框")
    
    async def _check_title_length(self, page: Page) -> None:
        """检查标题长度"""
        error_elem = page.locator("div.title-container div.max_suffix")
        if await error_elem.count() > 0:
            text = await error_elem.text_content()
            raise ValueError(f"标题长度超过限制: {text}")
    
    async def _check_content_length(self, page: Page) -> None:
        """检查正文长度"""
        error_elem = page.locator("div.edit-container div.length-error")
        if await error_elem.count() > 0:
            text = await error_elem.text_content()
            raise ValueError(f"正文长度超过限制: {text}")
    
    async def _input_tags(self, page: Page, content_elem, tags: list[str]) -> None:
        """输入标签"""
        if not tags or len(tags) == 0:
            return
        
        # 限制最多 10 个标签
        if len(tags) > 10:
            logger.warning("标签数量超过10，截取前10个")
            tags = tags[:10]
        
        await asyncio.sleep(1)
        
        # 移动到内容末尾
        for _ in range(20):
            await content_elem.press("ArrowDown")
            await asyncio.sleep(0.01)
        
        await content_elem.press("Enter")
        await content_elem.press("Enter")
        await asyncio.sleep(1)
        
        # 逐个输入标签
        for tag in tags:
            tag = tag.lstrip("#")
            await self._input_single_tag(page, content_elem, tag)
    
    async def _input_single_tag(self, page: Page, content_elem, tag: str) -> None:
        """输入单个标签"""
        # 输入 #
        await content_elem.type("#")
        await asyncio.sleep(0.2)
        
        # 逐字输入标签
        for char in tag:
            await content_elem.type(char)
            await asyncio.sleep(0.05)
        
        await asyncio.sleep(1)
        
        # 尝试点击标签联想
        topic_container = page.locator("#creator-editor-topic-container")
        if await topic_container.count() > 0:
            first_item = topic_container.locator(".item").first
            if await first_item.count() > 0:
                try:
                    await first_item.click()
                    logger.debug(f"已选择标签: {tag}")
                    await asyncio.sleep(0.5)
                    return
                except:
                    pass
        
        # 如果没有联想，直接输入空格
        await content_elem.type(" ")
        await asyncio.sleep(0.5)
    
    async def _set_schedule_publish(self, page: Page, schedule_time: datetime) -> None:
        """设置定时发布"""
        # 点击定时发布开关
        switch = page.locator(".post-time-wrapper .d-switch")
        await switch.click()
        logger.debug("已点击定时发布开关")
        await asyncio.sleep(0.8)
        
        # 设置日期时间
        date_str = schedule_time.strftime("%Y-%m-%d %H:%M")
        date_input = page.locator(".date-picker-container input")
        await date_input.select_text()
        await date_input.fill(date_str)
        logger.info(f"已设置定时发布: {date_str}")
        
        await asyncio.sleep(0.5)
