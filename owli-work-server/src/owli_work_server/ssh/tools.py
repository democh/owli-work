"""SSH 工具：注册到 Agent ToolRegistry，供 LLM 在对话中调用。

提供三个工具：
- ssh_connect: 连接远程 SSH 服务器（支持多会话）
- ssh_exec: 在 SSH 会话中执行命令并返回结果
- ssh_disconnect: 断开指定或全部 SSH 连接

架构要点：
- 与面板共享所有 SSH 会话（通过 ssh/state.py 注册表）
- SSH 操作统一在 FastAPI 主事件循环中执行（解决 asyncssh 跨循环问题）
- exec_command 使用独立通道，不干扰面板的 PTY 交互
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from .session import SSHSession
from . import state as ssh_state
from .ssh_connection_store import get_ssh_connection_store

logger = logging.getLogger(__name__)

# ── 后台事件循环（fallback：主循环不可用时使用）──
_bg_loop: asyncio.AbstractEventLoop | None = None
_bg_thread: threading.Thread | None = None
_bg_lock = threading.Lock()

# Bug-39: 独立线程池，避免阻塞 Agent 事件循环
_ssh_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_ssh_executor() -> ThreadPoolExecutor:
    """获取 SSH 工具专用的线程池（懒创建，复用）。"""
    global _ssh_executor
    with _executor_lock:
        if _ssh_executor is None or _ssh_executor._broken:
            _ssh_executor = ThreadPoolExecutor(
                max_workers=4,
                thread_name_prefix="ssh-tool",
            )
        return _ssh_executor

# Agent 事件回调
_on_ssh_event: Callable[[dict[str, Any]], None] | None = None


def _ensure_bg_loop() -> asyncio.AbstractEventLoop:
    """后台事件循环（仅在 FastAPI 主循环不可用时 fallback）。"""
    global _bg_loop, _bg_thread
    with _bg_lock:
        if _bg_loop is None or _bg_loop.is_closed():
            _bg_loop = asyncio.new_event_loop()
            _bg_thread = threading.Thread(
                target=_bg_loop.run_forever,
                name="ssh-tools-bg-loop",
                daemon=True,
            )
            _bg_thread.start()
            logger.info("SSH 工具后台事件循环已启动（fallback）")
        return _bg_loop


def _get_exec_loop() -> asyncio.AbstractEventLoop:
    """获取执行 SSH 操作的事件循环。

    优先使用 FastAPI 主事件循环（确保 PTY 可被 ws_handler 读取），
    仅在主循环不可用时 fallback 到后台循环。
    """
    main_loop = ssh_state.get_main_loop()
    if main_loop and not main_loop.is_closed():
        return main_loop
    return _ensure_bg_loop()


def _run_async(coro, timeout: float = 120) -> Any:
    """将异步协程提交到正确的事件循环同步执行。

    Bug-39: 通过独立线程池执行，避免阻塞 Agent 的事件循环。
    如果 Agent 事件循环忙碌，SSH 操作仍可在独立线程中等待结果。
    """
    def _inner() -> Any:
        loop = _get_exec_loop()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        return future.result(timeout=timeout)

    executor = _get_ssh_executor()
    return executor.submit(_inner).result(timeout=timeout + 5)


def _emit(event: dict[str, Any]) -> None:
    """发射 SSH 工具事件：优先按当前 session_id 通过事件总线路由（连接级隔离），
    仅在无会话上下文（如 CLI）时回退到已注册的全局回调。
    """
    from ..core import get_event_hub, session_context
    sid = session_context.get_current()
    if sid:
        get_event_hub().emit(sid, event)
        return
    if _on_ssh_event:
        try:
            _on_ssh_event(event)
        except Exception:
            pass


# ── 工具类 ──


class SSHConnectTool(Tool):
    """连接远程 SSH 服务器。"""

    name = "ssh_connect"
    description = (
        "连接远程 SSH 服务器。支持密码和密钥认证。"
        "连接成功后可使用 ssh_exec 执行命令。"
        "支持同时连接多台服务器，每个连接有独立的 session_id。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "host": {
                "type": "string",
                "description": "SSH 服务器地址（IP 或域名）",
            },
            "port": {
                "type": "integer",
                "description": "SSH 端口号，默认 22",
            },
            "username": {
                "type": "string",
                "description": "登录用户名，默认 root",
            },
            "password": {
                "type": "string",
                "description": "登录密码（与 key_path 二选一）",
            },
            "key_path": {
                "type": "string",
                "description": "SSH 私钥路径（如 ~/.ssh/id_rsa），与 password 二选一",
            },
        },
        "required": ["host"],
    }

    def run(
        self,
        host: str,
        port: int = 22,
        username: str = "root",
        password: str = "",
        key_path: str = "",
        **kwargs: Any,
    ) -> str:
        if not host.strip():
            return "Error: host 不能为空"

        # 检查是否已有相同目标的活跃连接（复用）
        for s_info in ssh_state.list_sessions():
            if s_info["alive"] and s_info["host"] == host and s_info["port"] == port and s_info["username"] == username:
                session = ssh_state.get(s_info["session_id"])
                if session:
                    ssh_state.set_active(session.id)
                    return json.dumps({
                        "success": True,
                        "detail": f"已复用现有 SSH 连接: {username}@{host}:{port}",
                        "session_id": session.id,
                    }, ensure_ascii=False)

        # 建立新连接
        session = SSHSession(
            host=host.strip(),
            port=port,
            username=username.strip(),
            password=password or None,
            key_path=key_path.strip() or None,
        )

        try:
            _run_async(session.connect(), timeout=30)
        except Exception as e:
            return json.dumps({
                "success": False,
                "detail": f"SSH 连接失败: {e}",
            }, ensure_ascii=False)

        # 注册到多会话注册表
        ssh_state.register(session)

        # 连接成功后自动保存连接配置（含密码）
        try:
            get_ssh_connection_store().save({
                "host": host.strip(),
                "port": port,
                "username": username.strip(),
                "key_path": key_path.strip(),
                "auth_mode": "key" if key_path.strip() else "password",
                "password": password,
            })
        except Exception:
            pass  # 保存失败不影响连接

        _emit({
            "type": "ssh_tool_connected",
            "host": host,
            "username": username,
            "session_id": session.id,
        })

        return json.dumps({
            "success": True,
            "detail": f"SSH 连接成功: {username}@{host}:{port}",
            "session_id": session.id,
        }, ensure_ascii=False)


class SSHExecTool(Tool):
    """在 SSH 会话中执行命令。"""

    name = "ssh_exec"
    description = (
        "在已连接的 SSH 会话中执行命令，返回 stdout、stderr 和 exit_code。"
        "每条命令独立执行（非交互式），适合运行部署脚本、查看日志、管理服务等。"
        "如尚未连接，请先调用 ssh_connect。"
        "可通过 session_id 指定在哪个会话中执行（可选，默认用活跃会话）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "要执行的 shell 命令",
            },
            "timeout": {
                "type": "integer",
                "description": "命令超时时间（秒），默认 60",
            },
            "session_id": {
                "type": "string",
                "description": "目标 SSH 会话 ID（可选，默认用当前活跃会话）",
            },
        },
        "required": ["command"],
    }

    def run(self, command: str, timeout: int = 60, session_id: str = "", **kwargs: Any) -> str:
        if not command.strip():
            return "Error: command 不能为空"

        # 根据 session_id 或使用活跃会话
        if session_id:
            session = ssh_state.get(session_id)
        else:
            session = ssh_state.get_active()

        if not session or session.is_closed:
            return json.dumps({
                "success": False,
                "detail": "SSH 未连接，请先调用 ssh_connect",
                "stdout": "",
                "stderr": "",
                "exit_code": -1,
            }, ensure_ascii=False)

        _emit({
            "type": "ssh_tool_exec",
            "command": command,
            "host": session._host,
            "session_id": session.id,
        })

        try:
            result = _run_async(
                session.pty_exec(command, timeout=timeout),
                timeout=timeout + 10,
            )
        except Exception as e:
            return json.dumps({
                "success": False,
                "detail": f"命令执行异常: {e}",
                "stdout": "",
                "stderr": str(e),
                "exit_code": -1,
            }, ensure_ascii=False)

        # 截断过长输出
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        max_len = 8000
        if len(stdout) > max_len:
            stdout = stdout[:max_len] + f"\n...[stdout 已截断，共 {len(result['stdout'])} 字符]"
        if len(stderr) > max_len:
            stderr = stderr[:max_len] + f"\n...[stderr 已截断，共 {len(result['stderr'])} 字符]"

        output = {
            "success": result.get("success", False),
            "exit_code": result.get("exit_code", -1),
            "stdout": stdout,
            "stderr": stderr,
        }

        _emit({
            "type": "ssh_tool_result",
            "command": command,
            "exit_code": output["exit_code"],
            "session_id": session.id,
            "preview": stdout[:200] if stdout else stderr[:200],
        })

        return json.dumps(output, ensure_ascii=False)


class SSHListConnectionsTool(Tool):
    """查询已保存的 SSH 连接历史。"""

    name = "ssh_list_connections"
    description = (
        "查询已保存的 SSH 连接历史列表。"
        "返回所有曾经连接过并保存的 SSH 服务器信息（主机、端口、用户名、认证方式等）。"
        "可用于查看有哪些可用的 SSH 服务器，然后选择目标调用 ssh_connect 连接。"
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    def run(self, **kwargs: Any) -> str:
        store = get_ssh_connection_store()
        connections = store.list()
        return json.dumps({
            "success": True,
            "count": len(connections),
            "connections": connections,
        }, ensure_ascii=False)


class SSHDisconnectTool(Tool):
    """断开 SSH 连接。"""

    name = "ssh_disconnect"
    description = "断开指定或全部 SSH 连接并释放资源。"
    parameters = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "要断开的会话 ID（可选，不指定则断开当前活跃会话）",
            },
        },
    }

    def run(self, session_id: str = "", **kwargs: Any) -> str:
        if session_id:
            session = ssh_state.get(session_id)
        else:
            session = ssh_state.get_active()

        if not session:
            return json.dumps({
                "success": True,
                "detail": "无活跃的 SSH 连接",
            }, ensure_ascii=False)

        host = session._host
        username = session._username
        sid = session.id

        try:
            _run_async(session.close(), timeout=10)
        except Exception:
            pass
        ssh_state.unregister(sid)

        _emit({
            "type": "ssh_tool_disconnected",
            "host": host,
            "username": username,
            "session_id": sid,
        })

        return json.dumps({
            "success": True,
            "detail": f"SSH 连接已断开: {username}@{host}",
            "session_id": sid,
        }, ensure_ascii=False)


# ── 注册入口 ──

def register_ssh_tools(
    registry: ToolRegistry,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """注册所有 ssh_* 工具到 Agent 的 ToolRegistry。"""
    global _on_ssh_event
    _on_ssh_event = on_event

    registry.register(SSHConnectTool())
    registry.register(SSHExecTool())
    registry.register(SSHDisconnectTool())
    registry.register(SSHListConnectionsTool())
    logger.info("ssh_* 工具已注册 (4 个)")
