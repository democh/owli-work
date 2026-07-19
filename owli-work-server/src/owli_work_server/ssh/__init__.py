"""SSH 远程终端模块。

提供基于 asyncssh 的交互式 SSH 终端能力，通过 WebSocket 与前端 xterm.js 实时通信。
同时提供 LLM Agent 工具（ssh_connect/ssh_exec/ssh_disconnect）供大模型调用。
"""
from .tools import register_ssh_tools
from .ssh_connection_store import get_ssh_connection_store

__all__ = ["register_ssh_tools", "get_ssh_connection_store"]
