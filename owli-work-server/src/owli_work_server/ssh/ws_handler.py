"""WebSocket /ws/ssh 端点处理：SSH 终端多会话通信通道。

协议：
    客户端 -> 服务端:
        {"type": "ssh_connect", "host": "...", "port": 22, "username": "...",
         "password": "...", "key_path": "..."}
        {"type": "ssh_disconnect", "session_id": "abc"}
        {"type": "ssh_input", "data": "ls\r", "session_id": "abc"}
        {"type": "ssh_resize", "cols": 120, "rows": 40, "session_id": "abc"}
        {"type": "ssh_switch", "session_id": "abc"}
        {"type": "ssh_list"}

    服务端 -> 客户端:
        {"type": "ssh_connected", "session_id": "abc", "host": "...", "username": "..."}
        {"type": "ssh_output", "data": "...", "session_id": "abc"}
        {"type": "ssh_closed", "session_id": "abc", "reason": "..."}
        {"type": "ssh_session_list", "sessions": [...]}
        {"type": "ssh_error", "message": "...", "session_id": "abc"}
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

from fastapi import WebSocket

from .session import SSHSession
from . import state as ssh_state
from .ssh_connection_store import get_ssh_connection_store

logger = logging.getLogger(__name__)


async def ssh_ws_handler(ws: WebSocket, config: Any) -> None:
    """处理 /ws/ssh WebSocket 连接（支持多会话）。"""
    await ws.accept()
    logger.info("SSH WebSocket 连接已建立")

    # 每个会话一个 PTY 读取任务
    reader_tasks: dict[str, asyncio.Task] = {}

    # 事件发送队列
    event_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=4096)

    async def send_event(event: dict[str, Any]) -> None:
        """将事件放入队列发送。"""
        try:
            payload = json.dumps(event, ensure_ascii=False, default=str)
            event_queue.put_nowait(payload)
        except asyncio.QueueFull:
            logger.warning("SSH 事件队列已满，丢弃事件")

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

    # ── PTY 读取循环工厂 ──

    def _make_read_loop(target_session: SSHSession) -> asyncio.Task:
        """为指定会话创建 PTY 读取循环。"""

        async def on_pty_output(data: str) -> None:
            await send_event({"type": "ssh_output", "data": data, "session_id": target_session.id})

        async def _loop() -> None:
            try:
                await target_session.read_output(on_pty_output)
            except Exception as e:
                if not target_session.is_closed:
                    logger.warning(f"SSH 读取循环异常 [{target_session.id}]: {e}")

            # PTY 结束 = shell 退出
            if not target_session.is_closed:
                exit_code = await target_session.get_exit_status()
                reason = f"exit code {exit_code}" if exit_code is not None else "shell exited"
                await send_event({"type": "ssh_closed", "session_id": target_session.id, "reason": reason})
                await target_session.close()
                ssh_state.unregister(target_session.id)

        return asyncio.create_task(_loop())

    def _start_missing_read_loops(
        tasks: dict[str, asyncio.Task],
        factory: "Callable[[SSHSession], asyncio.Task]",
    ) -> None:
        """检测未启动读取循环的活跃会话并启动它们。

        当 LLM 工具通过 tools.py 创建 SSH 会话时，
        会话注册在 state 中但 ws_handler 不知道。
        此函数在 ssh_list/ssh_switch 时同步缺失的读取循环。
        """
        for s in ssh_state.get_all_alive():
            if s.id not in tasks or tasks[s.id].done():
                tasks[s.id] = factory(s)
                logger.info(f"为 LLM 创建的会话启动读取循环: {s.id}")

    # ── 连接时同步所有活跃会话 ──

    existing_sessions = ssh_state.get_all_alive()
    if existing_sessions:
        for s in existing_sessions:
            # 为每个已有会话启动 PTY 读取循环
            reader_tasks[s.id] = _make_read_loop(s)
        # 发送会话列表
        await send_event({
            "type": "ssh_session_list",
            "sessions": ssh_state.list_sessions(),
        })
        logger.info(f"已同步 {len(existing_sessions)} 个活跃 SSH 会话到面板")

    # ── 消息处理主循环 ──

    try:
        while True:
            raw = await ws.receive_text()
            data = json.loads(raw)
            msg_type = data.get("type", "")

            if msg_type == "ssh_connect":
                host = data.get("host", "").strip()
                port = data.get("port", 22)
                username = data.get("username", "root").strip()
                password = data.get("password", "")
                key_path = data.get("key_path", "")

                if not host:
                    await send_event({"type": "ssh_error", "message": "host 不能为空"})
                    continue

                try:
                    session = SSHSession(
                        host=host,
                        port=port,
                        username=username,
                        password=password or None,
                        key_path=key_path.strip() or None,
                    )
                    await session.connect()

                    # 注册到多会话注册表
                    ssh_state.register(session)

                    # 启动 PTY 读取循环
                    reader_tasks[session.id] = _make_read_loop(session)

                    # 连接成功后自动保存连接配置（含密码）
                    try:
                        get_ssh_connection_store().save({
                            "host": host,
                            "port": port,
                            "username": username,
                            "key_path": key_path.strip(),
                            "auth_mode": "key" if key_path.strip() else "password",
                            "password": password,
                        })
                    except Exception:
                        pass  # 保存失败不影响连接

                    await send_event({
                        "type": "ssh_connected",
                        "session_id": session.id,
                        "host": host,
                        "username": username,
                    })
                except Exception as e:
                    logger.error(f"SSH 连接失败: {e}")
                    await send_event({"type": "ssh_error", "message": str(e)})

            elif msg_type == "ssh_disconnect":
                sid = data.get("session_id", "") or ssh_state.get_active_id()
                if not sid:
                    await send_event({"type": "ssh_error", "message": "无活跃会话"})
                    continue

                session = ssh_state.get(sid)
                if session:
                    # 停止读取循环
                    task = reader_tasks.pop(sid, None)
                    if task and not task.done():
                        task.cancel()
                    await session.close()
                    ssh_state.unregister(sid)
                    await send_event({"type": "ssh_closed", "session_id": sid, "reason": "user disconnected"})

            elif msg_type == "ssh_input":
                sid = data.get("session_id", "") or ssh_state.get_active_id()
                if not sid:
                    await send_event({"type": "ssh_error", "message": "SSH 未连接"})
                    continue

                session = ssh_state.get(sid)
                if not session or session.is_closed:
                    await send_event({"type": "ssh_error", "message": "SSH 未连接", "session_id": sid})
                    continue

                input_data = data.get("data", "")
                try:
                    await session.write(input_data)
                except Exception as e:
                    await send_event({"type": "ssh_error", "message": f"写入失败: {e}", "session_id": sid})

            elif msg_type == "ssh_resize":
                sid = data.get("session_id", "") or ssh_state.get_active_id()
                if not sid:
                    continue
                session = ssh_state.get(sid)
                if not session or session.is_closed:
                    continue
                cols = data.get("cols", 120)
                rows = data.get("rows", 40)
                try:
                    await session.resize(cols, rows)
                except Exception as e:
                    logger.debug(f"SSH resize 失败: {e}")

            elif msg_type == "ssh_switch":
                sid = data.get("session_id", "")
                if sid:
                    ssh_state.set_active(sid)
                # 为新会话启动读取循环（LLM 工具创建的会话不经过 ssh_connect 消息）
                _start_missing_read_loops(reader_tasks, _make_read_loop)
                await send_event({"type": "ssh_session_list", "sessions": ssh_state.list_sessions()})

            elif msg_type == "ssh_list":
                # 为新会话启动读取循环（LLM 工具创建的会话不经过 ssh_connect 消息）
                _start_missing_read_loops(reader_tasks, _make_read_loop)
                await send_event({"type": "ssh_session_list", "sessions": ssh_state.list_sessions()})

    except Exception as e:
        if "disconnect" not in str(e).lower() and "close" not in str(e).lower():
            logger.error(f"SSH WebSocket 异常: {e}")
    finally:
        # WebSocket 断开时：停止所有读取循环并关闭 SSH 会话，防止连接泄漏
        for task in reader_tasks.values():
            if not task.done():
                task.cancel()
        # 关闭所有 SSH 会话
        for session in ssh_state.get_all_alive():
            try:
                asyncio.ensure_future(session.close())
            except Exception:
                pass
        ssh_state.clear()
        event_queue.put_nowait(None)
        sender_task.cancel()
        logger.info("SSH WebSocket 连接已关闭，所有 SSH 会话已关闭")
