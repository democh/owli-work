"""SSH 会话：封装 asyncssh 连接与 PTY 交互。

对标 browser/session.py，提供：
- SSH 连接建立与认证
- PTY 交互式 shell（xterm-256color）
- 终端尺寸动态调整
- 键盘输入转发
- PTY 输出流式读取
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Callable, Awaitable

import asyncssh

logger = logging.getLogger(__name__)

# PTY 输出回调类型
OnOutput = Callable[[str], Awaitable[None] | None]


class SSHSession:
    """单个 SSH 连接会话，封装 asyncssh 交互。

    提供：
    - SSH 连接与认证（密码 / 密钥）
    - PTY 交互式 shell 启动
    - 终端尺寸动态调整
    - 输入/输出双向数据流
    """

    def __init__(
        self,
        host: str,
        port: int = 22,
        username: str = "root",
        password: str | None = None,
        key_path: str | None = None,
        connect_timeout: int = 15,
    ) -> None:
        self.id = str(uuid.uuid4())[:8]
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._key_path = key_path
        self._connect_timeout = connect_timeout
        self._conn: asyncssh.SSHClientConnection | None = None
        self._process: asyncssh.SSHClientProcess | None = None
        self._closed = False
        self._cols = 120
        self._rows = 40

        # 远程主机名（连接时获取，用于合成 prompt 显示）
        self._hostname = host

        # PTY 输出回调存储，供 pty_exec 发送命令显示到前端
        self._on_output: OnOutput | None = None

    @property
    def is_closed(self) -> bool:
        return self._closed

    # ── 连接 ──

    async def connect(self) -> None:
        """建立 SSH 连接并启动 PTY 交互式 shell。

        Raises:
            asyncssh.Error: SSH 连接失败
            asyncio.TimeoutError: 连接超时
        """
        connect_kwargs: dict[str, Any] = {
            "host": self._host,
            "port": self._port,
            "username": self._username,
            "connect_timeout": self._connect_timeout,
            "known_hosts": None,  # 不校验 known_hosts（开发环境）
        }

        # 认证方式：密钥优先，密码次之
        if self._key_path:
            connect_kwargs["client_keys"] = [self._key_path]
        elif self._password:
            connect_kwargs["password"] = self._password

        self._conn = await asyncssh.connect(**connect_kwargs)
        logger.info(f"SSH 连接已建立: {self._username}@{self._host}:{self._port}")

        # 启动 PTY 交互式 shell
        self._process = await self._conn.create_process(
            term_type="xterm-256color",
            term_size=(self._cols, self._rows),
        )

        # 获取远程真实主机名（用于合成 prompt，失败时回退到 host）
        try:
            r = await asyncio.wait_for(
                self._conn.run("hostname -s 2>/dev/null || hostname", check=False),
                timeout=5,
            )
            name = (r.stdout or "").strip()
            if name:
                self._hostname = name
        except Exception:
            pass

    # ── PTY 交互 ──

    async def resize(self, cols: int, rows: int) -> None:
        """调整 PTY 终端尺寸。"""
        if self._process:
            self._cols = cols
            self._rows = rows
            self._process.change_terminal_size(cols, rows)

    async def write(self, data: str) -> None:
        """向 PTY 写入用户输入（键盘数据，可能包含 ANSI 控制序列）。"""
        if self._process and self._process.stdin:
            self._process.stdin.write(data)

    async def read_output(self, on_data: OnOutput) -> None:
        """持续读取 PTY 输出并回调。

        阻塞调用，应在后台任务中运行。
        """
        if not self._process:
            return

        self._on_output = on_data

        try:
            while True:
                data = await self._process.stdout.read(4096)
                if not data:
                    break

                try:
                    result = on_data(data)
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as e:
                    logger.debug(f"SSH 输出回调异常: {e}")
        except Exception as e:
            if not self._closed:
                logger.warning(f"SSH 输出读取异常: {e}")

    async def pty_exec(self, command: str, timeout: int = 60) -> dict[str, Any]:
        """执行命令并在终端显示。

        通过分配 PTY 的独立通道执行命令：远程 shell 检测到 tty，
        输出与手动输入一致（多列格式 + 正确的 \r\n 换行）。
        单次执行，结构化结果返回 LLM，同时写入前端终端显示。

        Returns:
            {"success": bool, "stdout": str, "stderr": str, "exit_code": int}
        """
        if not self._conn or self._closed:
            return {
                "success": False,
                "stdout": "",
                "stderr": "SSH 未连接",
                "exit_code": -1,
            }

        # 分配 PTY 执行命令（远程 shell 使用当前终端列宽，输出多列格式且含 \r\n）
        output = ""
        exit_code = -1
        try:
            result = await asyncio.wait_for(
                self._conn.run(
                    command,
                    check=False,
                    term_type="xterm-256color",
                    term_size=(self._cols, self._rows),
                ),
                timeout=timeout,
            )
            output = result.stdout or ""
            exit_code = result.exit_status if result.exit_status is not None else 0
        except asyncio.TimeoutError:
            output = f"命令执行超时 ({timeout}s)"
        except Exception as e:
            output = str(e)

        # 写入前端终端显示（PTY 输出已含终端格式与 \r\n，直接写入）
        if self._on_output:
            # 后置 prompt 模型：命令回显复用上一个就绪 prompt（登录 prompt 或上条命令的收尾 prompt），
            # 输出结束后再补一个新的就绪 prompt，作为“执行完成”确认，同时充当下条命令的前置 prompt。
            prompt = f"{self._username}@{self._hostname} ~ % "
            # 命令可能为多行（含注释/换行），将内部 \n 归一化为 \r\n，避免回显阶梯错位
            cmd_display = command.replace("\r\n", "\n").replace("\n", "\r\n")
            display = f"{cmd_display}\r\n"
            if output:
                display += output
                if not output.endswith(("\n", "\r")):
                    display += "\r\n"
            display += prompt
            try:
                r = self._on_output(display)
                if asyncio.iscoroutine(r):
                    await r
            except Exception as e:
                logger.debug(f"pty_exec 发送显示异常: {e}")

        return {
            "success": exit_code == 0,
            "stdout": output,
            "stderr": "",
            "exit_code": exit_code,
        }

    async def exec_command(
        self, command: str, timeout: int = 60
    ) -> dict[str, Any]:
        """执行单条命令并返回结构化结果（独立通道，不走 PTY）。

        适用于 LLM Agent 工具调用：发送命令 → 等待完成 → 返回 stdout/stderr/exit_code。
        每次调用创建新的 SSH 通道，不影响交互式 PTY。

        Returns:
            {"success": bool, "stdout": str, "stderr": str, "exit_code": int}
        """
        if not self._conn or self._closed:
            return {
                "success": False,
                "stdout": "",
                "stderr": "SSH 未连接",
                "exit_code": -1,
            }

        try:
            result = await asyncio.wait_for(
                self._conn.run(command, check=False),
                timeout=timeout,
            )
            stdout = result.stdout or ""
            stderr = result.stderr or ""
            exit_code = result.exit_status or 0
            return {
                "success": exit_code == 0,
                "stdout": stdout,
                "stderr": stderr,
                "exit_code": exit_code,
            }
        except asyncio.TimeoutError:
            return {
                "success": False,
                "stdout": "",
                "stderr": f"命令执行超时 ({timeout}s)",
                "exit_code": -1,
            }
        except Exception as e:
            return {
                "success": False,
                "stdout": "",
                "stderr": str(e),
                "exit_code": -1,
            }

    async def get_exit_status(self) -> int | None:
        """获取远程 shell 退出码（仅在 shell 退出后有效）。"""
        if self._process:
            try:
                return self._process.exit_status
            except Exception:
                return None
        return None

    # ── 生命周期 ──

    async def close(self) -> None:
        """关闭 SSH 会话：关闭进程和连接。"""
        if self._closed:
            return
        self._closed = True

        if self._process:
            try:
                self._process.close()
                await self._process.wait_closed()
            except Exception:
                pass
            self._process = None

        if self._conn:
            try:
                self._conn.close()
                await self._conn.wait_closed()
            except Exception:
                pass
            self._conn = None

        logger.info(f"SSH 会话 {self.id} 已关闭")

    def is_alive(self) -> bool:
        """检查会话是否仍然有效。"""
        if self._closed:
            return False
        if self._conn is None:
            return False
        try:
            # 使用公共方法替代私有属性访问
            return not self._conn.is_closed()
        except Exception:
            return False
