"""SSH 连接历史管理路由。

提供 SSH 连接配置的保存、列表、删除 REST API 端点。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ...ssh.ssh_connection_store import get_ssh_connection_store


def create_ssh_router() -> APIRouter:
    """创建 SSH 连接历史管理路由。"""
    router = APIRouter()

    @router.post("/api/ssh/connections/save")
    async def ssh_connections_save(body: dict[str, Any]) -> dict[str, Any]:
        """保存 SSH 连接配置（不含密码）。"""
        store = get_ssh_connection_store()
        try:
            return store.save(body)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"保存失败: {e}")

    @router.get("/api/ssh/connections/list")
    async def ssh_connections_list() -> dict[str, Any]:
        """列出所有保存的 SSH 连接配置。"""
        store = get_ssh_connection_store()
        return {"connections": store.list()}

    @router.post("/api/ssh/connections/delete")
    async def ssh_connections_delete(body: dict[str, Any]) -> dict[str, Any]:
        """删除保存的 SSH 连接配置。"""
        conn_id = body.get("id", "").strip()
        if not conn_id:
            raise HTTPException(status_code=400, detail="连接 ID 不能为空")

        store = get_ssh_connection_store()
        try:
            return store.delete(conn_id)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    return router
