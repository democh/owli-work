"""并行任务 REST API 路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from ...session.task_manager import get_task_manager, TaskStatus


class CreateTaskRequest(BaseModel):
    prompt: str
    branch_name: str | None = None


class UpdateTaskRequest(BaseModel):
    status: str | None = None
    result: str | None = None
    error: str | None = None


def create_task_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/tasks")
    async def list_tasks(status: str | None = None) -> dict[str, Any]:
        mgr = get_task_manager()
        tasks = mgr.list_tasks(status=status)
        return {"tasks": tasks, "count": len(tasks)}

    @router.post("/api/tasks")
    async def create_task(req: CreateTaskRequest) -> dict[str, Any]:
        mgr = get_task_manager()
        return mgr.create_task(prompt=req.prompt, branch_name=req.branch_name)

    @router.get("/api/tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        mgr = get_task_manager()
        task = mgr.get_task(task_id)
        if not task:
            return {"error": "任务不存在"}
        return task

    @router.patch("/api/tasks/{task_id}")
    async def update_task(task_id: str, req: UpdateTaskRequest) -> dict[str, Any]:
        mgr = get_task_manager()
        status = TaskStatus(req.status) if req.status else None
        return mgr.update_task(task_id, status=status, result=req.result, error=req.error)

    @router.get("/api/tasks/{task_id}/diff")
    async def get_task_diff(task_id: str) -> dict[str, Any]:
        mgr = get_task_manager()
        return mgr.get_task_diff(task_id)

    @router.post("/api/tasks/{task_id}/merge")
    async def merge_task(task_id: str) -> dict[str, Any]:
        mgr = get_task_manager()
        return mgr.merge_task(task_id)

    @router.post("/api/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str) -> dict[str, Any]:
        mgr = get_task_manager()
        return mgr.cancel_task(task_id)

    return router
