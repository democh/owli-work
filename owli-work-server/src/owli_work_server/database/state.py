"""数据库多连接状态注册表：REST API 和 Agent tools 共享所有 DB 连接。

架构（同 ssh/state.py 模式）：
- 支持多个并发数据库连接（connection_id → DBConnection）
- 跟踪"活跃连接"（前端当前 Tab 对应的连接）
- 线程安全：Agent tools 在线程池中调用，REST 在 asyncio 事件循环中运行
"""
from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .connection import DBConnection

_connections: dict[str, "DBConnection"] = {}  # connection_id -> DBConnection
_active_id: str | None = None                  # 当前活跃连接 ID
_main_loop: asyncio.AbstractEventLoop | None = None  # FastAPI 主事件循环
_lock = threading.Lock()


# ── 主事件循环管理 ──

def set_main_loop(loop: asyncio.AbstractEventLoop) -> None:
    """设置 FastAPI 主事件循环（在 REST API 端点首次调用时设置）。"""
    global _main_loop
    with _lock:
        _main_loop = loop


def get_main_loop() -> asyncio.AbstractEventLoop | None:
    """获取 FastAPI 主事件循环。"""
    with _lock:
        return _main_loop


def register(conn: "DBConnection") -> None:
    """注册新数据库连接，自动设为活跃连接。"""
    global _active_id
    with _lock:
        _connections[conn.id] = conn
        _active_id = conn.id


def unregister(connection_id: str) -> None:
    """移除数据库连接。"""
    global _active_id
    with _lock:
        _connections.pop(connection_id, None)
        if _active_id == connection_id:
            alive = [cid for cid, c in _connections.items() if c.is_alive]
            _active_id = alive[0] if alive else None


def get(connection_id: str) -> "DBConnection | None":
    """根据 ID 获取连接。"""
    with _lock:
        return _connections.get(connection_id)


def get_active() -> "DBConnection | None":
    """获取当前活跃连接。"""
    with _lock:
        if _active_id:
            return _connections.get(_active_id)
        return None


def get_active_id() -> str | None:
    """获取当前活跃连接 ID。"""
    with _lock:
        return _active_id


def set_active(connection_id: str) -> None:
    """设置活跃连接。"""
    global _active_id
    with _lock:
        if connection_id in _connections:
            _active_id = connection_id


def list_connections() -> list[dict[str, Any]]:
    """列出所有连接摘要。"""
    with _lock:
        result = []
        for cid, c in _connections.items():
            result.append({
                "connection_id": cid,
                "db_type": c.db_type,
                "host": c._host,
                "port": c._port,
                "username": c._username,
                "database": c._database,
                "active": cid == _active_id,
                "alive": c.is_alive,
            })
        return result


def clear() -> None:
    """清除所有连接引用（不关闭连接）。"""
    global _active_id
    with _lock:
        _connections.clear()
        _active_id = None


def is_active() -> bool:
    """当前是否有任何活跃的数据库连接。"""
    with _lock:
        return any(c.is_alive for c in _connections.values())
