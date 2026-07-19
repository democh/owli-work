"""任务执行器：执行 shell 命令或 agent 提示词。

架构要点：
- shell 任务复用 tool/shell.py 的安全检查，独立 subprocess 执行
- agent 任务创建无头 Agent 实例（不绑定 WebSocket），等待完成后提取回复
- 所有执行结果统一返回 {success, output, error} 字典
"""
from __future__ import annotations

import logging
import os
import subprocess
import platform
from typing import Any

logger = logging.getLogger(__name__)

# Shell 执行超时（定时任务可能耗时较长）
_SHELL_TIMEOUT = 300

# 最大输出长度
_MAX_OUTPUT = 1024 * 1024  # 1MB


class TaskExecutor:
    """任务执行器（无状态，纯静态方法）。"""

    @staticmethod
    def execute(task: dict, workspace: str) -> dict[str, Any]:
        """执行任务，返回 {success, output, error}。

        Args:
            task: 任务记录，必须包含 task_type 和 command
            workspace: 工作空间路径

        Returns:
            {"success": bool, "output": str, "error": str}
        """
        task_type = task.get("task_type", "shell")
        command = task.get("command", "")
        task_name = task.get("name", "unknown")

        logger.info(f"[cron] 开始执行任务: {task_name} (type={task_type})")

        if task_type == "shell":
            return TaskExecutor._execute_shell(command, workspace)
        elif task_type == "agent":
            return TaskExecutor._execute_agent(command, workspace)
        else:
            return {
                "success": False,
                "output": "",
                "error": f"未知任务类型: {task_type}",
            }

    @staticmethod
    def _execute_shell(command: str, workspace: str) -> dict[str, Any]:
        """执行 shell 命令。

        复用 tool/shell.py 的安全检查，使用 subprocess 执行。
        """
        # 安全检查
        from ..tool.shell import check_shell_safety
        safety_err = check_shell_safety(command)
        if safety_err:
            return {"success": False, "output": "", "error": safety_err}

        # 检测 shell
        system = platform.system()
        if system == "Windows":
            shell_args = ["cmd.exe", "/c", command]
        else:
            shell_args = ["/bin/bash", "-c", command]

        try:
            result = subprocess.run(
                shell_args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_SHELL_TIMEOUT,
                cwd=workspace,
            )
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "output": "",
                "error": f"命令执行超时({_SHELL_TIMEOUT}s)",
            }
        except Exception as e:
            return {"success": False, "output": "", "error": str(e)}

        stdout = result.stdout or ""
        stderr = result.stderr or ""

        # 截断输出
        if len(stdout) > _MAX_OUTPUT:
            stdout = stdout[:_MAX_OUTPUT] + f"\n... (输出已截断，总长度 {len(result.stdout)} 字符)"
        if len(stderr) > _MAX_OUTPUT:
            stderr = stderr[:_MAX_OUTPUT] + f"\n... (输出已截断，总长度 {len(result.stderr)} 字符)"

        output = (
            f"exit_code={result.returncode}\n"
            f"--- stdout ---\n{stdout}\n"
            f"--- stderr ---\n{stderr}"
        )

        success = result.returncode == 0
        error = "" if success else f"exit_code={result.returncode}, stderr={stderr[:2000]}"

        return {"success": success, "output": output, "error": error}

    @staticmethod
    def _execute_agent(prompt: str, workspace: str) -> dict[str, Any]:
        """执行 agent 提示词任务。

        创建无头 Agent 实例，发送提示词，等待完成后提取回复。
        """
        try:
            from ..config import Config
            from ..agent import Agent

            # 加载环境配置
            config = Config.from_env()
            if not config.api_key:
                return {
                    "success": False,
                    "output": "",
                    "error": "未设置 LLM_API_KEY，无法执行 agent 任务",
                }

            # 创建无头 Agent（workspace 指向当前工作空间）
            agent = Agent(config, workspace=workspace)
            try:
                # 运行 agent
                agent.run(prompt)

                # 提取最终 assistant 回复
                reply = ""
                for m in reversed(agent.messages):
                    if m.get("role") == "assistant" and m.get("content"):
                        reply = m["content"]
                        break

                if not reply:
                    reply = "[Agent 未返回内容]"

                return {"success": True, "output": reply, "error": ""}
            finally:
                if hasattr(agent, "close"):
                    agent.close()

        except Exception as e:
            logger.warning(f"agent 任务执行失败: {e}", exc_info=True)
            return {"success": False, "output": "", "error": str(e)}
