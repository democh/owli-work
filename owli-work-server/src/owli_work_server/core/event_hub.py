"""进程级中央事件总线：按 session_id 路由事件到订阅的 sink。

解决"事件回调模块级全局单例"导致的多连接串台问题：
- 每个连接/执行体以 session_id 为键订阅一个 sink（事件消费者）。
- 事件源（Agent / 文件 / DB / SSH 工具）通过 emit(session_id, event) 发射。
- 仅推送给订阅了该 session 的 sink；无订阅者则直接丢弃
  （满足"渠道会话未被前端打开时不做实时联动"的需求）。

线程安全：内部用 threading.Lock 保护订阅表，emit 时先复制快照再回调，
避免持锁执行用户回调导致的死锁/阻塞。
"""
from __future__ import annotations

import threading
from typing import Any, Callable

# 事件消费者：接收单个事件字典
Sink = Callable[[dict[str, Any]], None]


class EventHub:
    """按 session_id 路由事件的进程级事件总线。"""

    def __init__(self) -> None:
        self._subs: dict[str, set[Sink]] = {}
        self._lock = threading.Lock()

    def subscribe(self, session_id: str, sink: Sink) -> None:
        """订阅指定 session 的事件。"""
        if not session_id or sink is None:
            return
        with self._lock:
            self._subs.setdefault(session_id, set()).add(sink)

    def unsubscribe(self, session_id: str, sink: Sink) -> None:
        """取消订阅指定 session 的事件。"""
        if not session_id or sink is None:
            return
        with self._lock:
            sinks = self._subs.get(session_id)
            if sinks is not None:
                sinks.discard(sink)
                if not sinks:
                    self._subs.pop(session_id, None)

    def has_subscribers(self, session_id: str) -> bool:
        """判断某 session 是否有订阅者（用于决定是否需要实时联动）。"""
        if not session_id:
            return False
        with self._lock:
            return bool(self._subs.get(session_id))

    def emit(self, session_id: str, event: dict[str, Any]) -> None:
        """向订阅了该 session 的所有 sink 推送事件；无订阅者则丢弃。"""
        if not session_id:
            return
        with self._lock:
            sinks = list(self._subs.get(session_id, ()))
        for sink in sinks:
            try:
                sink(event)
            except Exception:
                pass  # 单个 sink 失败不影响其它 sink 与事件源


# 进程级单例
_hub = EventHub()


def get_event_hub() -> EventHub:
    """获取进程级事件总线单例。"""
    return _hub
