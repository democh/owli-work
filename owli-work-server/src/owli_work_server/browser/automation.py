"""基于 AriaSnapshot 的 LLM 自动化操作引擎。

提供统一的页面状态获取和操作执行接口，供 browser_* 工具调用。
每次操作前后自动获取 ariaSnapshot 用于 LLM 决策。
支持操作间随机延迟，模拟人类行为降低被反爬检测的风险。
"""
from __future__ import annotations

import asyncio
import difflib
import logging
import os
import random
import time
from typing import Any

from .session import BrowserSession
from .recorder import OperationRecorder, RecordedAction

logger = logging.getLogger(__name__)

# AriaSnapshot 最大返回长度（防止超长 aria tree 撑爆上下文）
_MAX_SNAPSHOT_LEN = 4000


class BrowserAutomation:
    """基于 ariaSnapshot 的 LLM 自动化操作引擎。

    封装 BrowserSession 的底层操作，提供：
    - 统一的页面状态获取（url + title + aria_snapshot）
    - 操作执行 + 自动录制
    - 结果结构化返回（供 LLM 消费）
    """

    def __init__(self, session: BrowserSession, recorder: OperationRecorder | None = None) -> None:
        self._session = session
        self._recorder = recorder
        # 运行时读取环境变量，Settings 修改后下次打开浏览器即生效
        self._delay_min = float(os.getenv("BROWSER_ACTION_DELAY_MIN", "0.3"))
        self._delay_max = float(os.getenv("BROWSER_ACTION_DELAY_MAX", "1.2"))
        self._multimodal = os.getenv("BROWSER_MULTIMODAL", "false").lower() in ("1", "true", "yes")
        # 增量快照缓存：记录上次完整快照和 URL，用于 delta 计算
        self._last_snapshot: str = ""
        self._last_url: str = ""

    @property
    def multimodal(self) -> bool:
        """是否启用多模态模式（附带截图供 vision 模型分析）。"""
        return self._multimodal

    @property
    def session(self) -> BrowserSession:
        return self._session

    async def get_optimized_aria(self, use_delta: bool = True) -> str:
        """获取优化后的 aria 快照（depth + 视口过滤 + 增量 delta）。

        供 get_page_state() 和 vision_agent 共享调用，
        确保 delta 缓存逻辑一致。

        Args:
            use_delta: 是否启用增量 delta。
                B2: vision_agent 需要全量含 ref/box 的快照才能定位未变化元素，
                故传 False 禁用 delta；tools 的文本模式可用 delta 节省 token。

        优化顺序：
        1. 获取 AI 快照（含 ref + box），应用 depth 层级限制
        2. 视口过滤（在完整快照上操作，折叠视口外元素）
        3. 增量 delta（与缓存的完整快照比较，只发送变化部分）
        4. 缓存完整快照（不是 delta）
        """
        url = await self._session.get_url()
        url_changed = url != self._last_url
        self._last_url = url

        # 1. 获取 AI 快照（含 depth 层级限制）
        depth_raw = os.getenv("BROWSER_SNAPSHOT_DEPTH", "0")
        depth = int(depth_raw) if depth_raw and int(depth_raw) > 0 else None
        full_aria = await self._session.get_aria_snapshot_ai(depth=depth)

        if self._is_aria_empty(full_aria):
            return ""

        # 2. 视口过滤（在完整快照上操作）
        if "[box=" in full_aria:
            full_aria = self._session.filter_snapshot_by_viewport(full_aria)

        # 3. 增量 delta：URL 未变且已有缓存时，只发送变化部分
        display_aria = full_aria
        if use_delta and not url_changed and self._last_snapshot:
            delta = self._compute_delta(self._last_snapshot, full_aria)
            if delta != "(页面无变化)":
                display_aria = delta

        # 4. 缓存完整快照（不是 delta！）
        self._last_snapshot = full_aria

        return display_aria

    async def get_page_state(self) -> dict[str, Any]:
        """获取当前页面状态：URL + 标题 + AriaSnapshot（AI 模式 + 增量快照）。

        优化策略：
        1. get_optimized_aria() 获取含 [ref] + [box] 的 AI 快照（含 delta + 视口过滤 + depth）
        2. ariaSnapshot 为空时 fallback 到页面文本 + 截图
        3. 多模态模式下始终附带截图
        """
        url = await self._session.get_url()
        title = await self._session.get_title()
        aria = await self.get_optimized_aria()

        result: dict[str, Any] = {"success": True, "url": url, "title": title}

        # ariaSnapshot 为空时 fallback
        if self._is_aria_empty(aria):
            logger.info("get_page_state: ariaSnapshot 为空，启用 fallback")
            page_text = await self._session.get_page_text()
            try:
                screenshot = await self._session.screenshot()
                result["screenshot"] = screenshot
            except Exception:
                pass
            aria = f"[ariaSnapshot 不可用，以下为页面可见文本]\n{page_text}"
        elif self._multimodal:
            # 多模态模式：即使 ariaSnapshot 正常也附带截图
            try:
                result["screenshot"] = await self._session.screenshot()
            except Exception:
                pass

        if len(aria) > _MAX_SNAPSHOT_LEN:
            aria = aria[:_MAX_SNAPSHOT_LEN] + "\n... (truncated)"
        result["aria_snapshot"] = aria
        return result

    def _compute_delta(self, old: str, new: str) -> str:
        """计算两次快照的差异，返回变化部分。

        使用 difflib.SequenceMatcher 进行行级 diff，
        支持行数不同（增删行）的场景。
        对每个变化区域，向上回溯到分支根节点，
        收集从根节点开始的整个子树。
        """
        if old == new:
            return "(页面无变化)"

        old_lines = old.split("\n")
        new_lines = new.split("\n")

        sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)

        # 收集变化区域（new_lines 坐标）
        changed_regions: list[tuple[int, int]] = []
        for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            changed_regions.append((j1, j2))

        if not changed_regions:
            return new

        # 对每个变化区域，找到分支根节点并收集子树
        result_blocks: list[str] = []
        seen_lines: set[int] = set()

        for j1, j2 in changed_regions:
            region = new_lines[j1:j2]
            non_empty = [l for l in region if l.strip()]
            if not non_empty:
                continue

            # 找到区域内最小缩进（分支根）
            min_indent = min(len(l) - len(l.lstrip()) for l in non_empty)

            # 找到根行：区域内第一个 min_indent 行
            root_j = j1
            for k in range(j1, j2):
                if new_lines[k].strip() and len(new_lines[k]) - len(new_lines[k].lstrip()) == min_indent:
                    root_j = k
                    break

            # 收集从根到下一个同级或更浅缩进的行（完整子树）
            end_j = len(new_lines)
            for k in range(root_j + 1, len(new_lines)):
                line = new_lines[k]
                if line.strip():
                    indent = len(line) - len(line.lstrip())
                    if indent <= min_indent:
                        end_j = k
                        break

            block_lines = []
            for k in range(root_j, end_j):
                if k not in seen_lines:
                    seen_lines.add(k)
                    block_lines.append(new_lines[k])

            if block_lines:
                result_blocks.append("\n".join(block_lines))

        if not result_blocks:
            return new

        delta = "## 页面变化部分:\n" + "\n\n".join(result_blocks)

        # 如果 delta 接近完整快照大小，直接返回完整快照
        if len(delta) > len(new) * 0.8:
            return new

        return delta

    async def _random_delay(self) -> None:
        """操作间随机延迟，模拟人类行为。"""
        delay = random.uniform(self._delay_min, self._delay_max)
        logger.debug(f"随机延迟 {delay:.2f}s")
        await asyncio.sleep(delay)

    @staticmethod
    def _is_aria_empty(aria: str) -> bool:
        """判断 ariaSnapshot 是否为空或不可用。

        以下情况视为空：
        - 内容为 "(empty page)" 或包含 "(error:"
        - 内容过短（<20 字符），通常表示无障碍树不完整
        - 内容仅包含空白字符
        """
        if not aria:
            return True
        stripped = aria.strip()
        if stripped in ("(empty page)", ""):
            return True
        if stripped.startswith("(error:"):
            return True
        # aria tree 过短（少于 20 字符）通常是不完整的
        if len(stripped) < 20:
            return True
        return False

    async def execute_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        """执行浏览器操作并返回结构化结果。

        优化：复用截图结果，避免同一操作中多次重复截图。
        录制模式下：操作前截图 1 次 + 操作后截图 1 次，共享给 fallback/多模态。

        Args:
            action: 操作类型 (navigate/click/fill/press_key/scroll/screenshot)
            params: 操作参数

        Returns:
            包含 success/url/title/aria_snapshot/detail 的字典
        """
        # 操作前随机延迟（navigate 除外，因为是首次操作）
        if action != "navigate":
            await self._random_delay()

        # 操作前截图（用于录制）
        screenshot_before = None
        if self._recorder and self._recorder.is_recording:
            try:
                screenshot_before = await self._session.screenshot()
            except Exception:
                pass

        # 执行操作
        result: dict[str, Any]
        ts = time.time()

        if action == "navigate":
            state = await self._session.navigate(params.get("url", ""))
            result = {"success": True, "detail": f"navigated to {state.get('url', '')}", **state}
        elif action == "click":
            # 优先级：ref > 坐标 > selector
            ref = params.get("ref")
            x, y = params.get("x"), params.get("y")
            if ref:
                result = await self._session.click_by_ref(ref)
            elif x is not None and y is not None:
                result = await self._session.click_xy(int(x), int(y))
            else:
                result = await self._session.click(params.get("selector", ""))
        elif action == "fill":
            # 优先级：ref > 坐标 > selector
            ref = params.get("ref")
            x, y = params.get("x"), params.get("y")
            if ref:
                result = await self._session.fill_by_ref(ref, params.get("text", ""))
            elif x is not None and y is not None:
                result = await self._session.fill_xy(int(x), int(y), params.get("text", ""))
            else:
                result = await self._session.fill(params.get("selector", ""), params.get("text", ""))
        elif action == "press_key":
            result = await self._session.press_key(params.get("key", ""))
        elif action == "scroll":
            result = await self._session.scroll(
                params.get("direction", "down"),
                params.get("amount", 300),
            )
        elif action == "screenshot":
            data = await self._session.screenshot()
            result = {"success": True, "detail": "screenshot taken", "screenshot": data}
        elif action == "list_tabs":
            # B9: 列出所有标签页
            tabs = await self._session.list_tabs()
            result = {"success": True, "detail": f"{len(tabs)} 个标签", "tabs": tabs}
        elif action == "switch_tab":
            # B9: 切换活动标签页
            result = await self._session.switch_tab(int(params.get("index", 0)))
        else:
            result = {"success": False, "detail": f"unknown action: {action}"}

        # 操作后获取页面状态 + 截图（复用，避免重复截图）
        if action != "screenshot":
            # click/press_key/fill 等操作可能触发页面跳转，需额外等待
            if action in ("click", "press_key", "fill"):
                await asyncio.sleep(0.5)

            url = await self._session.get_url()
            title = await self._session.get_title()
            # 使用 get_optimized_aria() 统一处理 depth + 视口过滤 + delta 缓存
            aria = await self.get_optimized_aria()

            # 操作后只截图一次，共享给 fallback/多模态/录制
            screenshot_after: str | None = None
            need_screenshot = (
                self._is_aria_empty(aria)
                or self._multimodal
                or (self._recorder and self._recorder.is_recording)
            )
            if need_screenshot:
                try:
                    screenshot_after = await self._session.screenshot()
                except Exception:
                    pass

            # ariaSnapshot 为空时 fallback
            if self._is_aria_empty(aria):
                logger.info("ariaSnapshot 为空，启用 fallback：页面文本 + 截图")
                page_text = await self._session.get_page_text()
                if screenshot_after:
                    result["screenshot"] = screenshot_after
                aria = f"[ariaSnapshot 不可用，以下为页面可见文本]\n{page_text}"
            elif self._multimodal and screenshot_after:
                # 多模态模式：附带截图
                result["screenshot"] = screenshot_after

            if len(aria) > _MAX_SNAPSHOT_LEN:
                aria = aria[:_MAX_SNAPSHOT_LEN] + "\n... (truncated)"
            result["url"] = url
            result["title"] = title
            result["aria_snapshot"] = aria
        else:
            screenshot_after = result.get("screenshot")

        # 录制操作（复用已有截图，不再重复截）
        if self._recorder and self._recorder.is_recording:
            self._recorder.record(RecordedAction(
                timestamp=ts,
                action=action,
                params=params,
                screenshot_before=screenshot_before,
                screenshot_after=screenshot_after,
                aria_snapshot=result.get("aria_snapshot"),
            ))

        return result
