"""本地 PTY 终端模块。

提供本地终端会话管理，支持多终端、调整大小等操作。
"""
from .pty_manager import TerminalManager, get_terminal_manager

__all__ = [
    "TerminalManager",
    "get_terminal_manager",
]
