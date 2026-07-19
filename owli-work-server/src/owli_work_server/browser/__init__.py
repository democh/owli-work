"""浏览器自动化模块：基于 Playwright CDP 的页面操作、录制回放与实时监控。"""
from __future__ import annotations

from .manager import BrowserManager
from .session import BrowserSession
from .automation import BrowserAutomation
from .recorder import OperationRecorder, RecordedAction
from .replayer import OperationReplayer
from . import events as browser_events
from . import state as browser_state

__all__ = [
    "BrowserManager",
    "BrowserSession",
    "BrowserAutomation",
    "OperationRecorder",
    "RecordedAction",
    "OperationReplayer",
    "browser_events",
    "browser_state",
]
