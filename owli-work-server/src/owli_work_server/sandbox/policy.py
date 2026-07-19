"""执行策略管理。

控制 Agent 文件修改和命令执行的安全级别：
- suggest: 所有文件修改先暂存，等待用户 Accept/Reject
- auto_edit: Agent 直接写入文件，但命令执行需确认
- full_auto: Agent 完全自动执行（文件修改 + 命令执行）
"""
from __future__ import annotations

import enum
import threading


class ExecutionPolicy(enum.Enum):
    """执行策略级别。"""
    SUGGEST = "suggest"       # 建议：文件修改先暂存，等用户确认
    AUTO_EDIT = "auto_edit"   # 自动编辑：Agent 直接写文件，命令需确认
    FULL_AUTO = "full_auto"   # 全自动：文件 + 命令都自动执行


# 命令白名单（full_auto 模式下允许自动执行的命令前缀）
COMMAND_WHITELIST = {
    "ls", "cat", "echo", "pwd", "grep", "find", "wc", "head", "tail",
    "sort", "uniq", "diff", "git", "python", "python3", "node", "npm",
    "pip", "uv", "ruff", "mypy", "eslint", "tsc", "pytest", "jest",
    "mkdir", "touch", "cp", "mv",
}

# 危险命令黑名单（任何模式下都需确认）
COMMAND_BLACKLIST = {
    "rm", "rmdir", "del", "format", "mkfs", "dd", "shutdown", "reboot",
    "kill", "killall", "pkill", "sudo", "su", "chmod", "chown",
}

# 路径安全正则（允许 Agent 修改的路径模式）
import re
SAFE_PATH_PATTERNS = [
    re.compile(r"^[a-zA-Z0-9_\-./]+$"),  # 基本安全路径
]
UNSAFE_PATH_PATTERNS = [
    re.compile(r"\.\./"),           # 目录穿越
    re.compile(r"^/etc/"),          # 系统目录
    re.compile(r"^/usr/"),
    re.compile(r"^/bin/"),
    re.compile(r"^/sbin/"),
    re.compile(r"^/System/"),       # macOS 系统
    re.compile(r"^/private/"),
]


_current_policy = ExecutionPolicy.AUTO_EDIT
_policy_lock = threading.Lock()


def get_execution_policy() -> ExecutionPolicy:
    """获取当前执行策略。"""
    with _policy_lock:
        return _current_policy


def set_execution_policy(policy: ExecutionPolicy) -> None:
    """设置执行策略。"""
    global _current_policy
    with _policy_lock:
        _current_policy = policy


def is_command_safe(command: str) -> tuple[bool, str]:
    """检查命令是否安全执行。

    Returns:
        (is_safe, reason)
    """
    cmd_parts = command.strip().split()
    if not cmd_parts:
        return False, "空命令"

    base_cmd = cmd_parts[0].split('/')[-1]  # 去掉路径前缀

    # 黑名单检查
    if base_cmd in COMMAND_BLACKLIST:
        return False, f"危险命令 '{base_cmd}' 需要用户确认"

    # 白名单检查
    if base_cmd in COMMAND_WHITELIST:
        return True, ""

    # 非白名单命令
    policy = get_execution_policy()
    if policy == ExecutionPolicy.FULL_AUTO:
        return True, ""  # full_auto 允许所有非黑名单命令
    return False, f"命令 '{base_cmd}' 不在白名单中，需要用户确认"


def is_path_safe(path: str) -> tuple[bool, str]:
    """检查文件路径是否安全修改。

    Returns:
        (is_safe, reason)
    """
    for pattern in UNSAFE_PATH_PATTERNS:
        if pattern.search(path):
            return False, f"路径 '{path}' 匹配不安全模式"
    return True, ""


def should_stage_file_change() -> bool:
    """当前策略下，文件修改是否应该先暂存（而非直接写入）。"""
    return get_execution_policy() == ExecutionPolicy.SUGGEST
