"""定时任务管理 Agent 工具。

提供六个工具供 LLM Agent 调用：
- cron_create_task: 创建定时任务
- cron_list_tasks: 列出所有任务
- cron_update_task: 更新任务
- cron_delete_task: 删除任务
- cron_run_task: 立即执行任务
- cron_toggle_task: 启用/禁用任务

工具返回 JSON 字符串，便于 LLM 解析。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from .store import get_cron_store
from .scheduler import get_scheduler

logger = logging.getLogger(__name__)


def _json(data: Any) -> str:
    """序列化为 JSON 字符串（确保中文不转义）。"""
    return json.dumps(data, ensure_ascii=False, default=str)


class CronCreateTaskTool(Tool):
    """创建定时任务。"""

    name = "cron_create_task"
    description = (
        "创建一个定时任务（cron job）。\n"
        "task_type 取值：\n"
        "  - 'shell': 执行 shell 命令（如备份数据库、清理临时文件）\n"
        "  - 'agent': 发送提示词给 AI Agent 自主完成任务（如搜索资料并生成报告）\n"
        "schedule 格式：\n"
        "  - 标准5字段 cron 表达式（分 时 日 月 周），如 '0 9 * * *' = 每天9点\n"
        "  - 特殊别名：@hourly（每小时）、@daily（每天0点）、@weekly（每周日0点）、@monthly（每月1日0点）\n"
        "  - 一次性任务（is_once=true）时传 ISO8601 时间，如 '2026-07-06T15:00:00'\n"
        "command: shell 命令或 agent 提示词文本。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "任务名称（必填），简短描述任务目的",
            },
            "task_type": {
                "type": "string",
                "enum": ["shell", "agent"],
                "description": "任务类型（必填）：shell 执行命令，agent 让AI自主完成",
            },
            "schedule": {
                "type": "string",
                "description": (
                    "调度表达式（必填）。cron格式如 '0 9 * * *'（每天9点），"
                    "或别名 @hourly/@daily/@weekly/@monthly。"
                    "一次性任务传 ISO8601 时间如 '2026-07-06T15:00:00'"
                ),
            },
            "command": {
                "type": "string",
                "description": "shell 命令或 agent 提示词（必填）",
            },
            "description": {
                "type": "string",
                "description": "任务详细描述（可选）",
            },
            "is_once": {
                "type": "boolean",
                "description": "是否一次性任务（默认 false）。一次性任务执行成功后自动禁用",
            },
        },
        "required": ["name", "task_type", "schedule", "command"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            store = get_cron_store()
            record = store.add_task(kwargs)
            return _json({"success": True, "task": record})
        except ValueError as e:
            return _json({"success": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_create_task 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"创建任务失败: {e}"})


class CronListTasksTool(Tool):
    """列出所有定时任务。"""

    name = "cron_list_tasks"
    description = (
        "列出所有定时任务。\n"
        "可选 enabled_only=true 仅显示启用的任务。\n"
        "返回任务列表（含 id、名称、类型、调度、状态、下次执行时间等）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "enabled_only": {
                "type": "boolean",
                "description": "仅显示启用的任务（默认 false，显示全部）",
            },
        },
    }

    def run(self, **kwargs: Any) -> str:
        try:
            enabled_only = kwargs.get("enabled_only", False)
            store = get_cron_store()
            tasks = store.list_tasks(enabled_only=enabled_only)
            return _json({"success": True, "count": len(tasks), "tasks": tasks})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_list_tasks 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"查询任务失败: {e}"})


class CronUpdateTaskTool(Tool):
    """更新定时任务。"""

    name = "cron_update_task"
    description = (
        "更新已有定时任务的信息。只需传入需要修改的字段。\n"
        "可更新字段：name, description, task_type, schedule, is_once, command。\n"
        "修改 schedule 或 is_once 后会自动重新计算下次执行时间。\n"
        "可通过 cron_list_tasks 查到 task_id。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "任务 ID（必填）",
            },
            "name": {"type": "string", "description": "新任务名称"},
            "task_type": {
                "type": "string",
                "enum": ["shell", "agent"],
                "description": "新任务类型",
            },
            "schedule": {
                "type": "string",
                "description": "新调度表达式",
            },
            "command": {
                "type": "string",
                "description": "新 shell 命令或 agent 提示词",
            },
            "description": {"type": "string", "description": "新描述"},
            "is_once": {"type": "boolean", "description": "是否一次性任务"},
        },
        "required": ["task_id"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            task_id = kwargs.pop("task_id")
            if not task_id:
                return _json({"success": False, "error": "task_id 不能为空"})
            store = get_cron_store()
            updated = store.update_task(task_id, kwargs)
            if updated is None:
                return _json({"success": False, "error": f"任务不存在: {task_id}"})
            return _json({"success": True, "task": updated})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_update_task 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"更新任务失败: {e}"})


class CronDeleteTaskTool(Tool):
    """删除定时任务。"""

    name = "cron_delete_task"
    description = (
        "删除指定定时任务（同时删除其执行历史）。\n"
        "可通过 cron_list_tasks 查到 task_id。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "任务 ID（必填）",
            },
        },
        "required": ["task_id"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            task_id = kwargs.get("task_id", "")
            if not task_id:
                return _json({"success": False, "error": "task_id 不能为空"})
            store = get_cron_store()
            ok = store.delete_task(task_id)
            if not ok:
                return _json({"success": False, "error": f"任务不存在: {task_id}"})
            return _json({"success": True, "deleted": task_id})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_delete_task 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"删除任务失败: {e}"})


class CronRunTaskTool(Tool):
    """立即执行定时任务。"""

    name = "cron_run_task"
    description = (
        "立即执行指定定时任务（不等待调度周期触发）。\n"
        "执行完成后返回执行结果（输出和错误信息）。\n"
        "注意：agent 类型任务可能耗时较长（依赖 LLM 响应）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "任务 ID（必填）",
            },
        },
        "required": ["task_id"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            task_id = kwargs.get("task_id", "")
            if not task_id:
                return _json({"success": False, "error": "task_id 不能为空"})
            scheduler = get_scheduler()
            result = scheduler.run_now(task_id)
            return _json(result)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_run_task 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"执行任务失败: {e}"})


class CronToggleTaskTool(Tool):
    """启用/禁用定时任务。"""

    name = "cron_toggle_task"
    description = (
        "启用或禁用指定定时任务。\n"
        "禁用的任务不会被调度器执行，但保留在数据库中可随时恢复。\n"
        "启用时会重新计算下次执行时间。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "任务 ID（必填）",
            },
            "enabled": {
                "type": "boolean",
                "description": "true=启用，false=禁用（必填）",
            },
        },
        "required": ["task_id", "enabled"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            task_id = kwargs.get("task_id", "")
            enabled = kwargs.get("enabled")
            if not task_id:
                return _json({"success": False, "error": "task_id 不能为空"})
            if enabled is None:
                return _json({"success": False, "error": "enabled 不能为空"})
            store = get_cron_store()
            updated = store.toggle_task(task_id, bool(enabled))
            if updated is None:
                return _json({"success": False, "error": f"任务不存在: {task_id}"})
            return _json({"success": True, "task": updated})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"cron_toggle_task 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"切换任务状态失败: {e}"})


def register_cron_tools(
    registry: ToolRegistry, workspace: str | None = None
) -> None:
    """注册定时任务工具到工具注册表。

    Args:
        registry: 工具注册表
        workspace: 工作空间路径（用于初始化 CronStore 单例）
    """
    # 初始化 store 单例
    get_cron_store(workspace)
    registry.register(CronCreateTaskTool())
    registry.register(CronListTasksTool())
    registry.register(CronUpdateTaskTool())
    registry.register(CronDeleteTaskTool())
    registry.register(CronRunTaskTool())
    registry.register(CronToggleTaskTool())
