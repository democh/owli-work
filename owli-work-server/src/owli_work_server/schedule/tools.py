"""日历行程管理 Agent 工具。

提供四个工具供 LLM Agent 调用：
- calendar_add_event: 添加行程
- calendar_list_events: 查询行程
- calendar_update_event: 更新行程
- calendar_delete_event: 删除行程

工具返回 JSON 字符串，便于 LLM 解析。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from .store import get_schedule_store

logger = logging.getLogger(__name__)


def _json(data: Any) -> str:
    """序列化为 JSON 字符串（确保中文不转义）。"""
    return json.dumps(data, ensure_ascii=False, default=str)


def _default_range() -> tuple[str, str]:
    """返回本周的起止时间（周一到周日）。"""
    today = datetime.now()
    # 周一=0
    start_of_week = today - timedelta(days=today.weekday())
    start = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=7)
    return start.isoformat(), end.isoformat()


class CalendarAddEventTool(Tool):
    """添加行程事件。"""

    name = "calendar_add_event"
    description = (
        "添加一条行程到日历。\n"
        "时间格式：ISO8601（如 2026-07-06T15:00:00）。\n"
        "请将用户说的相对时间（如『明天下午3点』、『下周一』）换算为具体的 ISO8601 时间。\n"
        "category 可选值：work（工作）、personal（个人）、important（重要）、other（其他）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "行程标题（必填）",
            },
            "start_time": {
                "type": "string",
                "description": "起始时间，ISO8601 格式（必填），如 2026-07-06T15:00:00",
            },
            "end_time": {
                "type": "string",
                "description": "结束时间，ISO8601 格式（可选）。全天事件可不填",
            },
            "all_day": {
                "type": "boolean",
                "description": "是否全天事件（默认 false）",
            },
            "description": {
                "type": "string",
                "description": "行程描述（可选）",
            },
            "location": {
                "type": "string",
                "description": "地点（可选）",
            },
            "category": {
                "type": "string",
                "enum": ["work", "personal", "important", "other"],
                "description": "分类（默认 other）",
            },
        },
        "required": ["title", "start_time"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            store = get_schedule_store()
            record = store.add_event(kwargs)
            return _json({"success": True, "event": record})
        except ValueError as e:
            return _json({"success": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"calendar_add_event 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"添加行程失败: {e}"})


class CalendarListEventsTool(Tool):
    """查询行程列表。"""

    name = "calendar_list_events"
    description = (
        "查询日历中的行程列表。\n"
        "不传 start_date/end_date 时默认查询本周行程。\n"
        "时间格式：ISO8601 日期或时间（如 2026-07-01 或 2026-07-01T00:00:00）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "start_date": {
                "type": "string",
                "description": "查询起始日期，ISO8601 格式（可选，默认本周一）",
            },
            "end_date": {
                "type": "string",
                "description": "查询结束日期，ISO8601 格式（可选，默认本周日）",
            },
            "category": {
                "type": "string",
                "enum": ["work", "personal", "important", "other"],
                "description": "按分类过滤（可选）",
            },
        },
    }

    def run(self, **kwargs: Any) -> str:
        try:
            start = kwargs.get("start_date")
            end = kwargs.get("end_date")
            category = kwargs.get("category")
            if not start or not end:
                start, end = _default_range()
            store = get_schedule_store()
            events = store.list_events(start=start, end=end, category=category)
            return _json({"success": True, "count": len(events), "events": events})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"calendar_list_events 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"查询行程失败: {e}"})


class CalendarUpdateEventTool(Tool):
    """更新行程。"""

    name = "calendar_update_event"
    description = (
        "更新已有行程的信息。只需传入需要修改的字段。\n"
        "可通过 calendar_list_events 查到 event_id。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "event_id": {
                "type": "string",
                "description": "行程 ID（必填）",
            },
            "title": {"type": "string", "description": "新标题"},
            "start_time": {"type": "string", "description": "新起始时间，ISO8601"},
            "end_time": {"type": "string", "description": "新结束时间，ISO8601"},
            "all_day": {"type": "boolean", "description": "是否全天事件"},
            "description": {"type": "string", "description": "新描述"},
            "location": {"type": "string", "description": "新地点"},
            "category": {
                "type": "string",
                "enum": ["work", "personal", "important", "other"],
                "description": "新分类",
            },
        },
        "required": ["event_id"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            event_id = kwargs.pop("event_id")
            if not event_id:
                return _json({"success": False, "error": "event_id 不能为空"})
            store = get_schedule_store()
            updated = store.update_event(event_id, kwargs)
            if updated is None:
                return _json({"success": False, "error": f"行程不存在: {event_id}"})
            return _json({"success": True, "event": updated})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"calendar_update_event 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"更新行程失败: {e}"})


class CalendarDeleteEventTool(Tool):
    """删除行程。"""

    name = "calendar_delete_event"
    description = "删除指定行程。可通过 calendar_list_events 查到 event_id。"
    parameters = {
        "type": "object",
        "properties": {
            "event_id": {
                "type": "string",
                "description": "行程 ID（必填）",
            },
        },
        "required": ["event_id"],
    }

    def run(self, **kwargs: Any) -> str:
        try:
            event_id = kwargs.get("event_id", "")
            if not event_id:
                return _json({"success": False, "error": "event_id 不能为空"})
            store = get_schedule_store()
            ok = store.delete_event(event_id)
            if not ok:
                return _json({"success": False, "error": f"行程不存在: {event_id}"})
            return _json({"success": True, "deleted": event_id})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"calendar_delete_event 失败: {e}", exc_info=True)
            return _json({"success": False, "error": f"删除行程失败: {e}"})


def register_schedule_tools(registry: ToolRegistry, workspace: str | None = None) -> None:
    """注册日历行程工具到工具注册表。

    Args:
        registry: 工具注册表
        workspace: 工作空间路径（用于初始化 ScheduleStore 单例）
    """
    # 初始化 store 单例
    get_schedule_store(workspace)
    registry.register(CalendarAddEventTool())
    registry.register(CalendarListEventsTool())
    registry.register(CalendarUpdateEventTool())
    registry.register(CalendarDeleteEventTool())
