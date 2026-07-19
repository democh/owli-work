"""浏览器会话：封装单个页面的 CDP 通信、Screencast 与 AriaSnapshot。"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from patchright.async_api import Page, BrowserContext, CDPSession

from . import events

logger = logging.getLogger(__name__)

# 加载元素提取 JS（从同目录的 extract_elements.js 读取）
_EXTRACT_JS_PATH = Path(__file__).parent / "extract_elements.js"
_EXTRACT_JS: str | None = None


def _get_extract_js() -> str:
    """加载并缓存 extract_elements.js 内容。"""
    global _EXTRACT_JS
    if _EXTRACT_JS is None:
        _EXTRACT_JS = _EXTRACT_JS_PATH.read_text(encoding="utf-8")
    return _EXTRACT_JS

# Set-of-Marks 编号 overlay JS（从同目录 mark_overlay.js 读取）
_MARK_OVERLAY_JS_PATH = Path(__file__).parent / "mark_overlay.js"
_MARK_OVERLAY_JS: str | None = None


def _get_mark_overlay_js() -> str:
    """加载并缓存 mark_overlay.js 内容。"""
    global _MARK_OVERLAY_JS
    if _MARK_OVERLAY_JS is None:
        _MARK_OVERLAY_JS = _MARK_OVERLAY_JS_PATH.read_text(encoding="utf-8")
    return _MARK_OVERLAY_JS

# Screencast 帧回调类型（同步，不阻塞事件循环）
OnFrame = Callable[[dict[str, Any]], None]


class BrowserSession:
    """单个浏览器会话，封装 CDP 通信。

    提供：
    - 页面导航与操作（click/fill/press/scroll）
    - AriaSnapshot 获取（无障碍树）
    - CDP Screencast（实时帧推送）
    - 截图
    """

    def __init__(
        self,
        page: Page,
        context: BrowserContext,
        viewport_width: int = 1280,
        viewport_height: int = 720,
        on_close: Callable[[], None] | None = None,
        persistent: bool = False,
    ) -> None:
        self.id = str(uuid.uuid4())[:8]
        self._page = page
        self._context = context
        self._viewport_width = viewport_width
        self._viewport_height = viewport_height
        self._cdp_session: CDPSession | None = None
        self._screencast_active = False
        self._on_frame: OnFrame | None = None
        self._on_close = on_close
        self._closed = False
        self._persistent = persistent  # 持久化模式：关闭时不销毁 context
        self._last_frame_time: float = 0.0  # 上一帧时间戳（健康监控用）
        self._health_task: asyncio.Task | None = None  # screencast 健康监控任务
        # 控制台日志缓冲区：收集页面 console.log/warn/error 等输出
        self._console_logs: list[dict[str, Any]] = []
        self._console_max: int = 200  # 最多保留最近 200 条

        # 监听页面被外部关闭（用户手动关浏览器窗口）
        self._page.on("close", self._handle_page_close)
        # B9: 监听新标签页（target=_blank / window.open），自动切为活动 page
        try:
            self._context.on("page", self._handle_new_page)
        except Exception as e:
            logger.debug(f"注册新标签页监听失败: {e}")
        # B10: 注册 dialog / download 处理器
        self._setup_page_handlers(self._page)

    @property
    def page(self) -> Page:
        return self._page

    @property
    def is_closed(self) -> bool:
        return self._closed

    # ── 导航 ──

    async def navigate(self, url: str, timeout: int = 30000) -> dict[str, Any]:
        """导航到指定 URL，返回页面状态。

        仅等待 DOMContentLoaded，不再阻塞等待 networkidle。
        """
        try:
            await self._page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as e:
            logger.warning(f"导航异常: {e}")
        # 给页面一点渲染时间，但不阻塞
        await asyncio.sleep(0.5)
        return await self._build_state()

    async def get_url(self) -> str:
        return self._page.url

    async def get_title(self) -> str:
        return await self._page.title()

    async def get_viewport_size(self) -> tuple[int, int]:
        """返回当前页面真实视口尺寸 (width, height)。

        优先从 page.viewport_size 获取，失败时用 JS 实际测量。
        """
        try:
            # Playwright/patchright 提供的 viewport_size
            vp = self._page.viewport_size
            if vp and vp.get("width") and vp.get("height"):
                return (int(vp["width"]), int(vp["height"]))
        except Exception:
            pass
        # fallback: JS 实际测量
        try:
            size = await self._page.evaluate(
                "() => [window.innerWidth, window.innerHeight]"
            )
            if size and len(size) == 2:
                return (int(size[0]), int(size[1]))
        except Exception:
            pass
        # 最终 fallback: 配置值
        return (self._viewport_width, self._viewport_height)

    async def get_device_pixel_ratio(self) -> float:
        """获取页面 devicePixelRatio。

        B1: 用于坐标系归一。launch 的上下文已强制 device_scale_factor=1，
        截图为 CSS 逻辑像素；但 CDP 连接的外部 Chrome 无法强制 scale，
        此时截图可能是物理像素，视觉模型估算的坐标需按此比例归一。
        """
        try:
            dpr = await self._page.evaluate("() => window.devicePixelRatio || 1")
            return float(dpr) if dpr else 1.0
        except Exception:
            return 1.0

    # ── AriaSnapshot ──

    async def get_aria_snapshot(self) -> str:
        """获取当前页面的 Accessibility Tree（ariaSnapshot 格式）。

        优先使用 page.aria_snapshot()（patchright 新 API），
        fallback 到 CDP Accessibility.getFullAXTree。
        """
        try:
            # patchright 提供 aria_snapshot() 方法，直接返回字符串
            snapshot = await self._page.aria_snapshot(timeout=5000)
            if not snapshot or snapshot.strip() in ("", "(empty page)"):
                return "(empty page)"
            return snapshot
        except AttributeError:
            # 旧版 patchright 没有 aria_snapshot，尝试 accessibility
            try:
                snapshot = await self._page.accessibility.snapshot()
                if snapshot is None:
                    return "(empty page)"
                return self._format_aria_tree(snapshot)
            except Exception as e:
                logger.warning(f"获取 ariaSnapshot 失败: {e}")
                return f"(error: {e})"
        except Exception as e:
            logger.warning(f"获取 ariaSnapshot 失败: {e}")
            return f"(error: {e})"

    async def get_aria_snapshot_ai(self, depth: int | None = None) -> str:
        """获取 AI 优化模式的无障碍树（含 [ref=eN] 引用 + [box=x,y,w,h] 坐标）。

        使用 patchright aria_snapshot(mode="ai", boxes=True) 一步到位获取：
        - 元素语义结构（role + name）
        - 稳定的元素引用 [ref=eN]（供 click_by_ref / fill_by_ref 直接执行）
        - 元素坐标 [box=x,y,w,h]（供视口过滤和坐标 fallback）
        - iframe 快照（mode="ai" 特性）

        失败时 fallback 到 get_aria_snapshot()（纯文本树，无 ref/box）。
        """
        try:
            snapshot = await self._page.aria_snapshot(
                timeout=5000,
                mode="ai",
                boxes=True,
                depth=depth,
            )
            if not snapshot or snapshot.strip() in ("", "(empty page)"):
                return "(empty page)"
            return snapshot
        except Exception as e:
            logger.warning(f"获取 ariaSnapshot(AI) 失败: {e}，fallback 到普通模式")
            return await self.get_aria_snapshot()

    async def get_page_text(self, max_length: int = 3000) -> str:
        """获取页面可见文本内容（ariaSnapshot 的 fallback）。

        当 ariaSnapshot 为空或不完整时，用此方法获取页面文本。
        """
        try:
            # 获取 body 内的可见文本
            text = await self._page.evaluate("""
                () => {
                    const walker = document.createTreeWalker(
                        document.body,
                        NodeFilter.SHOW_TEXT,
                        {
                            acceptNode: (node) => {
                                const parent = node.parentElement;
                                if (!parent) return NodeFilter.FILTER_REJECT;
                                const style = window.getComputedStyle(parent);
                                if (style.display === 'none' || style.visibility === 'hidden') {
                                    return NodeFilter.FILTER_REJECT;
                                }
                                return NodeFilter.FILTER_ACCEPT;
                            }
                        }
                    );
                    const texts = [];
                    let node;
                    while (node = walker.nextNode()) {
                        const t = node.textContent.trim();
                        if (t && t.length > 1) texts.push(t);
                    }
                    return texts.join('\\n');
                }
            """)
            if not text or len(text.strip()) < 10:
                return "(页面文本内容为空)"
            # 截断过长的文本
            if len(text) > max_length:
                return text[:max_length] + "\n... (truncated)"
            return text
        except Exception as e:
            logger.warning(f"获取页面文本失败: {e}")
            return f"(error: {e})"

    def _format_aria_tree(self, node: dict, indent: int = 0) -> str:
        """将 Playwright accessibility snapshot 格式化为缩进文本树。"""
        lines: list[str] = []
        prefix = "  " * indent
        role = node.get("role", "")
        name = node.get("name", "")
        attrs: list[str] = []

        if node.get("level"):
            attrs.append(f"level={node['level']}")
        if node.get("checked") is not None:
            attrs.append(f"checked={node['checked']}")
        if node.get("pressed") is not None:
            attrs.append(f"pressed={node['pressed']}")
        if node.get("expanded") is not None:
            attrs.append(f"expanded={node['expanded']}")
        if node.get("focused"):
            attrs.append("focused")
        if node.get("disabled"):
            attrs.append("disabled")
        if node.get("value") and role in ("textbox", "slider", "spinbutton"):
            val = node["value"]
            if len(str(val)) < 50:
                attrs.append(f"value=\"{val}\"")

        attr_str = f" [{', '.join(attrs)}]" if attrs else ""
        name_str = f" \"{name}\"" if name else ""
        line = f"{prefix}- {role}{name_str}{attr_str}"
        lines.append(line)

        for child in node.get("children", []):
            lines.append(self._format_aria_tree(child, indent + 1))

        return "\n".join(lines)

    # ── 合并页面上下文（AX 树 + DOM 坐标） ──

    async def get_page_context(self, max_count: int = 100) -> dict:
        """获取合并的页面上下文：Accessibility Tree（语义）+ DOM 元素（坐标）。

        Returns:
            {
                "aria_tree": str,        # AX 树文本（语义结构）
                "elements": list[dict],  # DOM 可交互元素（含坐标）
                "merged_text": str,      # 合并后的紧凑文本给 LLM
            }
        """
        # 并行获取 AX 树和 DOM 元素
        aria_tree, elements = await asyncio.gather(
            self.get_aria_snapshot(),
            self.get_interactive_elements(max_count),
        )

        # 构建合并文本：AX 树做语义概览，DOM 元素做坐标索引
        merged = self._merge_context(aria_tree, elements)

        return {
            "aria_tree": aria_tree,
            "elements": elements,
            "merged_text": merged,
        }

    def _merge_context(self, aria_tree: str, elements: list[dict]) -> str:
        """合并 AX 树和 DOM 元素为 LLM 可读文本。

        策略：
        - AX 树提供语义结构（元素是什么角色、什么名称）
        - DOM 元素提供坐标索引（在哪里点击）
        - 通过 role + name 匹配，将坐标注入 AX 树节点
        """
        import re as _re

        # 构建坐标索引：(normalized_role, normalized_name) -> list[{x, y}]
        # 支持多个同名元素（如多个“确认”按钮）
        coord_index: dict[tuple[str, str], list[dict]] = {}
        for el in elements:
            role = (el.get("role") or "").lower().strip()
            name = (el.get("name") or el.get("placeholder") or el.get("text") or "").lower().strip()
            if name:
                # 精确 key：(role, name)
                if role:
                    coord_index.setdefault((role, name), []).append(el.get("center", {}))
                # 模糊 key：("", name) —— role 不匹配时的 fallback
                coord_index.setdefault(("", name), []).append(el.get("center", {}))

        # 每个 key 匹配时消耗一个坐标（按顺序）
        coord_cursor: dict[tuple[str, str], int] = {}

        def _pop_coord(r: str, n: str) -> dict | None:
            """从索引中消耗并返回下一个可用坐标。"""
            # 先尝试精确匹配 (role, name)
            for key in ((r, n), ("", n)):
                coords = coord_index.get(key)
                if not coords:
                    continue
                idx = coord_cursor.get(key, 0)
                if idx < len(coords):
                    coord_cursor[key] = idx + 1
                    c = coords[idx]
                    if c.get("x") and c.get("y"):
                        return c
            return None

        # 解析 AX 树行中的 role 和 name（处理引号安全）
        # patchright aria_snapshot 格式: "- role \"name\" [attrs]"
        _AX_LINE_RE = _re.compile(
            r'^(\s*-\s*)'
            r'([a-z]+(?:\s[a-z]+)*)'
            r'(?:\s+"((?:[^"\\]|\\.)*)")?'
            r'(.*?)$'
        )

        # 增强 AX 树：在每行末尾追加坐标
        enhanced_lines: list[str] = []
        used_coords: set[str] = set()

        for line in aria_tree.split("\n"):
            coord_suffix = ""
            m = _AX_LINE_RE.match(line)
            if m:
                r = m.group(2).strip().lower()
                n = (m.group(3) or "").strip().lower()
                if n:  # 只对有名称的节点匹配坐标
                    coord = _pop_coord(r, n)
                    if coord:
                        cx, cy = coord['x'], coord['y']
                        coord_suffix = f"  → ({cx},{cy})"
                        used_coords.add(f"{cx},{cy}")
            enhanced_lines.append(line + coord_suffix)

        enhanced_tree = "\n".join(enhanced_lines)

        # 补充 AX 树中没有的 DOM 元素（cursor:pointer 等非语义元素）
        supplemental: list[str] = []
        for el in elements:
            c = el.get("center", {})
            key = f"{c.get('x', 0)},{c.get('y', 0)}"
            if key not in used_coords and el.get("interactive"):
                tag = el.get("tag", "")
                name = el.get("name") or el.get("text", "")
                if len(name) > 40:
                    name = name[:40] + "..."
                supplemental.append(
                    f"  - {tag}(cursor:pointer) \"{name}\" → ({c.get('x', 0)},{c.get('y', 0)})"
                )

        if supplemental:
            enhanced_tree += "\n\n## 非语义可点击元素（AX 树外）:\n" + "\n".join(supplemental)

        return enhanced_tree

    # ── DOM 可交互元素提取 ──

    async def get_interactive_elements(self, max_count: int = 100) -> list[dict]:
        """提取页面可交互元素列表（含 bounding box 坐标 + 中心点）。

        使用 extract_elements.js 进行全量 DOM 遍历，提取所有可交互元素的：
        - 坐标 + 中心点 center（供 click_xy / fill_xy 直接使用）
        - 完整属性（href, value, type, checked, placeholder, role 等）
        - 可见性过滤 + 去重

        Returns:
            [
                {"index": 0, "tag": "input", "role": "textbox", "name": "搜索",
                 "center": {"x": 500, "y": 115},
                 "bbox": {"x": 300, "y": 100, "width": 400, "height": 30},
                 "placeholder": "...", "href": "", "value": "", ...},
                ...
            ]
        """
        try:
            js = _get_extract_js()
            elements = await self._page.evaluate(js, max_count)
            return elements or []
        except Exception as e:
            logger.warning(f"提取可交互元素失败: {e}")
            return []

    # ── 页面操作 ──

    async def click(self, selector: str, timeout: int = 10000) -> dict[str, Any]:
        """点击元素，selector 使用 aria role+name 格式。"""
        locator = self._resolve_selector(selector)
        try:
            await locator.click(timeout=timeout)
            # 点击后等待更长时间，因为可能触发页面跳转/登录/加载
            await self._wait_stable(timeout=5000)
            return {"success": True, "detail": f"clicked: {selector}"}
        except Exception as e:
            return {"success": False, "detail": f"click failed: {e}"}

    async def click_xy(self, x: int, y: int) -> dict[str, Any]:
        """坐标点击：直接点击页面上指定像素位置，并检测点击是否生效。"""
        try:
            # 点击前记录状态
            url_before = self._page.url
            title_before = await self._page.title()

            # 点击前：检查该坐标位置的元素 + DOM 快照哈希
            clicked_tag = ""
            dom_hash_before = ""
            try:
                info = await self._page.evaluate("""
                    ([x, y]) => {
                        const el = document.elementFromPoint(x, y);
                        const tag = el?.tagName?.toLowerCase() || '';
                        // 增强 DOM 快照：多维信号降低“点击未生效”误判
                        const bodyChildren = document.body?.childElementCount || 0;
                        const activeTag = document.activeElement?.tagName?.toLowerCase() || '';
                        const interactiveCount = document.querySelectorAll(
                            'button,a,input,textarea,select,[role=button],[role=link],[role=dialog],[role=menu]'
                        ).length;
                        // 新增：可见文本长度、标题、弹层数、滚动位置
                        const textLen = (document.body?.innerText || '').length;
                        const title = document.title || '';
                        const overlayCount = document.querySelectorAll(
                            '[role=dialog],[role=alertdialog],[aria-modal="true"],.modal,.popup,.overlay,.drawer'
                        ).length;
                        const scrollY = Math.round(window.scrollY);
                        const hash = `${bodyChildren}|${activeTag}|${interactiveCount}|${textLen}|${title}|${overlayCount}|${scrollY}`;
                        return { tag, hash };
                    }
                """, [x, y])
                clicked_tag = info.get("tag", "")
                dom_hash_before = info.get("hash", "")
            except Exception:
                pass

            await self._page.mouse.click(x, y)

            # 短暂等待页面反应
            await asyncio.sleep(0.5)
            url_after = self._page.url
            title_after = await self._page.title()

            # 检测点击是否生效
            url_changed = url_after != url_before
            title_changed = title_after != title_before

            # DOM 结构变化检测
            dom_changed = False
            if not url_changed and not title_changed and dom_hash_before:
                try:
                    dom_hash_after = await self._page.evaluate("""
                        () => {
                            const bodyChildren = document.body?.childElementCount || 0;
                            const activeTag = document.activeElement?.tagName?.toLowerCase() || '';
                            const interactiveCount = document.querySelectorAll(
                                'button,a,input,textarea,select,[role=button],[role=link],[role=dialog],[role=menu]'
                            ).length;
                            const textLen = (document.body?.innerText || '').length;
                            const title = document.title || '';
                            const overlayCount = document.querySelectorAll(
                                '[role=dialog],[role=alertdialog],[aria-modal="true"],.modal,.popup,.overlay,.drawer'
                            ).length;
                            const scrollY = Math.round(window.scrollY);
                            return `${bodyChildren}|${activeTag}|${interactiveCount}|${textLen}|${title}|${overlayCount}|${scrollY}`;
                        }
                    """)
                    dom_changed = dom_hash_after != dom_hash_before
                except Exception:
                    pass

            detail = f"clicked at ({x}, {y})"
            if clicked_tag:
                detail += f" on <{clicked_tag}>"

            # P0-c: 坐标点空校验——命中空白/根节点或坐标越界时明确提示，引导改用 ref 定位
            miss_hint = ""
            if clicked_tag in ("", "html", "body"):
                miss_hint = "；⚠ 坐标可能点空（未命中可交互元素），建议改用 ref 定位或重新估算坐标"
            elif x < 0 or y < 0 or x > self._viewport_width or y > self._viewport_height:
                miss_hint = f"；⚠ 坐标 ({x},{y}) 超出视口 {self._viewport_width}x{self._viewport_height}，需先滚动或重新估算"

            if url_changed:
                detail += f" → 页面跳转: {url_after[:80]}"
            elif title_changed:
                detail += f" → 标题变化: {title_after[:40]}"
            elif dom_changed:
                detail += " → 页面结构已变化"
            else:
                detail += " (未检测到明显变化；若目标未达成可重试其他坐标/方式，若已达成可继续)"
            detail += miss_hint

            await self._wait_stable(timeout=5000)
            return {"success": True, "detail": detail}
        except Exception as e:
            return {"success": False, "detail": f"click_xy failed: {e}"}

    async def fill(self, selector: str, text: str, timeout: int = 10000) -> dict[str, Any]:
        """在输入框中填写文本。"""
        locator = self._resolve_selector(selector)
        try:
            await locator.fill(text, timeout=timeout)
            return {"success": True, "detail": f"filled '{selector}' with '{text}'"}
        except Exception as e:
            return {"success": False, "detail": f"fill failed: {e}"}

    async def fill_xy(self, x: int, y: int, text: str) -> dict[str, Any]:
        """坐标填写：先点击定位并清空已有内容，再输入文本。

        B6: 与 browser_fill"先清空再输入"语义对齐。用 triple-click 全选
        已有内容，再 type 覆盖，避免在已有文本后追加。
        """
        try:
            # triple-click 全选输入框已有内容
            await self._page.mouse.click(x, y, click_count=3)
            await asyncio.sleep(0.1)
            # 删除选中内容（兜底：部分控件 triple-click 不选中时用 Ctrl+A）
            await self._page.keyboard.press("Delete")
            await asyncio.sleep(0.1)
            await self._page.keyboard.type(text, delay=50)
            return {"success": True, "detail": f"filled at ({x}, {y}) with '{text}'"}
        except Exception as e:
            return {"success": False, "detail": f"fill_xy failed: {e}"}

    async def click_by_ref(self, ref: str, timeout: int = 10000) -> dict[str, Any]:
        """通过 aria ref 点击元素。

        使用 Playwright locator(internal:ref=eN) 定位，原生支持：
        - auto-wait（等待元素可见 + 可点击）
        - auto-scroll（自动滚动到元素可见位置）
        - 重试机制（timeout 内自动重试）
        相比 mouse.click(x,y) 大幅提升成功率。
        """
        try:
            locator = self._page.locator(f"internal:ref={ref}")
            await locator.click(timeout=timeout)
            await self._wait_stable(timeout=5000)
            return {"success": True, "detail": f"clicked ref={ref}"}
        except Exception as e:
            return {"success": False, "detail": f"click_by_ref failed: {e}"}

    async def fill_by_ref(self, ref: str, text: str, timeout: int = 10000) -> dict[str, Any]:
        """通过 aria ref 填写输入框。

        使用 Playwright locator(internal:ref=eN) 定位，原生 auto-wait。
        """
        try:
            locator = self._page.locator(f"internal:ref={ref}")
            await locator.fill(text, timeout=timeout)
            return {"success": True, "detail": f"filled ref={ref} with '{text}'"}
        except Exception as e:
            return {"success": False, "detail": f"fill_by_ref failed: {e}"}

    async def press_key(self, key: str) -> dict[str, Any]:
        """按下键盘按键。"""
        try:
            await self._page.keyboard.press(key)
            # 按键后等待更长时间，Enter 可能触发提交/跳转
            await self._wait_stable(timeout=5000)
            return {"success": True, "detail": f"pressed: {key}"}
        except Exception as e:
            return {"success": False, "detail": f"press failed: {e}"}

    async def _get_scroll_snapshot(self) -> dict[str, Any]:
        """Bug-29: 提取的公共滚动快照方法，获取主页面和可滚动容器的状态。"""
        return await self._page.evaluate("""
            () => {
                const main = {
                    scrollX: window.scrollX,
                    scrollY: window.scrollY,
                    scrollHeight: document.documentElement.scrollHeight,
                    viewportHeight: window.innerHeight
                };
                const containers = [];
                const all = document.querySelectorAll('*');
                for (const el of all) {
                    if (el.scrollHeight > el.clientHeight + 20) {
                        const style = window.getComputedStyle(el);
                        const ov = style.overflow + style.overflowY;
                        if (ov.includes('auto') || ov.includes('scroll')) {
                            const rect = el.getBoundingClientRect();
                            if (rect.width > 100 && rect.height > 100) {
                                containers.push({
                                    scrollTop: el.scrollTop,
                                    scrollHeight: el.scrollHeight,
                                    clientHeight: el.clientHeight,
                                    childCount: el.childElementCount,
                                    centerX: Math.round(rect.x + rect.width / 2),
                                    centerY: Math.round(rect.y + rect.height / 2),
                                    area: rect.width * rect.height
                                });
                            }
                        }
                    }
                }
                containers.sort((a, b) => b.area - a.area);
                return { main, containers: containers.slice(0, 3) };
            }
        """)

    async def scroll(self, direction: str = "down", amount: int = 300) -> dict[str, Any]:
        """滚动页面。direction: up/down/left/right。
    
        智能滚动策略：
        1. 先尝试在视口中心发送 wheel 事件（命中内嵌滚动容器）
        2. 如果主页面和内嵌容器都没滚动，则用 JS 直接滚动最大可滚动容器
        3. 如果仍然无效，用键盘 PageDown/PageUp 作为最终 fallback
        """
        dx, dy = 0, 0
        if direction == "down":
            dy = amount
        elif direction == "up":
            dy = -amount
        elif direction == "right":
            dx = amount
        elif direction == "left":
            dx = -amount
        try:
            # Bug-29: 提取公共快照方法，避免代码重复
            snapshot_before = await self._get_scroll_snapshot()
    
            main_before = snapshot_before["main"]
            containers_before = snapshot_before.get("containers", [])
    
            # 策略 1: 将鼠标移到视口中心（或最大滚动容器中心）然后 wheel
            # B7: 移除死代码（此前 target_x 先按 viewportHeight 计算后立即被覆盖）
            target_x = self._viewport_width // 2
            target_y = main_before["viewportHeight"] // 2
            if containers_before:
                # 使用最大容器的中心点
                target_x = containers_before[0]["centerX"]
                target_y = containers_before[0]["centerY"]
    
            await self._page.mouse.move(target_x, target_y)
            await self._page.mouse.wheel(dx, dy)
    
            # 等待页面稳定
            await asyncio.sleep(0.8)
            await self._wait_stable(timeout=3000)
    
            # Bug-29: 使用公共快照方法
            snapshot_after = await self._get_scroll_snapshot()
    
            main_after = snapshot_after["main"]
            containers_after = snapshot_after.get("containers", [])
    
            # 判断滚动是否生效
            main_scrolled = abs(main_after["scrollY"] - main_before["scrollY"]) >= 10
            inner_scrolled = False
            if containers_before and containers_after:
                for i, cb in enumerate(containers_before):
                    if i < len(containers_after):
                        ca = containers_after[i]
                        if abs(ca["scrollTop"] - cb["scrollTop"]) >= 10:
                            inner_scrolled = True
                            break
    
            if main_scrolled:
                detail = f"scrolled {direction} {amount}px (Y: {main_before['scrollY']}→{main_after['scrollY']})"
                return {"success": True, "detail": detail}
    
            if inner_scrolled:
                detail = f"scrolled {direction} {amount}px (内嵌容器滚动生效)"
                return {"success": True, "detail": detail}
    
            # 策略 2: wheel 未命中→JS 直接滚动最大容器
            if containers_before:
                js_scrolled = await self._page.evaluate(f"""
                    (amount) => {{
                        const all = document.querySelectorAll('*');
                        let target = null;
                        let maxArea = 0;
                        for (const el of all) {{
                            if (el.scrollHeight > el.clientHeight + 20) {{
                                const style = window.getComputedStyle(el);
                                const ov = style.overflow + style.overflowY;
                                if (ov.includes('auto') || ov.includes('scroll')) {{
                                    const rect = el.getBoundingClientRect();
                                    const area = rect.width * rect.height;
                                    if (area > maxArea && rect.width > 100 && rect.height > 100) {{
                                        maxArea = area;
                                        target = el;
                                    }}
                                }}
                            }}
                        }}
                        if (target) {{
                            const before = target.scrollTop;
                            target.scrollTop += amount;
                            return {{ success: target.scrollTop !== before, scrollTop: target.scrollTop }};
                        }}
                        return {{ success: false }};
                    }}
                """, dy)
                if js_scrolled and js_scrolled.get("success"):
                    await asyncio.sleep(0.5)
                    detail = f"scrolled {direction} {amount}px (JS直接滚动内嵌容器)"
                    return {"success": True, "detail": detail}
    
            # 策略 3: 键盘 fallback
            key = "PageDown" if direction == "down" else "PageUp" if direction == "up" else None
            if key:
                await self._page.keyboard.press(key)
                await asyncio.sleep(0.5)
                final_y = await self._page.evaluate("() => window.scrollY")
                if abs(final_y - main_before["scrollY"]) >= 10:
                    detail = f"scrolled {direction} via {key} (Y: {main_before['scrollY']}→{final_y})"
                    return {"success": True, "detail": detail}
    
            # 全部失败
            return {
                "success": False,
                "detail": (
                    f"scroll {direction} {amount}px 未生效。"
                    f"页面高度={main_before['scrollHeight']}px, 视口={main_before['viewportHeight']}px。"
                    f"已尝试: wheel+JS+键盘均无效。"
                    f"可能页面无法滚动，请直接操作可见元素。"
                )
            }
        except Exception as e:
            return {"success": False, "detail": f"scroll failed: {e}"}

    async def scroll_to_ref(self, ref: str) -> dict[str, Any]:
        """滚动到指定 ref 元素可见位置。

        使用 Playwright locator.scroll_into_view_if_needed() 替代手动滚动，
        自动处理嵌套滚动容器和视口计算。
        """
        try:
            locator = self._page.locator(f"internal:ref={ref}")
            await locator.scroll_into_view_if_needed(timeout=5000)
            await asyncio.sleep(0.3)
            return {"success": True, "detail": f"scrolled to ref={ref}"}
        except Exception as e:
            return {"success": False, "detail": f"scroll_to_ref failed: {e}"}

    # ── Screencast (CDP) ──

    async def start_screencast(self, on_frame: OnFrame) -> None:
        """启动 CDP Screencast，每帧触发 on_frame 回调。"""
        if self._screencast_active:
            return
        self._on_frame = on_frame
        self._last_frame_time = time.time()
        await self._start_cdp_screencast()
        # 启动健康监控任务
        self._health_task = asyncio.ensure_future(self._screencast_health_monitor())

    async def _start_cdp_screencast(self) -> None:
        """内部：创建 CDP 会话并启动 screencast。"""
        try:
            if self._cdp_session:
                try:
                    await self._cdp_session.detach()
                except Exception:
                    pass
            self._cdp_session = await self._page.context.new_cdp_session(self._page)

            fps = int(os.getenv("BROWSER_SCREENCAST_FPS", "5"))
            quality = int(os.getenv("BROWSER_SCREENCAST_QUALITY", "80"))

            self._cdp_session.on("Page.screencastFrame", self._handle_screencast_frame)
            await self._cdp_session.send("Page.startScreencast", {
                "format": "jpeg",
                "quality": quality,
                "maxWidth": self._viewport_width,
                "maxHeight": self._viewport_height,
                "everyNthFrame": max(1, 60 // fps),
            })
            self._screencast_active = True
            logger.info(f"Screencast 启动 (fps≈{fps}, quality={quality})")
        except Exception as e:
            logger.warning(f"启动 screencast 失败: {e}")
            self._screencast_active = False

    async def _screencast_health_monitor(self) -> None:
        """监控 screencast 帧推送健康状态，超时无帧自动重启。"""
        stale_threshold = 10  # 超过 10 秒无帧视为中断
        check_interval = 5   # 每 5 秒检查一次
        max_retries = 3
        retries = 0

        try:
            while not self._closed and self._on_frame:
                await asyncio.sleep(check_interval)
                if self._closed or not self._on_frame:
                    break

                elapsed = time.time() - self._last_frame_time
                if elapsed > stale_threshold and self._screencast_active:
                    retries += 1
                    if retries > max_retries:
                        logger.warning("Screencast 多次重启失败，停止监控")
                        break
                    logger.warning(
                        f"Screencast 已 {elapsed:.0f}s 无帧，尝试重启 ({retries}/{max_retries})"
                    )
                    self._screencast_active = False
                    await self._start_cdp_screencast()
                elif elapsed <= stale_threshold:
                    retries = 0  # 恢复正常，重置计数
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug(f"Screencast 健康监控异常退出: {e}")

    async def _handle_screencast_frame(self, params: dict) -> None:
        """处理 CDP 推送的 screencast 帧。"""
        if not self._screencast_active or not self._on_frame:
            return
        self._last_frame_time = time.time()
        # ACK 帧以继续接收
        if self._cdp_session:
            try:
                await self._cdp_session.send(
                    "Page.screencastFrameAck",
                    {"sessionId": params.get("sessionId", 0)},
                )
            except Exception:
                pass

        metadata = params.get("metadata", {})
        frame_data = {
            "data": params.get("data", ""),
            "width": metadata.get("deviceWidth", self._viewport_width),
            "height": metadata.get("deviceHeight", self._viewport_height),
            "timestamp": time.time(),
        }
        try:
            result = self._on_frame(frame_data)
            if asyncio.iscoroutine(result):
                await result
        except Exception as e:
            logger.debug(f"screencast 帧回调异常: {e}")

    async def stop_screencast(self) -> None:
        """停止 CDP Screencast。"""
        if not self._screencast_active:
            # 即使 screencast 未激活，也取消健康监控
            if self._health_task and not self._health_task.done():
                self._health_task.cancel()
                self._health_task = None
            return
        self._screencast_active = False
        # 取消健康监控任务
        if self._health_task and not self._health_task.done():
            self._health_task.cancel()
            self._health_task = None
        if self._cdp_session:
            try:
                await self._cdp_session.send("Page.stopScreencast")
                await self._cdp_session.detach()
            except Exception:
                pass
            self._cdp_session = None
        self._on_frame = None
        logger.info("Screencast 已停止")

    # ── 截图 ──

    async def screenshot(self) -> str:
        """截取页面截图，返回 base64 编码的 JPEG。"""
        data = await self._page.screenshot(type="jpeg", quality=90)
        return base64.b64encode(data).decode("ascii")

    async def screenshot_for_vision(self) -> str:
        """高质量截图，专供 vision 模型分析。PNG 格式，保留全部细节。"""
        data = await self._page.screenshot(type="png", full_page=False)
        return base64.b64encode(data).decode("ascii")

    async def screenshot_with_marks(self, max_count: int = 50) -> dict[str, Any]:
        """Set-of-Marks：提取视口内可交互元素 → 注入编号 overlay → 截图 → 移除 overlay。

        Returns:
            {
              "screenshot": str,  # 带编号标注的 PNG base64
              "marks": [          # 编号 → 元素映射
                {"mark": 1, "center": {x,y}, "bbox": {...},
                 "selector": str, "role": str, "name": str, "text": str, "ref": str},
                ...
              ]
            }
        """
        vw, vh = self._viewport_width, self._viewport_height
        elements = await self.get_interactive_elements(max_count)

        marks: list[dict[str, Any]] = []
        mark_no = 0
        for el in elements:
            c = el.get("center", {})
            cx, cy = c.get("x"), c.get("y")
            if cx is None or cy is None:
                continue
            # 仅标注中心点在视口内的元素
            if cx < 0 or cy < 0 or cx > vw or cy > vh:
                continue
            mark_no += 1
            marks.append({
                "mark": mark_no,
                "center": {"x": cx, "y": cy},
                "bbox": el.get("bbox", {}),
                "selector": el.get("selector", ""),
                "role": el.get("role", ""),
                "name": el.get("name", ""),
                "text": el.get("text", ""),
                "ref": "",
            })

        # 绑定真实 aria ref：extract_elements.js 无 ref 概念，ref 仅来自 AI 快照。
        # 拉取 aria_snapshot(mode="ai", boxes=True) 解析 [ref=eN]+[box]，
        # 按空间 IoU / 中心互含把真实 ref 匹配到各 mark，使 SoM 能走 ref 精确定位。
        try:
            ai_snapshot = await self.get_aria_snapshot_ai()
            ref_boxes = self._parse_ref_boxes(ai_snapshot)
            if ref_boxes:
                self._bind_refs_to_marks(marks, ref_boxes)
        except Exception as e:
            logger.warning(f"绑定 mark ref 失败（回退坐标定位）: {e}")

        js = _get_mark_overlay_js()
        overlay_marks = [{"mark": m["mark"], "bbox": m["bbox"]} for m in marks]
        injected = False
        try:
            await self._page.evaluate(js, {"action": "draw", "marks": overlay_marks})
            injected = True
        except Exception as e:
            logger.warning(f"注入 SoM overlay 失败: {e}")

        try:
            shot = await self.screenshot_for_vision()
        finally:
            if injected:
                try:
                    await self._page.evaluate(js, {"action": "clear"})
                except Exception:
                    pass

        return {"screenshot": shot, "marks": marks}

    @staticmethod
    def _parse_ref_boxes(snapshot: str) -> list[dict[str, Any]]:
        """从 AI 快照文本解析同行共存的 [ref=eN] + [box=x,y,w,h]。

        返回 [{"ref": "e3", "x": .., "y": .., "w": .., "h": ..}, ...]，
        供 marks 空间匹配使用。box 与 extract_elements.js 的 bbox 同为
        device_scale_factor=1 下的视口 CSS 逻辑像素，坐标系一致。
        """
        out: list[dict[str, Any]] = []
        for line in snapshot.split("\n"):
            ref_m = re.search(r'\[ref=([^\]]+)\]', line)
            box_m = re.search(r'\[box=(\d+),(\d+),(\d+),(\d+)\]', line)
            if ref_m and box_m:
                x, y, w, h = map(int, box_m.groups())
                out.append({"ref": ref_m.group(1), "x": x, "y": y, "w": w, "h": h})
        return out

    @staticmethod
    def _iou(ax: float, ay: float, aw: float, ah: float,
             bx: float, by: float, bw: float, bh: float) -> float:
        """两个矩形的交并比 (IoU)。"""
        ix1, iy1 = max(ax, bx), max(ay, by)
        ix2, iy2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
        iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
        inter = iw * ih
        if inter <= 0:
            return 0.0
        union = aw * ah + bw * bh - inter
        return inter / union if union > 0 else 0.0

    def _bind_refs_to_marks(
        self,
        marks: list[dict[str, Any]],
        ref_boxes: list[dict[str, Any]],
    ) -> None:
        """将 AI 快照的 ref 按空间位置绑定到各 mark（就地修改 marks）。

        匹配策略：优先取 IoU 最大且 >= 0.5 的 ref；若无，则回退到
        “ref box 覆盖 mark 中心”的最小面积 box（最具体的可交互元素）。
        """
        for m in marks:
            bb = m.get("bbox") or {}
            mx, my = bb.get("x", 0), bb.get("y", 0)
            mw, mh = bb.get("width", 0), bb.get("height", 0)
            if mw <= 0 or mh <= 0:
                continue
            mcx, mcy = mx + mw / 2, my + mh / 2
            best_ref = ""
            best_iou = 0.0
            contain_ref = ""
            contain_area: float | None = None
            for rb in ref_boxes:
                rx, ry, rw, rh = rb["x"], rb["y"], rb["w"], rb["h"]
                iou = self._iou(mx, my, mw, mh, rx, ry, rw, rh)
                if iou > best_iou:
                    best_iou = iou
                    best_ref = rb["ref"]
                # 中心互含：ref box 覆盖 mark 中心时，取最小面积者（最精确）
                if rx <= mcx <= rx + rw and ry <= mcy <= ry + rh:
                    area = rw * rh
                    if contain_area is None or area < contain_area:
                        contain_area = area
                        contain_ref = rb["ref"]
            if best_iou >= 0.5:
                m["ref"] = best_ref
            elif contain_ref:
                m["ref"] = contain_ref

    # ── 关闭 ──

    async def close(self) -> None:
        """关闭会话：停止 screencast，关闭页面。

        持久化模式下不关闭 context，以保留 Cookie/登录信息。
        """
        if self._closed:
            return
        self._closed = True
        await self.stop_screencast()
        if not self._persistent:
            try:
                await self._context.close()
            except Exception:
                pass
        logger.info(f"会话 {self.id} 已关闭 (persistent={self._persistent})")

    def _handle_page_close(self, page: Page) -> None:
        """页面被关闭时的回调。

        B9: 若关闭的是当前活动页且仍有其他打开的标签，则切换到其他标签
        而非关闭整个会话；后台标签关闭仅记录。仅当无任何存活页面时才关闭会话。
        """
        if self._closed:
            return
        # 后台标签关闭：不影响当前活动页
        if page is not self._page:
            logger.info("后台标签页已关闭")
            return
        # 当前活动页关闭：查找其他仍打开的标签
        try:
            alive_pages = [p for p in self._context.pages if not p.is_closed()]
        except Exception:
            alive_pages = []
        if alive_pages:
            logger.info(f"活动标签关闭，切换到其他标签 (剩余 {len(alive_pages)})")
            try:
                asyncio.ensure_future(self._switch_to_page(alive_pages[-1]))
            except Exception as e:
                logger.debug(f"切换到其他标签失败: {e}")
            return
        # 无其他标签：会话关闭
        self._closed = True
        self._screencast_active = False
        logger.warning(f"会话 {self.id} 的页面被外部关闭")
        if self._on_close:
            try:
                self._on_close()
            except Exception as e:
                logger.debug(f"on_close 回调异常: {e}")

    def _handle_new_page(self, page: Page) -> None:
        """B9: 新标签页打开时的回调，自动切为活动 page 并重启 screencast。"""
        if self._closed:
            return
        logger.info("检测到新标签页，准备切换为活动页")
        # 为新页面注册关闭监听
        try:
            page.on("close", self._handle_page_close)
        except Exception:
            pass
        # B10: 为新页面注册 dialog / download 处理器
        self._setup_page_handlers(page)
        try:
            asyncio.ensure_future(self._switch_to_page(page))
        except Exception as e:
            logger.debug(f"切换新标签页失败: {e}")

    def _setup_page_handlers(self, page: Page) -> None:
        """B10: 为页面注册 dialog / download / console 处理器。"""
        try:
            page.on("dialog", self._handle_dialog)
        except Exception:
            pass
        try:
            page.on("download", self._handle_download)
        except Exception:
            pass
        # 控制台日志监听
        try:
            page.on("console", self._handle_console_message)
        except Exception:
            pass

    def _handle_console_message(self, msg: Any) -> None:
        """收集页面 console 输出到缓冲区。"""
        try:
            entry = {
                "level": msg.type,  # log / warning / error / info / debug
                "text": msg.text,
                "url": msg.location.get("url", "") if hasattr(msg, "location") and msg.location else "",
                "ts": time.time(),
            }
            self._console_logs.append(entry)
            # 超过上限丢弃最早的
            if len(self._console_logs) > self._console_max:
                self._console_logs = self._console_logs[-self._console_max:]
        except Exception:
            pass

    def get_console_logs(self, clear: bool = False, level: str | None = None) -> list[dict[str, Any]]:
        """返回缓冲的控制台日志。

        Args:
            clear: 返回后是否清空缓冲区
            level: 按级别过滤 (log/warning/error/info/debug)，None 返回全部

        Returns:
            [{"level": str, "text": str, "url": str, "ts": float}, ...]
        """
        if level:
            logs = [e for e in self._console_logs if e.get("level") == level]
        else:
            logs = list(self._console_logs)
        if clear:
            self._console_logs.clear()
        return logs

    def _handle_dialog(self, dialog: Any) -> None:
        """B10: 自动处理 alert/confirm/prompt，避免阻塞页面。

        行为可通过 BROWSER_DIALOG_ACTION 配置（accept/dismiss，默认 accept）。
        """
        action = os.getenv("BROWSER_DIALOG_ACTION", "accept").lower()

        async def _resolve() -> None:
            try:
                if action == "dismiss":
                    await dialog.dismiss()
                else:
                    await dialog.accept()
            except Exception:
                pass

        try:
            asyncio.ensure_future(_resolve())
        except Exception:
            pass
        try:
            events.publish({
                "type": "browser_dialog",
                "dialog_type": getattr(dialog, "type", ""),
                "message": getattr(dialog, "message", ""),
                "action": action,
            })
        except Exception:
            pass

    def _handle_download(self, download: Any) -> None:
        """B10: 自动保存下载文件到 recordings/download 目录并回传事件。"""

        async def _save() -> None:
            try:
                from ..config.config import get_recordings_dir
                dl_dir = Path(get_recordings_dir()) / "download"
                dl_dir.mkdir(parents=True, exist_ok=True)
                suggested = getattr(download, "suggested_filename", "") or f"download-{int(time.time())}"
                target = dl_dir / suggested
                await download.save_as(str(target))
                events.publish({
                    "type": "browser_download",
                    "filename": suggested,
                    "path": str(target),
                    "url": getattr(download, "url", ""),
                })
                logger.info(f"下载已保存: {target}")
            except Exception as e:
                logger.warning(f"保存下载失败: {e}")

        try:
            asyncio.ensure_future(_save())
        except Exception:
            pass

    async def _switch_to_page(self, page: Page) -> None:
        """B9: 将活动 page 切换到指定标签，并在新页面重启 screencast。"""
        if self._closed or page.is_closed():
            return
        try:
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            await page.bring_to_front()
        except Exception:
            pass
        on_frame = self._on_frame
        # 停止旧页面 screencast（保留 on_frame 回调与健康监控）
        if self._screencast_active:
            self._screencast_active = False
            if self._cdp_session:
                try:
                    await self._cdp_session.send("Page.stopScreencast")
                    await self._cdp_session.detach()
                except Exception:
                    pass
                self._cdp_session = None
        self._page = page
        # 在新页面重启 screencast
        if on_frame:
            self._on_frame = on_frame
            self._last_frame_time = time.time()
            await self._start_cdp_screencast()
        logger.info(f"已切换活动标签页: {page.url}")

    async def list_tabs(self) -> list[dict[str, Any]]:
        """B9: 列出当前 context 下所有打开的标签页。"""
        tabs: list[dict[str, Any]] = []
        try:
            for idx, p in enumerate(self._context.pages):
                if p.is_closed():
                    continue
                try:
                    title = await p.title()
                except Exception:
                    title = ""
                tabs.append({
                    "index": idx,
                    "url": p.url,
                    "title": title,
                    "active": p is self._page,
                })
        except Exception as e:
            logger.debug(f"列出标签页失败: {e}")
        return tabs

    async def switch_tab(self, index: int) -> dict[str, Any]:
        """B9: 按索引切换活动标签页。"""
        try:
            pages = [p for p in self._context.pages if not p.is_closed()]
            if index < 0 or index >= len(pages):
                return {"success": False, "detail": f"标签索引 {index} 越界 (共 {len(pages)} 个)"}
            await self._switch_to_page(pages[index])
            return {"success": True, "detail": f"已切换到标签 {index}: {self._page.url}"}
        except Exception as e:
            return {"success": False, "detail": f"switch_tab failed: {e}"}

    def is_alive(self) -> bool:
        """检查会话是否仍然有效（未关闭且页面可用）。"""
        if self._closed:
            return False
        try:
            return not self._page.is_closed()
        except Exception:
            return False

    # ── 内部工具 ──

    def _resolve_selector(self, selector: str):
        """将 aria selector 转为 Playwright locator。

        支持格式：
        - role[name=xxx]  -> get_by_role(role, name=xxx)
        - role[name=xxx][nth=N]  -> get_by_role(...).nth(N-1)
        - 直接 CSS 选择器（以 . # [ 开头）
        """
        import re

        # 如果是 CSS 选择器直接使用
        if selector.startswith((".", "#", "[")):
            return self._page.locator(selector)

        # 解析 aria selector: role[name=xxx][nth=N]
        match = re.match(
            r"^(\w+)(?:\[name=([^\]]*)\])?(?:\[nth=(\d+)\])?$",
            selector.strip(),
        )
        if not match:
            # fallback: 用 text 定位
            return self._page.get_by_text(selector)

        role = match.group(1)
        name = match.group(2)
        nth = match.group(3)

        locator = self._page.get_by_role(role, name=name if name else None)
        if nth:
            locator = locator.nth(int(nth) - 1)
        return locator

    async def _wait_stable(self, timeout: int = 3000) -> None:
        """等待页面稳定（DOM 就绪 + 网络空闲 + DOM 变更静默）。

        默认 3 秒，click/press_key 可传更长超时（5 秒）以等待页面跳转。
        智能等待：用 domcontentloaded + networkidle + DOM 变更静默窗口
        替代固定 sleep，既不过早也不过久。
        """
        # 1. DOM 内容加载
        try:
            await self._page.wait_for_load_state("domcontentloaded", timeout=timeout)
        except Exception:
            pass
        # 2. 网络空闲
        try:
            await self._page.wait_for_load_state("networkidle", timeout=timeout)
        except Exception:
            pass
        # 3. DOM 变更静默窗口（替代固定 sleep）
        await self._wait_dom_quiet(quiet_ms=300, timeout_ms=min(timeout, 2000))

    async def _wait_dom_quiet(self, quiet_ms: int = 300, timeout_ms: int = 2000) -> None:
        """等待 DOM 在 quiet_ms 内无变更（MutationObserver 静默窗口），最多等 timeout_ms。

        相比固定 sleep，页面快时提前返回、慢时多等，提升稳定性与速度。
        """
        try:
            await self._page.evaluate(
                """
                ([quietMs, timeoutMs]) => new Promise((resolve) => {
                    const root = document.documentElement || document.body;
                    if (!root) { resolve(true); return; }
                    let timer = null;
                    let obs = null;
                    const done = () => {
                        try { if (obs) obs.disconnect(); } catch (e) {}
                        if (timer) clearTimeout(timer);
                        resolve(true);
                    };
                    obs = new MutationObserver(() => {
                        if (timer) clearTimeout(timer);
                        timer = setTimeout(done, quietMs);
                    });
                    obs.observe(root, {
                        childList: true, subtree: true,
                        attributes: true, characterData: true
                    });
                    timer = setTimeout(done, quietMs);
                    setTimeout(done, timeoutMs);
                })
                """,
                [quiet_ms, timeout_ms],
            )
        except Exception:
            await asyncio.sleep(0.2)

    def filter_snapshot_by_viewport(self, snapshot: str, margin: int = 100) -> str:
        """过滤 ariaSnapshot，只保留视口内（含 margin 缓冲）的元素。

        解析 [box=x,y,w,h] 坐标，将视口外的节点折叠为 "... (viewport外)"，
        保留其父节点结构以维持树的完整性。大幅减少 LLM token 消耗。
        """
        vh = self._viewport_height
        vw = self._viewport_width
        lines = snapshot.split("\n")
        result: list[str] = []
        skip_depth = -1  # 跳过模式：被折叠节点的缩进深度

        for line in lines:
            # 解析缩进深度（空格数）
            stripped = line.lstrip()
            if not stripped:
                result.append(line)
                continue
            depth = len(line) - len(stripped)

            # 如果在跳过模式中，检查是否已退出被折叠的子树
            if skip_depth >= 0:
                if depth > skip_depth:
                    continue  # 仍在被折叠的子树内，跳过
                else:
                    skip_depth = -1  # 已退出子树，恢复正常

            # 提取 [box=x,y,w,h]
            box_match = re.search(r'\[box=(\d+),(\d+),(\d+),(\d+)\]', line)
            if box_match:
                _x, y, _w, h = map(int, box_match.groups())
                # 视口外检测（含 margin 缓冲，检查水平和垂直方向）
                if y + h < -margin or y > vh + margin or _x + _w < -margin or _x > vw + margin:
                    indent = line[:depth]
                    # B11: 保留节点的 ref + role/name 摘要，使 LLM 仍可 scroll_to_ref 定位视口外元素
                    ref_match = re.search(r'\[ref=([^\]]+)\]', line)
                    role_match = re.match(
                        r'^\s*-\s*([a-z]+(?:\s[a-z]+)*)(?:\s+"((?:[^"\\]|\\.)*)")?',
                        line,
                    )
                    role = role_match.group(1) if role_match else ""
                    name = (role_match.group(2) if role_match and role_match.group(2) else "")
                    summary = f"{indent}- {role}" if role else f"{indent}-"
                    if name:
                        summary += f' "{name}"'
                    if ref_match:
                        summary += f" [ref={ref_match.group(1)}]"
                    summary += " (viewport外)"
                    result.append(summary)
                    skip_depth = depth
                    continue

            result.append(line)

        return "\n".join(result)

    async def _build_state(self) -> dict[str, Any]:
        """构建当前页面状态摘要。"""
        return {
            "url": self._page.url,
            "title": await self._page.title(),
        }
