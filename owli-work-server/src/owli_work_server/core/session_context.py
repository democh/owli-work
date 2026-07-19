"""会话上下文：通过 ContextVar 传播"当前正在执行的 session_id"。

工具事件源（filesystem / database / ssh）在工具 run 方法体（线程池 worker）中
读取当前 session_id，从而把事件通过 event_hub 路由到正确的会话，
而不再依赖模块级全局回调（会被多连接互相覆盖）。

传播机制：
- Web：ws_router 在 asyncio.to_thread(agent.run) 前 set_current(sid)，
  asyncio.to_thread 使用 copy_context() 复制上下文到 worker 线程，工具可读到。
- 渠道：channel 在同线程执行 agent.run，set_current(sid) 后直接可读。
"""
from __future__ import annotations

from contextvars import ContextVar, Token

_current_session_id: ContextVar[str | None] = ContextVar(
    "owli_current_session_id", default=None
)


def set_current(session_id: str | None) -> Token:
    """设置当前 session_id，返回可用于恢复的 Token。"""
    return _current_session_id.set(session_id)


def get_current() -> str | None:
    """读取当前 session_id（未设置时返回 None）。"""
    return _current_session_id.get()


def reset_current(token: Token) -> None:
    """恢复到 set_current 之前的值（可选使用）。"""
    try:
        _current_session_id.reset(token)
    except Exception:
        pass
