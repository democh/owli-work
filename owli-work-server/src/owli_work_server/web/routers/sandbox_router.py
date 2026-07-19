"""沙箱与变更审批 REST API 路由。

提供变更暂存审批、执行策略管理、文件快照等端点。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...sandbox import (
    ExecutionPolicy,
    get_execution_policy,
    set_execution_policy,
    get_pending_manager,
)


class SetPolicyRequest(BaseModel):
    policy: str  # suggest / auto_edit / full_auto


def create_sandbox_router() -> APIRouter:
    """创建沙箱 API 路由。"""
    router = APIRouter()

    # ── 执行策略 ──

    @router.get("/api/sandbox/policy")
    async def get_policy() -> dict[str, Any]:
        return {"policy": get_execution_policy().value}

    @router.post("/api/sandbox/policy")
    async def set_policy(req: SetPolicyRequest) -> dict[str, Any]:
        try:
            policy = ExecutionPolicy(req.policy)
        except ValueError:
            raise HTTPException(400, f"无效的策略: {req.policy}")
        set_execution_policy(policy)
        return {"policy": policy.value}

    # ── 变更审批 ──

    @router.get("/api/changes/pending")
    async def list_pending_changes() -> dict[str, Any]:
        mgr = get_pending_manager()
        changes = mgr.list_pending()
        return {"changes": changes, "total": len(changes)}

    @router.get("/api/changes/{change_id}")
    async def get_change(change_id: str) -> dict[str, Any]:
        mgr = get_pending_manager()
        change = mgr.get_change(change_id)
        if not change:
            raise HTTPException(404, "变更不存在")
        return change

    @router.post("/api/changes/{change_id}/accept")
    async def accept_change(change_id: str) -> dict[str, Any]:
        mgr = get_pending_manager()
        result = mgr.accept_change(change_id)
        if result.get("error"):
            raise HTTPException(400, result["error"])
        return result

    @router.post("/api/changes/{change_id}/reject")
    async def reject_change(change_id: str) -> dict[str, Any]:
        mgr = get_pending_manager()
        result = mgr.reject_change(change_id)
        if result.get("error"):
            raise HTTPException(400, result["error"])
        return result

    @router.post("/api/changes/accept-all")
    async def accept_all_changes() -> dict[str, Any]:
        mgr = get_pending_manager()
        return mgr.accept_all()

    @router.post("/api/changes/reject-all")
    async def reject_all_changes() -> dict[str, Any]:
        mgr = get_pending_manager()
        return mgr.reject_all()

    return router
