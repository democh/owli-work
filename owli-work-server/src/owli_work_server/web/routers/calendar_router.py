"""日历行程操作路由。

提供行程事件的 CRUD 与搜索 REST API。
端点前缀：/api/calendar
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ...schedule.store import get_schedule_store


def create_calendar_router(workspace: str) -> APIRouter:
    """创建日历行程操作路由。

    Args:
        workspace: 工作空间路径，用于初始化 ScheduleStore 单例
    """
    # 初始化 ScheduleStore 单例
    get_schedule_store(workspace)
    router = APIRouter()

    @router.get("/api/calendar/events")
    async def list_events(start: str | None = None, end: str | None = None,
                          category: str | None = None) -> dict[str, Any]:
        """查询时间范围内的行程。

        Query params:
            start: ISO8601 起始时间（含）
            end: ISO8601 结束时间（不含）
            category: 按分类过滤
        """
        try:
            store = get_schedule_store()
            events = store.list_events(start=start, end=end, category=category)
            return {"success": True, "count": len(events), "events": events}
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"查询行程失败: {e}")

    @router.post("/api/calendar/events")
    async def create_event(body: dict[str, Any]) -> dict[str, Any]:
        """创建行程事件。"""
        title = (body.get("title") or "").strip()
        if not title:
            raise HTTPException(status_code=400, detail="title 不能为空")
        start_time = (body.get("start_time") or "").strip()
        if not start_time:
            raise HTTPException(status_code=400, detail="start_time 不能为空")
        try:
            store = get_schedule_store()
            record = store.add_event(body)
            return {"success": True, "event": record}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"创建行程失败: {e}")

    @router.get("/api/calendar/events/{event_id}")
    async def get_event(event_id: str) -> dict[str, Any]:
        """获取单个行程。"""
        store = get_schedule_store()
        event = store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail=f"行程不存在: {event_id}")
        return {"success": True, "event": event}

    @router.put("/api/calendar/events/{event_id}")
    async def update_event(event_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """更新行程。"""
        try:
            store = get_schedule_store()
            updated = store.update_event(event_id, body)
            if updated is None:
                raise HTTPException(status_code=404, detail=f"行程不存在: {event_id}")
            return {"success": True, "event": updated}
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"更新行程失败: {e}")

    @router.delete("/api/calendar/events/{event_id}")
    async def delete_event(event_id: str) -> dict[str, Any]:
        """删除行程。"""
        store = get_schedule_store()
        ok = store.delete_event(event_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"行程不存在: {event_id}")
        return {"success": True, "deleted": event_id}

    @router.get("/api/calendar/search")
    async def search_events(q: str = "") -> dict[str, Any]:
        """搜索行程（标题+描述模糊匹配）。"""
        if not q.strip():
            raise HTTPException(status_code=400, detail="搜索关键词 q 不能为空")
        store = get_schedule_store()
        events = store.search_events(q)
        return {"success": True, "count": len(events), "events": events}

    return router
