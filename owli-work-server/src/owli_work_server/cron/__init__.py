"""定时任务模块：SQLite 持久化的 cron 任务管理与调度。

提供以下能力：
- CronStore: 任务存储与 CRUD（基于 SQLite）
- TaskExecutor: 任务执行器（shell 命令 / agent 提示词）
- CronScheduler: 后台调度守护线程（自动执行到期任务）
- register_cron_tools: 注册 LLM Agent 工具供大模型调用
"""
from .store import CronStore, get_cron_store, reset_cron_store
from .scheduler import CronScheduler, get_scheduler, reset_scheduler
from .executor import TaskExecutor
from .tools import register_cron_tools

__all__ = [
    "CronStore",
    "get_cron_store",
    "reset_cron_store",
    "CronScheduler",
    "get_scheduler",
    "reset_scheduler",
    "TaskExecutor",
    "register_cron_tools",
]
