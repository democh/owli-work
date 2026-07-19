"""浏览器工具：注册到 Agent ToolRegistry，供 LLM 在对话中调用。

所有 browser_* 工具共享同一个 BrowserManager 实例，
通过 on_event 回调将操作结果推送给前端 WebSocket。

架构要点：
- 使用持久化后台事件循环，确保浏览器对象跨工具调用共享
- _run_async 将协程提交到同一事件循环，避免对象绑定冲突
- _on_frame 为同步回调，不阻塞 screencast 帧处理
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from typing import Any, Callable

from ..core import session_context
from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from ..config.config import get_recordings_dir
from .manager import BrowserManager, get_browser_manager
from .automation import BrowserAutomation
from .recorder import OperationRecorder
from . import events as browser_events
from . import state as browser_state

logger = logging.getLogger(__name__)

# 模块级私有实例（不共享，仅 tools.py 内部使用）
_manager: BrowserManager | None = None
_on_browser_event: Callable[[dict[str, Any]], None] | None = None
# B8: 复用单例 BrowserVisionAgent，避免每次 run 重建 LLMClient
_vision_agent: Any = None
_vision_agent_lock = threading.Lock()


def _get_vision_agent() -> Any:
    """B8: 懒初始化并复用单例 BrowserVisionAgent。"""
    global _vision_agent
    if _vision_agent is None:
        with _vision_agent_lock:
            if _vision_agent is None:
                from .vision_agent import BrowserVisionAgent
                _vision_agent = BrowserVisionAgent()
    return _vision_agent


def _is_multimodal() -> bool:
    """运行时检查是否启用多模态模式，Settings 修改后即时生效。"""
    return os.getenv("BROWSER_MULTIMODAL", "false").lower() in ("1", "true", "yes")

# 多模态截图标记：工具结果 JSON 中包含此字段表示有截图可供视觉分析
SCREENSHOT_MARKER = "__browser_screenshot__"


def _format_result(result: dict[str, Any], include_aria: bool = True) -> str:
    """格式化工具返回结果给 LLM。

    多模态模式下包含完整的 screenshot（base64），供 vision 模型分析。
    非多模态模式下过滤掉 screenshot（避免撑爆上下文）。
    """
    output = {
        "success": result.get("success", False),
        "url": result.get("url", ""),
        "title": result.get("title", ""),
        "detail": result.get("detail", ""),
    }
    if include_aria:
        output["aria_snapshot"] = result.get("aria_snapshot", "")
    # 多模态模式：附带完整截图 base64
    if _is_multimodal() and result.get("screenshot"):
        output[SCREENSHOT_MARKER] = result["screenshot"]  # 完整 base64
        output["has_screenshot"] = True
    return json.dumps(output, ensure_ascii=False)

# ── 持久化后台事件循环 ──
# 所有浏览器操作共享同一个事件循环，避免跨循环对象绑定问题
_bg_loop: asyncio.AbstractEventLoop | None = None
_bg_thread: threading.Thread | None = None
_bg_lock = threading.Lock()


def _ensure_bg_loop() -> asyncio.AbstractEventLoop:
    """确保后台事件循环已启动（懒初始化，线程安全）。"""
    global _bg_loop, _bg_thread
    with _bg_lock:
        if _bg_loop is None or _bg_loop.is_closed():
            _bg_loop = asyncio.new_event_loop()
            _bg_thread = threading.Thread(
                target=_bg_loop.run_forever,
                name="browser-bg-loop",
                daemon=True,
            )
            _bg_thread.start()
            logger.info("浏览器后台事件循环已启动")
        return _bg_loop


def _emit(event: dict[str, Any]) -> None:
    """向前端推送浏览器事件（chat WS + browser WS 订阅者）。

    browser_frame / browser_marks 仅通过 Browser WS 推送，
    不经过 Chat WS（避免 ~100KB/帧 × 20fps 撑爆聊天通道 + 阻塞 _bg_loop）。
    """
    evt_type = event.get("type", "")
    if evt_type not in ("browser_frame", "browser_marks"):
        if _on_browser_event:
            _on_browser_event(event)
    browser_events.publish(event)


def _run_async(coro, timeout: float = 120) -> Any:
    """将异步协程提交到持久化后台事件循环执行。

    Agent 工具在线程池中调用，需要桥接到同一个事件循环，
    确保浏览器 page/session 对象跨工具调用可复用。

    同时传播 session_context 到 _bg_loop 线程，使浏览器事件
    能通过 event_hub 路由到正确的会话订阅者。

    Args:
        coro: 异步协程
        timeout: 超时时间（秒），根据操作类型分级配置
    """
    loop = _ensure_bg_loop()
    # 传播 session_context：从调用线程（Agent worker）读取当前 session_id，
    # 在 _bg_loop 线程中设置，使 _emit → on_event → hub.emit 能路由到正确会话
    sid = session_context.get_current()
    if sid:
        # 注意：必须用默认参数捕获原始 coro，否则闭包中的 coro 变量会被
        # 下方 coro = _with_session() 赋值后指向自身，导致协程自引用
        async def _with_session(_c=coro):
            session_context.set_current(sid)
            return await _c
        coro = _with_session()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result(timeout=timeout)


# 分级超时常量
_TIMEOUT_NAVIGATE = 60   # 导航操作（可能网络慢）
_TIMEOUT_ACTION = 30     # 点击/填写等快速操作
_TIMEOUT_LAUNCH = 90     # 浏览器启动（含下载/初始化）
_TIMEOUT_SNAPSHOT = 15   # 截图/快照等轻量操作


class BrowserOpenTool(Tool):
    """启动浏览器并打开指定 URL。"""

    name = "browser_open"
    description = (
        "启动浏览器并打开指定 URL。返回页面标题和初始 ariaSnapshot。"
        "每次对话中只需调用一次，后续导航使用 browser_navigate。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "要打开的网页 URL",
            },
        },
        "required": ["url"],
    }

    def run(self, url: str = "", **kwargs: Any) -> str:
        async def _exec():
            # 检查旧会话是否仍然有效
            old_session = browser_state.get_session()
            if old_session and old_session.is_alive():
                # 会话仍然有效，直接复用
                automation = browser_state.get_automation()
                if automation:
                    result = await automation.execute_action("navigate", {"url": url})
                    _emit({"type": "browser_started", "session_id": old_session.id, "url": url})
                    _emit({"type": "browser_action_result", "action": "navigate", **result})
                    return result

            # 旧会话失效或不存在，清理并重新启动
            if old_session:
                logger.info("旧浏览器会话已失效，重新创建")
                # 停止旧会话的录制并保存
                old_recorder = browser_state.get_recorder()
                if old_recorder and old_recorder.is_recording:
                    old_recorder.stop()
                try:
                    await old_session.close()
                except Exception:
                    pass
                browser_state.clear_all()

            session = await _manager.launch()

            # 复用已有的 recorder 实例，保持录制历史不丢失
            recorder = browser_state.get_recorder()
            if recorder is None:
                recorder = OperationRecorder(get_recordings_dir())
                browser_state.set_recorder(recorder)

            # 每次打开浏览器开始新的录制（一次完整的 open/close 对应一条录制）
            recorder.start(f"session-{time.strftime('%H%M%S')}")
            automation = BrowserAutomation(session, recorder)

            # 外部关闭时保存录制并发送事件
            def on_close():
                rec = browser_state.get_recorder()
                if rec and rec.is_recording:
                    rec.stop()
                    logger.info("浏览器外部关闭，录制已保存")
                _emit({"type": "browser_closed"})
                browser_state.clear_all()

            session._on_close = on_close

            # 保存到共享状态
            browser_state.set_session(session)
            browser_state.set_automation(automation)
            # recorder 已在上面设置，不清除

            # 启动 screencast
            await session.start_screencast(_on_frame)

            # 导航
            result = await automation.execute_action("navigate", {"url": url})

            _emit({"type": "browser_started", "session_id": session.id, "url": url})
            _emit({"type": "browser_action_result", "action": "navigate", **result})
            return result

        result = _run_async(_exec(), timeout=_TIMEOUT_LAUNCH)
        return _format_result(result)


class BrowserNavigateTool(Tool):
    """导航到新 URL。"""

    name = "browser_navigate"
    description = "在已打开的浏览器中导航到新 URL，返回新页面状态。"
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "目标 URL",
            },
        },
        "required": ["url"],
    }

    def run(self, url: str = "", **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        result = _run_async(automation.execute_action("navigate", {"url": url}), timeout=_TIMEOUT_NAVIGATE)
        _emit({"type": "browser_action_result", "action": "navigate", **result})
        return _format_result(result)


class BrowserSnapshotTool(Tool):
    """获取当前页面 ariaSnapshot。"""

    name = "browser_snapshot"
    description = (
        "获取当前页面的 ariaSnapshot（无障碍树）。"
        "每次操作前后应调用此工具了解页面结构，基于返回的树进行下一步决策。"
    )
    parameters = {"type": "object", "properties": {}}

    def run(self, **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        result = _run_async(automation.get_page_state(), timeout=_TIMEOUT_SNAPSHOT)
        return _format_result(result)


class BrowserClickTool(Tool):
    """点击页面元素。"""

    name = "browser_click"
    description = (
        "点击页面元素。支持三种定位方式（优先级从高到低）：\n"
        "1. ref（推荐）：使用 ariaSnapshot 中的 [ref=eN]，如 ref='e3'。Playwright 原生 auto-wait + auto-scroll，成功率最高。\n"
        "2. 坐标定位：使用 x, y 像素坐标，适合多模态截图后精确定位。\n"
        "3. selector 定位：使用 aria role+name 格式，如 button[name=提交]。\n"
        "优先使用 ref，坐标和 selector 作为备选。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "ref": {
                "type": "string",
                "description": "ariaSnapshot 中的元素引用，如 'e3'。优先使用此参数。",
            },
            "x": {
                "type": "number",
                "description": "点击的 x 坐标（页面内像素坐标，备选）",
            },
            "y": {
                "type": "number",
                "description": "点击的 y 坐标（页面内像素坐标，备选）",
            },
            "selector": {
                "type": "string",
                "description": "元素选择器（最后备选），格式：role[name=xxx] 或 role[name=xxx][nth=N]",
            },
        },
        "required": [],
    }

    def run(self, ref: str = "", x: float | None = None, y: float | None = None, selector: str = "", **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        params: dict[str, Any] = {}
        if ref:
            params["ref"] = ref
        elif x is not None and y is not None:
            params["x"] = x
            params["y"] = y
        elif selector:
            params["selector"] = selector
        else:
            return json.dumps({"success": False, "detail": "需要提供 ref 或 x+y 坐标或 selector"})

        result = _run_async(automation.execute_action("click", params), timeout=_TIMEOUT_ACTION)
        _emit({"type": "browser_action_result", "action": "click", **result})
        return _format_result(result)


class BrowserFillTool(Tool):
    """在输入框中填写文本。"""

    name = "browser_fill"
    description = (
        "在输入框中填写文本（先清空再输入）。支持三种定位方式（优先级从高到低）：\n"
        "1. ref（推荐）：使用 ariaSnapshot 中的 [ref=eN]，如 ref='e7'。Playwright 原生 auto-wait。\n"
        "2. 坐标定位：使用 x, y 坐标定位输入框。\n"
        "3. selector 定位：使用 aria 格式，如 textbox[name=用户名]。\n"
        "优先使用 ref，坐标和 selector 作为备选。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "要输入的文本",
            },
            "ref": {
                "type": "string",
                "description": "ariaSnapshot 中的元素引用，如 'e7'。优先使用此参数。",
            },
            "x": {
                "type": "number",
                "description": "输入框的 x 坐标（页面内像素坐标，备选）",
            },
            "y": {
                "type": "number",
                "description": "输入框的 y 坐标（页面内像素坐标，备选）",
            },
            "selector": {
                "type": "string",
                "description": "输入框选择器（最后备选），格式：textbox[name=xxx]",
            },
        },
        "required": ["text"],
    }

    def run(self, text: str = "", ref: str = "", x: float | None = None, y: float | None = None, selector: str = "", **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        params: dict[str, Any] = {"text": text}
        if ref:
            params["ref"] = ref
        elif x is not None and y is not None:
            params["x"] = x
            params["y"] = y
        elif selector:
            params["selector"] = selector
        else:
            return json.dumps({"success": False, "detail": "需要提供 ref 或 x+y 坐标或 selector"})

        result = _run_async(
            automation.execute_action("fill", params),
            timeout=_TIMEOUT_ACTION,
        )
        _emit({"type": "browser_action_result", "action": "fill", **result})
        return _format_result(result)


class BrowserPressTool(Tool):
    """按下键盘按键。"""

    name = "browser_press"
    description = (
        "按下键盘按键。支持 Enter、Tab、Escape、ArrowDown、ArrowUp、"
        "Backspace、Delete 等。适合提交表单、关闭弹窗、键盘导航。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "按键名称，如 Enter、Tab、Escape",
            },
        },
        "required": ["key"],
    }

    def run(self, key: str = "", **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        result = _run_async(automation.execute_action("press_key", {"key": key}), timeout=_TIMEOUT_ACTION)
        _emit({"type": "browser_action_result", "action": "press_key", **result})
        return _format_result(result)


class BrowserScrollTool(Tool):
    """滚动页面。"""

    name = "browser_scroll"
    description = (
        "滚动页面。当 ariaSnapshot 内容不完整（如列表被截断）时使用。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "direction": {
                "type": "string",
                "enum": ["up", "down", "left", "right"],
                "description": "滚动方向，默认 down",
            },
            "amount": {
                "type": "integer",
                "description": "滚动像素数，默认 300",
            },
        },
    }

    def run(self, direction: str = "down", amount: int = 300, **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        result = _run_async(
            automation.execute_action("scroll", {"direction": direction, "amount": amount}),
            timeout=_TIMEOUT_ACTION,
        )
        _emit({"type": "browser_action_result", "action": "scroll", **result})
        return _format_result(result)


class BrowserScreenshotTool(Tool):
    """截取当前页面截图。"""

    name = "browser_screenshot"
    description = (
        "截取当前页面截图。用户可在右侧面板查看。"
        "适合需要视觉确认或向用户展示页面状态时使用。"
    )
    parameters = {"type": "object", "properties": {}}

    def run(self, **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"})

        result = _run_async(automation.execute_action("screenshot", {}), timeout=_TIMEOUT_SNAPSHOT)
        # 截图数据通过事件推送，不返回给 LLM（太大）
        if result.get("screenshot"):
            _emit({
                "type": "browser_frame",
                "data": result["screenshot"],
                "width": 1280,
                "height": 720,
            })
        return json.dumps({
            "success": True,
            "detail": "截图已完成，用户可在右侧面板查看",
        }, ensure_ascii=False)


class BrowserCloseTool(Tool):
    """关闭浏览器。"""

    name = "browser_close"
    description = "关闭浏览器并释放资源。仅在用户明确要求关闭时调用，不要主动关闭。"
    parameters = {"type": "object", "properties": {}}

    def run(self, **kwargs: Any) -> str:
        async def _exec():
            recorder = browser_state.get_recorder()
            automation = browser_state.get_automation()
            if recorder and recorder.is_recording:
                recorder.stop()
            if automation:
                await automation.session.close()
            browser_state.clear_all()
            _emit({"type": "browser_closed"})

        _run_async(_exec(), timeout=_TIMEOUT_ACTION)
        return json.dumps({"success": True, "detail": "浏览器已关闭"}, ensure_ascii=False)


class BrowserConsoleTool(Tool):
    """获取浏览器控制台日志。"""

    name = "browser_console"
    description = (
        "获取当前页面的控制台日志（console.log / console.warn / console.error 等）。"
        "适合调试前端错误、查看网络请求失败、检查页面运行时警告。"
        "返回自浏览器打开后累积的日志（最多 200 条）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "level": {
                "type": "string",
                "enum": ["log", "warning", "error", "info", "debug"],
                "description": "按级别过滤，不传则返回所有级别",
            },
            "clear": {
                "type": "boolean",
                "description": "读取后是否清空缓冲区，默认 false",
            },
        },
    }

    def run(self, level: str = "", clear: bool = False, **kwargs: Any) -> str:
        automation = browser_state.get_automation()
        if not automation:
            return json.dumps({"success": False, "detail": "浏览器未启动，请先调用 browser_open"}, ensure_ascii=False)

        logs = automation.session.get_console_logs(
            clear=clear,
            level=level or None,
        )
        # 格式化返回给 LLM：截断每条日志长度避免擑爆上下文
        formatted: list[dict[str, str]] = []
        for entry in logs:
            text = entry.get("text", "")
            if len(text) > 500:
                text = text[:500] + "...(truncated)"
            formatted.append({
                "level": entry.get("level", "log"),
                "text": text,
                "url": entry.get("url", ""),
            })
        return json.dumps({
            "success": True,
            "count": len(formatted),
            "logs": formatted,
        }, ensure_ascii=False)


class BrowserTaskTool(Tool):
    """多模态浏览器任务工具：用 vision 模型驱动完整的浏览器交互循环。

    仅在 BROWSER_MULTIMODAL=true 时可用。
    主 Agent 只需提供自然语言指令，内部由多模态模型逐步执行。
    """

    name = "browser_task"
    description = (
        "使用多模态视觉模型执行完整的浏览器任务。"
        "提供自然语言指令，自动截图分析页面并执行操作（点击、填写、导航等），"
        "直到任务完成。适合复杂的多步骤浏览器交互。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "instruction": {
                "type": "string",
                "description": "自然语言任务描述，如‘登录网站’、‘搜索xxx并截图’、‘填写表单并提交’",
            },
            "url": {
                "type": "string",
                "description": "可选，初始导航 URL。如果浏览器未打开，会自动打开此 URL",
            },
        },
        "required": ["instruction"],
    }

    def run(self, instruction: str = "", url: str = "", **kwargs: Any) -> str:
        if not _is_multimodal():
            return json.dumps({
                "success": False,
                "detail": "browser_task 需要启用 BROWSER_MULTIMODAL=true",
            }, ensure_ascii=False)

        agent = _get_vision_agent()
        if not agent.available:
            return json.dumps({
                "success": False,
                "detail": "多模态浏览器 Agent 不可用，请检查 BROWSER_LLM_* 配置",
            }, ensure_ascii=False)

        # 确保浏览器已打开
        automation = browser_state.get_automation()
        if not automation:
            # 自动打开浏览器
            if not url:
                return json.dumps({
                    "success": False,
                    "detail": "浏览器未打开且未提供 url，请先调用 browser_open 或提供 url 参数",
                }, ensure_ascii=False)
            open_result = BrowserOpenTool().run(url=url)
            automation = browser_state.get_automation()
            if not automation:
                return json.dumps({
                    "success": False,
                    "detail": f"打开浏览器失败: {open_result}",
                }, ensure_ascii=False)
        elif url:
            # 浏览器已打开但提供了 url，先导航
            _run_async(automation.execute_action("navigate", {"url": url}))

        # 执行多模态任务循环
        result = agent.run_task(
            instruction=instruction,
            automation=automation,
            on_event=_emit,
        )

        # 格式化输出（不附带截图到主 LLM，避免撑爆上下文）
        output = {
            "success": result.get("success", False),
            "detail": result.get("detail", ""),
            "total_steps": result.get("total_steps", 0),
            "steps_summary": [
                {"step": s.get("step"), "action": s.get("action"), "description": s.get("description", "")}
                for s in result.get("steps", [])
            ],
        }
        return json.dumps(output, ensure_ascii=False)


# ── Screencast 帧回调 ──

def _on_frame(frame_data: dict[str, Any]) -> None:
    """Screencast 帧回调（同步）：推送到前端。"""
    _emit({
        "type": "browser_frame",
        "data": frame_data.get("data", ""),
        "width": frame_data.get("width", 1280),
        "height": frame_data.get("height", 720),
        "timestamp": frame_data.get("timestamp", 0),
    })


# ── 注册入口 ──

def register_browser_tools(
    registry: ToolRegistry,
    on_browser_event: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """注册所有 browser_* 工具到 Agent 的 ToolRegistry。

    Args:
        registry: Agent 工具注册表
        on_browser_event: 浏览器事件回调（用于推送到前端 WebSocket）
    """
    global _manager, _on_browser_event

    # B4: 使用全局单例，与 ws_handler 共享同一浏览器实例
    _manager = get_browser_manager()
    _on_browser_event = on_browser_event

    registry.register(BrowserOpenTool())
    registry.register(BrowserNavigateTool())
    registry.register(BrowserSnapshotTool())
    registry.register(BrowserClickTool())
    registry.register(BrowserFillTool())
    registry.register(BrowserPressTool())
    registry.register(BrowserScrollTool())
    registry.register(BrowserScreenshotTool())
    registry.register(BrowserCloseTool())
    registry.register(BrowserConsoleTool())

    # 多模态模式：注册 browser_task 高级工具
    if _is_multimodal():
        registry.register(BrowserTaskTool())
        logger.info("browser_* 工具已注册 (11 个，含 browser_task)")
    else:
        logger.info("browser_* 工具已注册 (10 个)")
