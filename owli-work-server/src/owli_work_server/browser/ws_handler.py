"""WebSocket /ws/browser 端点处理：独立的浏览器通信通道。

协议：
    客户端 -> 服务端:
        {"type": "browser_start", "url": "..."}
        {"type": "browser_stop"}
        {"type": "browser_action", "action": "click", "params": {"selector": "..."}}
        {"type": "replay_start", "recording_id": "..."}
        {"type": "replay_pause"}
        {"type": "replay_resume"}
        {"type": "replay_stop"}
        {"type": "replay_speed", "speed": 1.5}
        {"type": "recording_list"}

    服务端 -> 客户端:
        {"type": "browser_frame", "data": "base64...", "width": N, "height": N, "timestamp": N}
        {"type": "browser_state", "url": "...", "title": "...", "aria_snapshot": "..."}
        {"type": "browser_action_result", "action": "...", "success": true, "detail": "..."}
        {"type": "browser_started", "session_id": "..."}
        {"type": "browser_closed"}
        {"type": "browser_error", "message": "..."}
        {"type": "replay_progress", "current": N, "total": N, "action": {...}}
        {"type": "replay_done"}
        {"type": "recording_list", "recordings": [...]}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

from fastapi import WebSocket

from .manager import BrowserManager, get_browser_manager
from .session import BrowserSession
from .automation import BrowserAutomation
from .recorder import OperationRecorder
from .replayer import OperationReplayer
from . import events as browser_events
from . import state as browser_state
from ..config.config import get_recordings_dir

logger = logging.getLogger(__name__)


async def browser_ws_handler(ws: WebSocket, config: Any) -> None:
    """处理 /ws/browser WebSocket 连接。"""
    await ws.accept()
    logger.info("Browser WebSocket 连接已建立")

    # B4: 使用全局单例 BrowserManager，与 LLM 驱动（tools.py）共享同一浏览器实例
    manager = get_browser_manager()
    session: BrowserSession | None = None
    automation: BrowserAutomation | None = None
    recorder: OperationRecorder | None = None
    replayer: OperationReplayer | None = None

    # 事件发送队列
    event_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=512)
    # 帧节流：记录上一帧发送时间，避免队列被旧帧压塞
    _last_frame_send = [0.0]
    _MIN_FRAME_INTERVAL = 0.08  # 帧最小间隔 80ms (~12fps)

    async def send_event(event: dict[str, Any]) -> None:
        """将事件放入队列发送。"""
        try:
            # 帧节流：超过帧率上限时丢弃旧帧
            if event.get("type") == "browser_frame":
                now = time.time()
                if now - _last_frame_send[0] < _MIN_FRAME_INTERVAL:
                    return  # 丢弃过快到达的帧
                _last_frame_send[0] = now
            payload = json.dumps(event, ensure_ascii=False, default=str)
            event_queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass  # 队列满时丢帧

    async def event_sender() -> None:
        """后台发送协程。"""
        try:
            while True:
                payload = await event_queue.get()
                if payload is None:
                    break
                try:
                    await ws.send_text(payload)
                except Exception:
                    break
        except asyncio.CancelledError:
            pass

    sender_task = asyncio.create_task(event_sender())

    # 订阅全局事件总线（接收 LLM 驱动的浏览器事件）
    bus_queue = await browser_events.subscribe()

    async def _bus_send(event: dict[str, Any]) -> bool:
        """发送单条事件到 WS，返回 False 表示连接已断开需停止转发。"""
        try:
            await ws.send_text(json.dumps(event, ensure_ascii=False, default=str))
            return True
        except Exception as e:
            err_str = str(e).lower()
            if "disconnect" in err_str or "close" in err_str:
                logger.debug("WS 已断开，停止 bus 转发")
                return False
            logger.warning(f"bus_forwarder 发送失败: {e}")
            return True  # 非断开错误，继续

    async def bus_forwarder() -> None:
        """LLM 事件总线 -> WS 客户端转发。

        帧合并：队列积压多个 browser_frame 时跳过旧帧只发最新帧，
        避免延迟累积导致画面不实时。非帧事件按序保留。
        """
        try:
            while True:
                event = await bus_queue.get()
                if event is None:
                    break
                # 帧合并：当前是 browser_frame 且队列中还有事件时，
                # 排空后续帧只保留最新一帧；非帧事件按序保留
                if event.get("type") == "browser_frame":
                    while not bus_queue.empty():
                        try:
                            nxt = bus_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        if nxt is None:
                            if not await _bus_send(event):
                                return
                            event = None
                            break
                        if nxt.get("type") == "browser_frame":
                            event = nxt  # 更新的帧到达，丢弃旧帧
                        else:
                            # 非帧事件：先发当前帧，再处理非帧事件
                            if not await _bus_send(event):
                                return
                            event = nxt
                            break
                    if event is None:
                        break
                if not await _bus_send(event):
                    return
        except asyncio.CancelledError:
            pass

    bus_task = asyncio.create_task(bus_forwarder())

    # 连接时检查是否有 LLM 已创建的活跃会话（面板延迟打开场景）
    existing_session = browser_state.get_session()
    if existing_session and existing_session.is_alive():
        try:
            current_url = existing_session.page.url
            await send_event({
                "type": "browser_started",
                "session_id": existing_session.id,
                "url": current_url,
            })
            # 获取初始帧：session 绑定在后台事件循环上，需跨循环调用
            from .tools import _bg_loop
            if _bg_loop and _bg_loop.is_running():
                future = asyncio.run_coroutine_threadsafe(
                    existing_session.screenshot(), _bg_loop
                )
                try:
                    screenshot_b64 = await asyncio.wait_for(
                        asyncio.wrap_future(future), timeout=5
                    )
                    if screenshot_b64:
                        await send_event({
                            "type": "browser_frame",
                            "data": screenshot_b64,
                            "width": existing_session._viewport_width,
                            "height": existing_session._viewport_height,
                            "timestamp": int(time.time() * 1000),
                        })
                except Exception:
                    pass  # 截图失败不影响后续帧接收
            logger.info(f"已同步活跃浏览器会话到 Browser WS: {current_url}")
        except Exception as e:
            logger.warning(f"同步活跃会话失败: {e}")

    # Screencast 帧回调
    async def on_frame(frame_data: dict[str, Any]) -> None:
        await send_event({
            "type": "browser_frame",
            "data": frame_data.get("data", ""),
            "width": frame_data.get("width", 1280),
            "height": frame_data.get("height", 720),
            "timestamp": frame_data.get("timestamp", 0),
        })

    # 回放步骤回调
    async def on_replay_step(current: int, total: int, action_summary: dict) -> None:
        await send_event({
            "type": "replay_progress",
            "current": current,
            "total": total,
            "action": action_summary,
        })

    try:
        while True:
            raw = await ws.receive_text()
            data = json.loads(raw)
            msg_type = data.get("type", "")

            if msg_type == "browser_start":
                # 启动浏览器并导航
                url = data.get("url", "about:blank")
                try:
                    # 清理旧会话（用户手动关闭后重新打开）
                    if session and not session.is_alive():
                        logger.info("检测到旧会话已失效，清理中")
                        if recorder and recorder.is_recording:
                            recorder.stop()
                        try:
                            await session.close()
                        except Exception:
                            pass
                        session = None
                        automation = None
                    elif recorder and recorder.is_recording:
                        # 会话仍有效但有未停止的录制，先停止
                        recorder.stop()

                    # 外部关闭检测回调
                    _loop = asyncio.get_running_loop()

                    def on_browser_close():
                        """浏览器被外部关闭时保存录制并发送事件。"""
                        rec = browser_state.get_recorder()
                        if rec and rec.is_recording:
                            rec.stop()
                        asyncio.run_coroutine_threadsafe(
                            send_event({"type": "browser_closed"}),
                            _loop,
                        )

                    session = await manager.launch()
                    session._on_close = on_browser_close

                    # 复用已有的 recorder 实例
                    if recorder is None:
                        # 尝试从共享状态获取
                        recorder = browser_state.get_recorder()
                    if recorder is None:
                        recorder = OperationRecorder(get_recordings_dir())
                        browser_state.set_recorder(recorder)

                    recorder.start(f"session-{session.id}")
                    automation = BrowserAutomation(session, recorder)

                    # 同步到共享状态
                    browser_state.set_session(session)
                    browser_state.set_automation(automation)

                    await session.start_screencast(on_frame)
                    result = await automation.execute_action("navigate", {"url": url})

                    await send_event({
                        "type": "browser_started",
                        "session_id": session.id,
                        "url": result.get("url", url),
                        "title": result.get("title", ""),
                    })
                except Exception as e:
                    logger.error(f"浏览器启动失败: {e}")
                    await send_event({"type": "browser_error", "message": str(e)})

            elif msg_type == "browser_stop":
                # 关闭浏览器（包括 LLM 创建的共享会话）
                if recorder and recorder.is_recording:
                    recorder.stop()
                if session:
                    await session.close()
                    session = None
                    automation = None
                # 同时清理共享状态
                shared_session = browser_state.get_session()
                if shared_session and not shared_session.is_closed:
                    await shared_session.close()
                browser_state.clear_all()
                await send_event({"type": "browser_closed"})

            elif msg_type == "browser_action":
                # 优先使用 LLM 创建的共享会话，否则使用本地会话
                action_automation = automation or browser_state.get_automation()
                if not action_automation:
                    await send_event({
                        "type": "browser_error",
                        "message": "浏览器未启动",
                    })
                    continue
                action = data.get("action", "")
                params = data.get("params", {})
                try:
                    result = await action_automation.execute_action(action, params)
                    await send_event({
                        "type": "browser_action_result",
                        "action": action,
                        "success": result.get("success", False),
                        "detail": result.get("detail", ""),
                        "url": result.get("url", ""),
                        "title": result.get("title", ""),
                    })
                except Exception as e:
                    await send_event({
                        "type": "browser_action_result",
                        "action": action,
                        "success": False,
                        "detail": str(e),
                    })

            elif msg_type == "replay_start":
                # 开始回放（停止旧的回放实例，避免并发回放冲突）
                if replayer and replayer.is_playing:
                    await replayer.stop()
                recording_id = data.get("recording_id", "")
                # 优先使用共享 recorder（包含 LLM 录制的操作）
                replay_recorder = recorder or browser_state.get_recorder()
                if not replay_recorder:
                    replay_recorder = OperationRecorder(get_recordings_dir())
                    recorder = replay_recorder
                recording = replay_recorder.get_recording(recording_id)
                if not recording:
                    await send_event({
                        "type": "browser_error",
                        "message": f"录制 {recording_id} 未找到",
                    })
                    continue

                # 优先使用共享会话，否则使用本地会话
                replay_session = session or browser_state.get_session()
                if not replay_session:
                    replay_session = await manager.launch()
                    session = replay_session
                    await session.start_screencast(on_frame)
                    # 通知前端会话已激活，否则 BrowserView 不会渲染 canvas
                    await send_event({
                        "type": "browser_started",
                        "session_id": session.id,
                        "url": "about:blank",
                    })
                    logger.info(f"回放创建了新浏览器会话: {session.id}")

                replayer = OperationReplayer(replay_session)
                await replayer.load(recording)
                speed = data.get("speed", 1.0)
                # 在后台运行回放
                asyncio.create_task(_run_replay(replayer, speed, on_replay_step, send_event))

            elif msg_type == "replay_pause":
                if replayer:
                    await replayer.pause()

            elif msg_type == "replay_resume":
                if replayer:
                    await replayer.resume()

            elif msg_type == "replay_stop":
                if replayer:
                    await replayer.stop()

            elif msg_type == "replay_speed":
                if replayer:
                    replayer.set_speed(data.get("speed", 1.0))

            elif msg_type == "recording_list":
                # 优先使用共享 recorder（包含 LLM 录制的操作），否则创建新的
                list_recorder = recorder or browser_state.get_recorder()
                if not list_recorder:
                    list_recorder = OperationRecorder(get_recordings_dir())
                    recorder = list_recorder
                await send_event({
                    "type": "recording_list",
                    "recordings": list_recorder.list_recordings(),
                })

            elif msg_type == "recording_delete":
                recording_id = data.get("recording_id", "")
                if not recording_id:
                    await send_event({"type": "recording_deleted", "success": False, "error": "缺少 recording_id"})
                else:
                    del_recorder = recorder or browser_state.get_recorder()
                    deleted = False
                    if del_recorder:
                        deleted = del_recorder.delete_recording(recording_id)
                    if not deleted:
                        # 尝试直接从磁盘删除
                        path = os.path.join(get_recordings_dir(), f"{recording_id}.json")
                        if os.path.exists(path):
                            os.remove(path)
                            deleted = True
                    # 删除后刷新列表
                    list_recorder = recorder or browser_state.get_recorder()
                    if not list_recorder:
                        list_recorder = OperationRecorder(get_recordings_dir())
                        recorder = list_recorder
                    await send_event({
                        "type": "recording_deleted",
                        "success": deleted,
                        "recording_id": recording_id,
                    })
                    await send_event({
                        "type": "recording_list",
                        "recordings": list_recorder.list_recordings(),
                    })

    except Exception as e:
        if "disconnect" not in str(e).lower() and "close" not in str(e).lower():
            logger.error(f"Browser WebSocket 异常: {e}")
    finally:
        # 清理本连接资源
        # B4: manager 为全局单例，不在此处 close_all（避免误关 LLM 驱动的共享会话）；
        # 仅释放本连接的订阅与后台任务。浏览器关闭由用户显式 browser_stop 触发。
        if recorder and recorder.is_recording:
            recorder.stop()
        event_queue.put_nowait(None)
        sender_task.cancel()
        bus_task.cancel()
        await browser_events.unsubscribe(bus_queue)
        logger.info("Browser WebSocket 连接已关闭")


async def _run_replay(
    replayer: OperationReplayer,
    speed: float,
    on_step,
    send_event,
) -> None:
    """后台运行回放任务。"""
    try:
        await replayer.play(speed=speed, on_step=on_step)
        await send_event({"type": "replay_done"})
    except Exception as e:
        await send_event({"type": "browser_error", "message": f"回放失败: {e}"})
