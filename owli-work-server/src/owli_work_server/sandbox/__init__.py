"""沙箱与安全模块。

提供文件快照、变更暂存审批、执行策略等安全机制。
"""
from .policy import ExecutionPolicy, get_execution_policy, set_execution_policy
from .pending import PendingChangeManager, get_pending_manager, init_pending_manager
from .snapshot import FileSnapshot, create_snapshot, restore_snapshot

__all__ = [
    "ExecutionPolicy",
    "get_execution_policy",
    "set_execution_policy",
    "PendingChangeManager",
    "get_pending_manager",
    "init_pending_manager",
    "FileSnapshot",
    "create_snapshot",
    "restore_snapshot",
]
