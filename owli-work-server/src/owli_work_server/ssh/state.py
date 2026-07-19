"""SSH 多会话状态注册表：ws_handler 和 Agent tools 共享所有 SSH 会话。

架构：
- 支持多个并发 SSH 会话（session_id → SSHSession）
- 跟踪"活跃会话"（前端当前 Tab 对应的会话）
- 存储 FastAPI 主事件循环引用，确保 SSH 连接和 PTY 均在同一循环中创建
- 线程安全：Agent tools 在线程池中调用，ws_handler 在 asyncio 事件循环中运行
"""
from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .session import SSHSession

_sessions: dict[str, "SSHSession"] = {}  # session_id -> SSHSession
_active_id: str | None = None            # 当前活跃会话 ID
_main_loop: asyncio.AbstractEventLoop | None = None  # FastAPI 主事件循环
_lock = threading.Lock()


# ── 主事件循环管理 ──

def set_main_loop(loop: asyncio.AbstractEventLoop) -> None:
    """设置 FastAPI 主事件循环（在 WebSocket 端点首次调用时设置）。"""
    global _main_loop
    with _lock:
        _main_loop = loop


def get_main_loop() -> asyncio.AbstractEventLoop | None:
    """获取 FastAPI 主事件循环。"""
    with _lock:
        return _main_loop


# ── 多会话注册表 ──

def register(session: "SSHSession") -> None:
    """注册新 SSH 会话。自动设为活跃会话。"""
    global _active_id
    with _lock:
        _sessions[session.id] = session
        _active_id = session.id


def unregister(session_id: str) -> None:
    """移除 SSH 会话。"""
    global _active_id
    with _lock:
        _sessions.pop(session_id, None)
        if _active_id == session_id:
            # 切到其他活跃会话或 None
            alive = [sid for sid, s in _sessions.items() if not s.is_closed]
            _active_id = alive[0] if alive else None


def get(session_id: str) -> "SSHSession | None":
    """根据 ID 获取会话。"""
    with _lock:
        return _sessions.get(session_id)


def get_active() -> "SSHSession | None":
    """获取当前活跃会话。"""
    with _lock:
        if _active_id:
            return _sessions.get(_active_id)
        return None


def get_active_id() -> str | None:
    """获取当前活跃会话 ID。"""
    with _lock:
        return _active_id


def set_active(session_id: str) -> None:
    """设置活跃会话。"""
    global _active_id
    with _lock:
        if session_id in _sessions:
            _active_id = session_id


def list_sessions() -> list[dict[str, Any]]:
    """列出所有会话摘要。"""
    with _lock:
        result = []
        for sid, s in _sessions.items():
            result.append({
                "session_id": sid,
                "host": s._host,
                "port": s._port,
                "username": s._username,
                "active": sid == _active_id,
                "alive": not s.is_closed,
            })
        return result


def get_all_alive() -> list["SSHSession"]:
    """获取所有存活的会话。"""
    with _lock:
        return [s for s in _sessions.values() if not s.is_closed]


def clear() -> None:
    """清除所有会话引用（不关闭连接）。"""
    global _active_id
    with _lock:
        _sessions.clear()
        _active_id = None


def is_active() -> bool:
    """当前是否有任何活跃的 SSH 会话。"""
    with _lock:
        return any(not s.is_closed for s in _sessions.values())


# ── 兼容旧 API（供迁移过渡期使用）──

def get_session() -> "SSHSession | None":
    """兼容旧 API：获取活跃会话。"""
    return get_active()


def get_conn_loop() -> asyncio.AbstractEventLoop | None:
    """兼容旧 API：返回主事件循环。"""
    return get_main_loop()
