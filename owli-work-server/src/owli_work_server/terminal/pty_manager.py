"""本地 PTY 终端管理器。

使用 Python 内置 pty 模块创建伪终端会话，
支持多会话、输入输出流、调整终端大小。
"""
from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import pty
import select
import struct
import termios
import threading
from typing import Any

logger = logging.getLogger(__name__)


class TerminalSession:
    """单个终端会话。"""

    def __init__(self, session_id: str, master_fd: int, pid: int, cwd: str) -> None:
        self.session_id = session_id
        self.master_fd = master_fd
        self.pid = pid
        self.cwd = cwd
        self._closed = False
        self._output_queue: asyncio.Queue[bytes] | None = None
        self._read_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def start_reader(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[bytes]) -> None:
        """启动读取线程，将 PTY 输出推送到异步队列。"""
        self._loop = loop
        self._output_queue = queue
        self._read_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._read_thread.start()

    def _read_loop(self) -> None:
        """在独立线程中读取 PTY 输出。"""
        try:
            while not self._closed:
                try:
                    rlist, _, _ = select.select([self.master_fd], [], [], 0.1)
                    if rlist:
                        data = os.read(self.master_fd, 65536)
                        if not data:
                            break
                        if self._loop and self._output_queue:
                            # 线程安全地将数据放入异步队列
                            self._loop.call_soon_threadsafe(
                                self._output_queue.put_nowait, data
                            )
                except OSError:
                    break
        except Exception as e:
            logger.error(f"终端读取线程异常: {e}")
        finally:
            # 发送 EOF 信号
            if self._loop and self._output_queue:
                try:
                    self._loop.call_soon_threadsafe(self._output_queue.put_nowait, b"")
                except Exception:
                    pass

    def write(self, data: bytes) -> None:
        """向终端写入数据。"""
        if not self._closed:
            try:
                os.write(self.master_fd, data)
            except OSError as e:
                logger.warning(f"终端写入失败: {e}")

    def resize(self, cols: int, rows: int) -> None:
        """调整终端大小。"""
        if not self._closed:
            try:
                # TIOCSWINSZ: (rows, cols, xpixel, ypixel)
                winsize = struct.pack("HHHH", rows, cols, 0, 0)
                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
            except OSError as e:
                logger.warning(f"终端调整大小失败: {e}")

    def close(self) -> None:
        """关闭终端会话。"""
        if self._closed:
            return
        self._closed = True
        try:
            os.close(self.master_fd)
        except OSError:
            pass
        # 确保子进程退出
        try:
            os.kill(self.pid, 9)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass

    @property
    def is_alive(self) -> bool:
        """检查终端进程是否存活。"""
        if self._closed:
            return False
        try:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            return pid == 0  # 0 表示仍在运行
        except (ChildProcessError, OSError):
            return False


class TerminalManager:
    """终端会话管理器。"""

    def __init__(self) -> None:
        self._sessions: dict[str, TerminalSession] = {}
        self._counter = 0
        self._lock = threading.Lock()

    def create_session(
        self,
        cwd: str | None = None,
        cols: int = 80,
        rows: int = 24,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """创建新的终端会话。

        Args:
            cwd: 工作目录，默认当前目录
            cols: 终端列数
            rows: 终端行数
            env: 额外环境变量

        Returns:
            dict with session_id and initial info
        """
        cwd = cwd or os.getcwd()

        # 准备环境变量
        child_env = os.environ.copy()
        child_env["TERM"] = "xterm-256color"
        child_env["COLUMNS"] = str(cols)
        child_env["LINES"] = str(rows)
        if env:
            child_env.update(env)

        # 确定默认 shell
        shell = os.environ.get("SHELL", "/bin/bash")

        try:
            # 创建 PTY
            master_fd, slave_fd = pty.openpty()

            # 设置终端大小
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)

            # fork 子进程
            pid = os.fork()
            if pid == 0:
                # 子进程
                os.close(master_fd)
                os.setsid()

                # 设置控制终端
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

                # 重定向 stdin/stdout/stderr
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)

                # 切换工作目录
                try:
                    os.chdir(cwd)
                except OSError:
                    pass

                # 执行 shell
                os.execvpe(shell, [shell, "-l"], child_env)
                # execvpe 不返回
                os._exit(1)
            else:
                # 父进程
                os.close(slave_fd)

                with self._lock:
                    self._counter += 1
                    session_id = f"term-{self._counter}-{pid}"

                session = TerminalSession(session_id, master_fd, pid, cwd)
                with self._lock:
                    self._sessions[session_id] = session

                logger.info(f"终端会话已创建: {session_id} (pid={pid}, cwd={cwd})")
                return {
                    "session_id": session_id,
                    "pid": pid,
                    "cwd": cwd,
                    "shell": shell,
                }

        except Exception as e:
            logger.error(f"创建终端会话失败: {e}", exc_info=True)
            return {"error": str(e)}

    def write(self, session_id: str, data: str) -> dict[str, Any]:
        """向终端写入数据。"""
        session = self._sessions.get(session_id)
        if not session:
            return {"error": "会话不存在"}
        session.write(data.encode('utf-8'))
        return {"success": True}

    def resize(self, session_id: str, cols: int, rows: int) -> dict[str, Any]:
        """调整终端大小。"""
        session = self._sessions.get(session_id)
        if not session:
            return {"error": "会话不存在"}
        session.resize(cols, rows)
        return {"success": True}

    def close_session(self, session_id: str) -> dict[str, Any]:
        """关闭终端会话。"""
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if not session:
            return {"error": "会话不存在"}
        session.close()
        logger.info(f"终端会话已关闭: {session_id}")
        return {"success": True}

    def get_session(self, session_id: str) -> TerminalSession | None:
        """获取终端会话。"""
        return self._sessions.get(session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        """列出所有活跃的终端会话。"""
        result = []
        for sid, session in self._sessions.items():
            if session.is_alive:
                result.append({
                    "session_id": sid,
                    "pid": session.pid,
                    "cwd": session.cwd,
                })
            else:
                # 清理已退出的会话
                with self._lock:
                    self._sessions.pop(sid, None)
        return result

    def cleanup(self) -> None:
        """清理所有终端会话。"""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()


# ── 全局单例 ──

_terminal_manager: TerminalManager | None = None


def get_terminal_manager() -> TerminalManager:
    """获取全局终端管理器单例。"""
    global _terminal_manager
    if _terminal_manager is None:
        _terminal_manager = TerminalManager()
    return _terminal_manager
