"""WebSocket 通道路由。

包含：聊天（ws/chat）、SSH 终端（ws/ssh）、浏览器自动化（ws/browser）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ...config import Config
from ...agent import Agent
from ...core import get_event_hub, session_context
from ...session import SessionManager, SessionStore
from ...session.turn_assembler import TurnAssembler
from ...skill import SkillManager
from ...database import state as db_state
from ...ssh import state as ssh_state
from ...browser.ws_handler import browser_ws_handler
from ...ssh.ws_handler import ssh_ws_handler
from ...terminal import get_terminal_manager

logger = logging.getLogger("owli_work")



def create_ws_router(cfg: Config, workspace: str, shared_skills: SkillManager) -> APIRouter:
    """创建 WebSocket 通道路由。"""
    router = APIRouter()

    @router.websocket("/ws/chat")
    async def ws_chat(ws: WebSocket) -> None:
        """支持心跳检测、结构化日志的 WebSocket 聊天端点。"""
        await ws.accept()
        logger.info("WebSocket 连接已建立")

        # 确保 SSH 主事件循环已设置（Agent 工具可能先于 SSH WS 调用）
        ssh_state.set_main_loop(asyncio.get_running_loop())
        # 确保 DB 主事件循环已设置（Agent 工具可能先于 REST API 调用）
        db_state.set_main_loop(asyncio.get_running_loop())

        loop = asyncio.get_event_loop()
        last_pong = time.time()
        HEARTBEAT_INTERVAL = 30  # 秒
        HEARTBEAT_TIMEOUT = 90  # 秒

        # 异步事件队列：非阻塞发送，避免 Agent 线程因网络慢而卡死
        event_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=1024)

        # 权威组装器：消费事件流增量组装 assistant turn 并在 block 边界直接落盘。
        # 由 message 处理器创建，assistant 事件在 Agent 工作线程中喂入（加锁串行）。
        assembler: TurnAssembler | None = None
        assembler_lock = threading.Lock()

        async def _event_sender() -> None:
            """后台协程：从队列取出事件并发送给前端。"""
            try:
                while True:
                    payload = await event_queue.get()
                    if payload is None:
                        break  # 收到终止信号
                    try:
                        await ws.send_text(payload)
                    except Exception:
                        break  # 连接已关闭
            except asyncio.CancelledError:
                pass

        sender_task = asyncio.create_task(_event_sender())

        # 心跳检测协程
        async def _heartbeat() -> None:
            """ping/pong 心跳，检测死连接。"""
            nonlocal last_pong
            try:
                while True:
                    await asyncio.sleep(HEARTBEAT_INTERVAL)
                    if time.time() - last_pong > HEARTBEAT_TIMEOUT:
                        logger.warning("心跳超时，关闭连接")
                        await ws.close(code=1001, reason="heartbeat timeout")
                        return
                    try:
                        await ws.send_text(json.dumps({"type": "ping"}))
                    except Exception:
                        return
            except asyncio.CancelledError:
                pass

        heartbeat_task = asyncio.create_task(_heartbeat())

        hub = get_event_hub()
        # 本连接"正在查看的 session_id"（订阅 event_hub 的键）
        viewing_sid: str | None = None

        def _enqueue(event: dict[str, Any]) -> None:
            """把事件序列化后放入发送队列（线程安全）。"""
            try:
                payload = json.dumps(event, ensure_ascii=False, default=str)
                loop.call_soon_threadsafe(event_queue.put_nowait, payload)
            except asyncio.QueueFull:
                pass  # 队列满时丢弃（客户端消费太慢）
            except Exception:
                pass

        def conn_sink(event: dict[str, Any]) -> None:
            """连接级显示 sink：订阅 event_hub 后接收本连接正在查看会话的事件并转发前端。

            由 event_hub 在工作线程中调用（Agent 文本/工具事件 + 文件/DB/SSH 工具事件）。
            """
            evt_type = event.get("type", "")
            if evt_type in ("browser_frame", "browser_marks"):
                return
            _enqueue(event)

        def _subscribe_session(sid: str | None) -> None:
            """把本连接显示 sink 订阅切换到 sid（声明"正在查看"），实现按会话隔离。"""
            nonlocal viewing_sid
            if viewing_sid == sid:
                return
            if viewing_sid:
                hub.unsubscribe(viewing_sid, conn_sink)
            viewing_sid = sid
            if sid:
                hub.subscribe(sid, conn_sink)

        def on_event(event: dict[str, Any]) -> None:
            """Agent 事件回调：喂给 TurnAssembler(直写落盘) + 按 session_id 实时路由。

            实时转发不再直接入队，而是通过 event_hub.emit 路由给"正在查看该 session"的
            连接 sink，实现按 sessionId 隔离、无订阅者不联动；assembler 仍在 block 边界原子写盘。
            """
            # browser_frame / browser_marks 仅通过 Browser WebSocket 推送，
            # 不经过 Chat WS（避免大帧数据撑爆聊天通道 + 浪费 assembler/序列化开销）
            evt_type = event.get("type", "")
            if evt_type in ("browser_frame", "browser_marks"):
                return
            # 喂给组装器（加锁，兼容多 Agent 并发工作线程）
            if assembler is not None and evt_type != "user_message":
                try:
                    with assembler_lock:
                        assembler.feed(event)
                except Exception:
                    logger.debug("assembler.feed 失败", exc_info=True)
            # 实时路由：优先使用 session_context（Agent 工作线程中设置的 ContextVar），
            # 确保会话切换后旧 Agent 的事件仍路由到原会话的订阅者；
            # 浏览器工具运行在 _bg_loop 线程（session_context 未设置），回退到 active_session_id。
            sid = session_context.get_current() or session_mgr.active_session_id
            hub.emit(sid, event)

        # ── Session 管理器 ──
        session_store = SessionStore(workspace)
        session_mgr = SessionManager(session_store, cfg)

        # ── Agent 创建：单 Agent 模式 ──
        agent = Agent(cfg, on_event=on_event)

        agent_workspace = agent.workspace
        tools_list = [t.name for t in agent.registry._tools.values()]
        skills_list = [s.to_summary() for s in agent.skills.list_skills()]

        logger.info(f"单 Agent 模式启动: model={cfg.model}, workspace={agent.workspace}")

        def _collect_llm_state() -> tuple[list[dict[str, Any]], int]:
            """收集当前 LLM 上下文消息 + token 统计。"""
            messages = list(getattr(agent, "messages", []) or [])
            total = getattr(agent, "_total_tokens", 0)
            return messages, total

        def _finalize_turn(done_content: str | None = None) -> None:
            """收尾：落盘权威 turns + 保存 LLM 上下文，并回传 turn_complete。"""
            nonlocal assembler
            if assembler is None:
                return
            sid = session_mgr.active_session_id
            fallback = done_content
            if fallback is None:
                for m in reversed(getattr(agent, "messages", []) or []):
                    if m.get("role") == "assistant" and m.get("content"):
                        fallback = m.get("content")
                        break
            with assembler_lock:
                turns = assembler.finish(fallback)
                assembler = None
            if not sid:
                return
            try:
                messages, total = _collect_llm_state()
                session_mgr.save_llm_context(
                    sid, messages,
                    total_tokens=total,
                    model=cfg.model,
                )
            except Exception:
                logger.error("保存 LLM 上下文失败", exc_info=True)
            try:
                payload = json.dumps({
                    "type": "turn_complete",
                    "session_id": sid,
                    "turns": turns,
                }, ensure_ascii=False, default=str)
                loop.call_soon_threadsafe(event_queue.put_nowait, payload)
            except Exception:
                pass

        try:
            info_payload = {
                "type": "info",
                "model": cfg.model,
                "workspace": agent_workspace,
                "stream": cfg.stream,
                "enable_thinking": cfg.enable_thinking,
                "tools": tools_list,
                "skills": skills_list,
            }
            await ws.send_text(json.dumps(info_payload, ensure_ascii=False))
        except Exception:
            logger.info("Agent 初始化后客户端已断开")
            heartbeat_task.cancel()
            await event_queue.put(None)
            sender_task.cancel()
            if hasattr(agent, 'close'):
                agent.close()
            return

        agent_task: asyncio.Task | None = None

        async def _run_agent(content: str) -> None:
            """在线程池中运行 Agent，不阻塞 WebSocket 消息循环。"""
            # 设置当前 session_id：asyncio.to_thread 复制上下文到工作线程，
            # 使文件/DB/SSH 工具事件能通过 event_hub 路由到正确会话
            session_context.set_current(session_mgr.active_session_id)
            try:
                await asyncio.to_thread(agent.run, content)
            except Exception as e:
                import traceback
                traceback.print_exc()
                try:
                    await ws.send_text(json.dumps(
                        {"type": "error", "content": str(e)}, ensure_ascii=False
                    ))
                except Exception:
                    pass  # 连接已关闭
            finally:
                _finalize_turn()

        try:
            while True:
                raw = await ws.receive_text()
                data = json.loads(raw)
                msg_type = data.get("type", "message")

                # 心跳响应
                if msg_type == "pong":
                    last_pong = time.time()
                    continue

                if msg_type == "reset":
                    if agent_task and not agent_task.done():
                        await ws.send_text(json.dumps(
                            {"type": "error", "content": "Agent 正在处理中，无法重置"},
                            ensure_ascii=False,
                        ))
                        continue
                    agent.reset()
                    await ws.send_text(json.dumps(
                        {"type": "reset_ok"}, ensure_ascii=False
                    ))
                    continue

                if msg_type == "stop":
                    if agent_task and not agent_task.done():
                        agent.stop()
                        await ws.send_text(json.dumps(
                            {"type": "info", "content": "已请求停止"},
                            ensure_ascii=False,
                        ))
                    continue

                if msg_type == "compress":
                    # 手动压缩上下文
                    if agent_task and not agent_task.done():
                        await ws.send_text(json.dumps(
                            {"type": "error", "content": "Agent 正在运行中，请等待完成后再压缩"},
                            ensure_ascii=False,
                        ))
                        continue
                    if hasattr(agent, 'compress_context'):
                        result = await asyncio.to_thread(agent.compress_context)
                        await ws.send_text(json.dumps(
                            {"type": "compress_result", **result},
                            ensure_ascii=False,
                        ))
                    continue

                if msg_type == "confirm":
                    # Human-in-the-Loop: 转发用户确认/拒绝决策到 Agent
                    request_id = data.get("request_id", "")
                    decision = data.get("decision", "reject")
                    agent.handle_confirmation(request_id, decision)
                    continue

                # ── Session 管理 ──
                if msg_type == "session_create":
                    # 收尾当前 turn（如仍有未完成的组装）
                    _finalize_turn()
                    # 重置 Agent 并创建新会话
                    agent.reset()
                    sid, session = session_mgr.create_session()
                    _subscribe_session(sid)  # 声明本连接正在查看新会话
                    # 刷新会话列表
                    sessions = session_mgr.list_sessions()
                    await ws.send_text(json.dumps({
                        "type": "session_list",
                        "sessions": sessions,
                    }, ensure_ascii=False))
                    await ws.send_text(json.dumps({
                        "type": "session_created",
                        "session_id": sid,
                        "title": session.title,
                    }, ensure_ascii=False))
                    continue

                if msg_type == "session_switch":
                    target_id = data.get("session_id", "")
                    # 收尾当前会话
                    _finalize_turn()
                    # 加载目标会话
                    session = session_mgr.switch_session(target_id)
                    if not session:
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "content": f"会话 {target_id} 不存在",
                        }, ensure_ascii=False))
                        continue
                    _subscribe_session(target_id)  # 声明本连接正在查看目标会话

                    # 恢复 LLM 上下文到 Agent（渲染 turns 与上下文分离）
                    saved_msgs = session.llm_messages
                    if hasattr(agent, 'messages'):
                        # 保留 system prompt + 恢复历史消息
                        sys_msg = agent.messages[0] if agent.messages and agent.messages[0].get("role") == "system" else None
                        agent.messages = ([sys_msg] if sys_msg else []) + list(saved_msgs)
                    if hasattr(agent, '_total_tokens'):
                        agent._total_tokens = session.metadata.total_tokens
                    # 返回权威渲染 turns，前端直接载入（不再事件回放）
                    turns = session_mgr.get_turns(target_id)
                    logger.info(f"session_switched: session_id={target_id}, turns={len(turns)}")
                    await ws.send_text(json.dumps({
                        "type": "session_switched",
                        "session_id": target_id,
                        "turns": turns,
                        "metadata": session.metadata.to_dict(),
                    }, ensure_ascii=False))
                    continue

                if msg_type == "session_list":
                    sessions = session_mgr.list_sessions()
                    await ws.send_text(json.dumps({
                        "type": "session_list",
                        "sessions": sessions,
                    }, ensure_ascii=False))
                    continue

                if msg_type == "session_delete":
                    target_id = data.get("session_id", "")
                    ok = session_mgr.delete_session(target_id)
                    # 删除后刷新会话列表
                    sessions = session_mgr.list_sessions()
                    await ws.send_text(json.dumps({
                        "type": "session_list",
                        "sessions": sessions,
                    }, ensure_ascii=False))
                    await ws.send_text(json.dumps({
                        "type": "info",
                        "content": f"会话 {'已删除' if ok else '不存在'}: {target_id}",
                    }, ensure_ascii=False))
                    continue

                if msg_type == "session_rename":
                    target_id = data.get("session_id", "")
                    title = data.get("title", "")
                    ok = session_mgr.rename_session(target_id, title)
                    # 重命名后刷新会话列表
                    sessions = session_mgr.list_sessions()
                    await ws.send_text(json.dumps({
                        "type": "session_list",
                        "sessions": sessions,
                    }, ensure_ascii=False))
                    await ws.send_text(json.dumps({
                        "type": "info",
                        "content": f"会话标题 {'已更新' if ok else '更新失败'}",
                    }, ensure_ascii=False))
                    continue

                if msg_type == "info":
                    info_resp = {
                        "type": "info",
                        "model": cfg.model,
                        "workspace": agent.workspace,
                        "stream": cfg.stream,
                        "enable_thinking": cfg.enable_thinking,
                        "total_tokens": agent._total_tokens,
                    }
                    skills_mgr = getattr(agent, 'skills', None)
                    if skills_mgr:
                        skills_mgr.reload()
                        info_resp["skills"] = [s.to_summary() for s in skills_mgr.list_skills()]
                    await ws.send_text(json.dumps(info_resp, ensure_ascii=False))
                    continue

                if msg_type == "skill_list":
                    skills_mgr = agent.skills
                    skills_mgr.reload()
                    await ws.send_text(json.dumps({
                        "type": "skill_list",
                        "skills": [s.to_summary() for s in skills_mgr.list_skills()],
                    }, ensure_ascii=False))
                    continue

                if msg_type == "skill_enable":
                    skills_mgr = agent.skills
                    result = skills_mgr.enable(data.get("name", ""))
                    await ws.send_text(json.dumps({
                        "type": "skill_updated",
                        "result": result,
                    }, ensure_ascii=False))
                    continue

                if msg_type == "skill_disable":
                    skills_mgr = agent.skills
                    result = skills_mgr.disable(data.get("name", ""))
                    await ws.send_text(json.dumps({
                        "type": "skill_updated",
                        "result": result,
                    }, ensure_ascii=False))
                    continue

                if msg_type == "memory_list":
                    result = agent.memory.list_all(exclude_conversations=True)
                    await ws.send_text(json.dumps({
                        "type": "memory_list_result",
                        "result": result,
                    }, ensure_ascii=False))
                    continue

                if msg_type == "conversation_recent":
                    days = data.get("days", 2)
                    recent_sessions = session_store.get_recent_sessions(days)
                    # 汇总所有最近会话的 user/assistant 消息为扁平列表
                    history_msgs: list[dict[str, Any]] = []
                    for sess in recent_sessions:
                        for i, m in enumerate(sess.llm_messages):
                            role = m.get("role", "")
                            if role in ("user", "assistant"):
                                history_msgs.append({
                                    "id": f"hist-{sess.session_id}-{i}",
                                    "role": role,
                                    "content": m.get("content", ""),
                                    "events": [],
                                    "timestamp": int(sess.updated_at * 1000),
                                })
                    await ws.send_text(json.dumps({
                        "type": "conversation_history",
                        "messages": history_msgs,
                    }, ensure_ascii=False))
                    continue

                if msg_type != "message":
                    continue

                user_content = data.get("content", "").strip()
                if not user_content:
                    continue
                original_content = user_content

                # 处理上传文件：将解析的 Markdown 内容拼接到用户消息前
                files = data.get("files") or []
                if files:
                    file_sections = []
                    for f in files:
                        filename = f.get("filename", "unknown")
                        markdown = f.get("markdown", "").strip()
                        if markdown:
                            file_sections.append(f"## 文件: {filename}\n\n{markdown}")
                    if file_sections:
                        files_content = "\n\n---\n\n".join(file_sections)
                        user_content = f"# 用户上传的文件\n\n{files_content}\n\n---\n\n## 用户消息\n\n{original_content}"

                # 防止并发：上一个任务还在运行时拒绝新请求
                if agent_task and not agent_task.done():
                    await ws.send_text(json.dumps(
                        {"type": "error", "content": "Agent 正在处理中，请等待当前任务完成"},
                        ensure_ascii=False,
                    ))
                    continue

                # 需要活跃会话（由前端显式创建/切换）
                if not session_mgr.active_session_id:
                    await ws.send_text(json.dumps({
                        "type": "error",
                        "content": "请先选择或创建一个会话",
                    }, ensure_ascii=False))
                    continue

                # 直写 user turn（渲染态），仅保留文件元数据（不含 markdown 正文）
                file_meta = [
                    {"filename": f.get("filename", ""), "size": f.get("size")}
                    for f in files
                ]
                sid, _uid = session_mgr.append_user_turn(
                    session_mgr.active_session_id, original_content, file_meta
                )
                _subscribe_session(sid)  # 确保本连接已订阅当前会话（防御性）
                # 开启新的 assistant turn 组装器
                assembler = TurnAssembler(session_store, sid)

                # 后台任务运行 Agent
                logger.info(f"Agent 开始处理: {original_content[:50]}...")
                agent_task = asyncio.create_task(_run_agent(user_content))

        except WebSocketDisconnect:
            logger.info("WebSocket 连接断开")
        except Exception as e:
            import traceback
            traceback.print_exc()
            logger.error(f"WebSocket 异常: {e}")
        finally:
            # 取消 event_hub 订阅（连接级显示 sink）
            if viewing_sid:
                hub.unsubscribe(viewing_sid, conn_sink)
            # 停止心跳和事件发送协程
            heartbeat_task.cancel()
            await event_queue.put(None)
            sender_task.cancel()
            if agent_task and not agent_task.done():
                agent_task.cancel()
            # 收尾当前未完成的 turn
            _finalize_turn()
            agent.close()
            logger.info("WebSocket 会话清理完成")

    # ── SSH 终端 WebSocket 端点 ──

    @router.websocket("/ws/ssh")
    async def ws_ssh(ws: WebSocket) -> None:
        """独立的 SSH 终端 WebSocket 通道。"""
        # 首次调用时注册 FastAPI 主事件循环（确保 SSH 连接在同一循环中创建）
        ssh_state.set_main_loop(asyncio.get_running_loop())
        await ssh_ws_handler(ws, cfg)

    # ── 本地 PTY 终端 WebSocket 端点 ──

    @router.websocket("/ws/terminal")
    async def ws_terminal(ws: WebSocket) -> None:
        """本地 PTY 终端 WebSocket 通道。

        消息协议：
        - 创建: {"type": "create", "cwd": ".", "cols": 80, "rows": 24}
        - 输入: {"type": "input", "session_id": "xxx", "data": "ls\n"}
        - 调整: {"type": "resize", "session_id": "xxx", "cols": 120, "rows": 40}
        - 关闭: {"type": "close", "session_id": "xxx"}
        """
        await ws.accept()
        logger.info("本地终端 WebSocket 已连接")

        mgr = get_terminal_manager()
        loop = asyncio.get_running_loop()
        output_queue: asyncio.Queue[bytes] = asyncio.Queue()
        active_session_id: str | None = None

        async def send_output():
            """从队列读取 PTY 输出并发送到前端。"""
            while True:
                data = await output_queue.get()
                if not data:
                    # EOF
                    await ws.send_json({"type": "exit", "session_id": active_session_id})
                    break
                try:
                    await ws.send_json({
                        "type": "output",
                        "session_id": active_session_id,
                        "data": data.decode('utf-8', errors='replace'),
                    })
                except Exception:
                    break

        sender_task = asyncio.create_task(send_output())

        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                msg_type = msg.get("type", "")

                if msg_type == "create":
                    cwd = msg.get("cwd", workspace)
                    cols = msg.get("cols", 80)
                    rows = msg.get("rows", 24)
                    result = mgr.create_session(cwd=cwd, cols=cols, rows=rows)
                    if result.get("error"):
                        await ws.send_json({"type": "error", "message": result["error"]})
                    else:
                        active_session_id = result["session_id"]
                        session = mgr.get_session(active_session_id)
                        if session:
                            session.start_reader(loop, output_queue)
                        await ws.send_json({
                            "type": "session_created",
                            "session_id": active_session_id,
                            "pid": result.get("pid"),
                            "cwd": result.get("cwd"),
                            "shell": result.get("shell"),
                        })

                elif msg_type == "input":
                    sid = msg.get("session_id", active_session_id)
                    data = msg.get("data", "")
                    if sid:
                        mgr.write(sid, data)

                elif msg_type == "resize":
                    sid = msg.get("session_id", active_session_id)
                    cols = msg.get("cols", 80)
                    rows = msg.get("rows", 24)
                    if sid:
                        mgr.resize(sid, cols, rows)

                elif msg_type == "close":
                    sid = msg.get("session_id", active_session_id)
                    if sid:
                        mgr.close_session(sid)
                        await ws.send_json({"type": "closed", "session_id": sid})

        except WebSocketDisconnect:
            logger.info("本地终端 WebSocket 已断开")
        except Exception as e:
            logger.error(f"本地终端 WebSocket 异常: {e}", exc_info=True)
        finally:
            sender_task.cancel()
            if active_session_id:
                mgr.close_session(active_session_id)

    # ── 浏览器自动化 WebSocket 端点 ──

    @router.websocket("/ws/browser")
    async def ws_browser(ws: WebSocket) -> None:
        """独立的浏览器自动化 WebSocket 通道。"""
        await browser_ws_handler(ws, cfg)

    return router
