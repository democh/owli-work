"""Shell 命令执行工具。"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

from .base import Tool
from .errors import command_failed_error, timeout_error
from .filesystem import get_workspace_root

# Shell 命令高危关键词
_SHELL_DANGER_PATTERNS = [
    "rm -rf", "rm -r /", "rmdir /s", "del /f /s",
    "mkfs", "dd if=", "shutdown", "reboot", "halt",
    ":(){ :|:& };:",  # fork bomb
    "chmod -R 777 /", "chown -R",
    "> /dev/sd",  # disk overwrite
]


def _detect_shell() -> tuple[str, str]:
    """检测当前系统可用的最佳 shell，返回 (shell 路径, shell 名称)。"""
    system = platform.system()
    if system == "Windows":
        for candidate in ("pwsh.exe", "powershell.exe", "cmd.exe"):
            path = shutil.which(candidate)
            if path:
                name = "pwsh" if candidate == "pwsh.exe" else (
                    "powershell" if candidate == "powershell.exe" else "cmd"
                )
                return path, name
        return "cmd.exe", "cmd"
    else:
        for candidate in ("/bin/bash", "/usr/bin/bash", "/bin/sh"):
            if Path(candidate).exists():
                name = "bash" if "bash" in candidate else "sh"
                return candidate, name
        return "/bin/sh", "sh"


def check_shell_safety(command: str, blacklist: list[str] | None = None) -> str | None:
    """Shell 命令安全检测：匹配黑名单和高危模式。返回 None 表示安全。"""
    cmd_lower = command.lower().strip()
    if blacklist:
        for pattern in blacklist:
            if pattern.lower() in cmd_lower:
                return f"Error: 命令被安全策略拦截（匹配黑名单: '{pattern}'）"
    for pattern in _SHELL_DANGER_PATTERNS:
        if pattern.lower() in cmd_lower:
            return f"Error: 检测到高危命令，拒绝执行（匹配: '{pattern}'）"
    return None


class RunShellTool(Tool):
    _SHELL_PATH, _SHELL_NAME = _detect_shell()

    name = "run_shell"
    description = (
        f"在 workspace 目录下执行 shell 命令，返回 stdout/stderr/exit_code（60s 超时，输出超 8000 字符截断）。"
        f"当前 shell: {_SHELL_NAME} ({platform.system()})"
    )
    parameters = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "要执行的命令（须匹配当前 shell 语法）"},
        },
        "required": ["command"],
    }

    def run(self, command: str) -> str:  # type: ignore[override]
        safety_err = check_shell_safety(command, getattr(self, '_blacklist', None))
        if safety_err:
            return safety_err

        # Bug-fix: 确保在 workspace 目录下执行命令
        cwd = get_workspace_root() or os.getcwd()
        
        if self._SHELL_NAME in ("pwsh", "powershell"):
            args = [self._SHELL_PATH, "-NoProfile", "-Command", command]
        elif self._SHELL_NAME == "cmd":
            args = [self._SHELL_PATH, "/c", command]
        else:
            args = [self._SHELL_PATH, "-c", command]

        try:
            timeout = int(os.getenv("SHELL_TIMEOUT", "60"))
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=cwd,  # Bug-fix: 设置工作目录为 workspace
            )
        except subprocess.TimeoutExpired:
            return timeout_error(f"run_shell: {command[:80]}", timeout).to_result_str()
        except Exception as e:  # noqa: BLE001
            return f"Error: {e}"

        # 限制输出大小，防止 OOM
        max_output = 1024 * 1024  # 1MB
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        if len(stdout) > max_output:
            stdout = stdout[:max_output] + f"\n... (输出已截断，总长度 {len(result.stdout)} 字符)"
        if len(stderr) > max_output:
            stderr = stderr[:max_output] + f"\n... (输出已截断，总长度 {len(result.stderr)} 字符)"

        # 非零退出码：返回结构化错误
        if result.returncode != 0:
            return command_failed_error(
                command=command,
                exit_code=result.returncode,
                stderr=stderr[:300],
                suggestion="check command output above for details",
            ).to_result_str() + f"\n--- stdout ---\n{stdout[:2000]}" if stdout else command_failed_error(
                command=command,
                exit_code=result.returncode,
                stderr=stderr[:300],
            ).to_result_str()

        output = (
            f"exit_code={result.returncode}\n"
            f"--- stdout ---\n{stdout}\n"
            f"--- stderr ---\n{stderr}"
        )
        return output if len(output) <= 8000 else output[:8000] + "\n...[已截断]"
