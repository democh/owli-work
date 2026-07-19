"""浏览器共享状态：tools.py 和 ws_handler.py 共享同一个浏览器会话。

解决问题：
- LLM 通过 tools.py 打开的浏览器，用户在面板中点击时 ws_handler.py 找不到会话
- 两套独立的 session/automation 变量导致"浏览器未启动"错误

架构：
- 所有浏览器操作共享同一个 session/automation/recorder
- 通过本模块的 getter/setter 统一管理
- ws_handler 的 browser_action 可复用 LLM 已创建的会话
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .session import BrowserSession
    from .automation import BrowserAutomation
    from .recorder import OperationRecorder

_session: BrowserSession | None = None
_automation: BrowserAutomation | None = None
_recorder: OperationRecorder | None = None
_lock = threading.Lock()


def get_session() -> BrowserSession | None:
    with _lock:
        return _session


def get_automation() -> BrowserAutomation | None:
    with _lock:
        return _automation


def get_recorder() -> OperationRecorder | None:
    with _lock:
        return _recorder


def set_session(session: BrowserSession | None) -> None:
    global _session
    with _lock:
        _session = session


def set_automation(automation: BrowserAutomation | None) -> None:
    global _automation
    with _lock:
        _automation = automation


def set_recorder(recorder: OperationRecorder | None) -> None:
    global _recorder
    with _lock:
        _recorder = recorder


def set_all(
    session: BrowserSession | None,
    automation: BrowserAutomation | None,
    recorder: OperationRecorder | None,
) -> None:
    """一次性设置所有共享状态（原子操作）。"""
    global _session, _automation, _recorder
    with _lock:
        _session = session
        _automation = automation
        _recorder = recorder


def clear_all() -> None:
    """清除所有共享状态。"""
    set_all(None, None, None)


def is_active() -> bool:
    """当前是否有活跃的浏览器会话。"""
    with _lock:
        return _session is not None and not _session.is_closed
