"""浏览器事件总线：桥接 LLM 工具调用与 Browser WebSocket 客户端。

当 LLM 通过 tools.py 驱动浏览器时，事件需要同时推送到：
1. Chat WebSocket（通过 Agent 的 on_event 回调）
2. Browser WebSocket（通过此事件总线 -> 已订阅的客户端）

Browser WS 客户端连接时订阅，断开时取消订阅。

线程安全：publish() 可从任意线程调用（如 tools.py 的 _bg_loop），
通过 loop.call_soon_threadsafe() 确保事件安全地投递到正确的事件循环。
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

# 全局订阅者列表：每个元素是 (queue, event_loop) 元组
_subscribers: list[tuple[asyncio.Queue[dict[str, Any] | None], asyncio.AbstractEventLoop]] = []
_lock = threading.Lock()  # 线程安全锁，保护订阅者列表


def _safe_put(q: asyncio.Queue, event: dict[str, Any]) -> None:
    """安全地将事件放入队列（在目标事件循环中执行）。"""
    try:
        q.put_nowait(event)
    except asyncio.QueueFull:
        pass  # 丢帧，不阻塞


async def subscribe() -> asyncio.Queue[dict[str, Any] | None]:
    """订阅浏览器事件（由 browser WS handler 调用）。

    捕获当前运行的事件循环，确保跨线程 publish 能正确投递。
    """
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=512)
    loop = asyncio.get_running_loop()
    with _lock:
        _subscribers.append((queue, loop))
    logger.debug(f"Browser event subscriber added, total: {len(_subscribers)}")
    return queue


async def unsubscribe(queue: asyncio.Queue) -> None:
    """取消订阅。"""
    with _lock:
        _subscribers[:] = [(q, l) for q, l in _subscribers if q is not queue]
    logger.debug(f"Browser event subscriber removed, total: {len(_subscribers)}")


def publish(event: dict[str, Any]) -> None:
    """发布事件到所有订阅者（线程安全，可从任意线程调用）。

    使用 loop.call_soon_threadsafe() 将 put_nowait 调度到订阅者所在的
    事件循环中执行，确保 asyncio.Queue 消费者被正确唤醒。
    """
    with _lock:
        snapshot = _subscribers[:]
    for q, loop in snapshot:
        try:
            loop.call_soon_threadsafe(_safe_put, q, event)
        except RuntimeError:
            pass  # 事件循环已关闭，忽略


def publish_async(event: dict[str, Any]) -> None:
    """同 publish，语义别名，可从任何上下文调用。"""
    publish(event)


def subscriber_count() -> int:
    """当前订阅者数量。"""
    with _lock:
        return len(_subscribers)
