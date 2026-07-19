"""API 测试路由：项目管理、请求 CRUD、执行、编排、OpenAPI 导入。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ...api.project_store import get_project_store
from ...api.executor import get_executor
from ...api.openapi_parser import parse_openapi
from ...api.models import new_request, new_environment, new_sequence


def create_api_router() -> APIRouter:
    """创建 API 测试路由。"""
    router = APIRouter()

    # ── 项目 CRUD ──

    @router.get("/api/api/projects")
    async def list_projects() -> dict[str, Any]:
        return {"projects": get_project_store().list_projects()}

    @router.post("/api/api/projects")
    async def create_project(body: dict[str, Any]) -> dict[str, Any]:
        name = body.get("name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        project = get_project_store().create_project(
            name=name,
            base_url=body.get("base_url", ""),
            description=body.get("description", ""),
        )
        return project

    @router.get("/api/api/projects/{pid}")
    async def get_project(pid: str) -> dict[str, Any]:
        project = get_project_store().get_project(pid)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        return project

    @router.put("/api/api/projects/{pid}")
    async def update_project(pid: str, body: dict[str, Any]) -> dict[str, Any]:
        project = get_project_store().update_project_meta(pid, body)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        return project

    @router.delete("/api/api/projects/{pid}")
    async def delete_project(pid: str) -> dict[str, Any]:
        ok = get_project_store().delete_project(pid)
        if not ok:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"success": True, "id": pid}

    # ── 请求 CRUD ──

    @router.post("/api/api/projects/{pid}/requests")
    async def add_request(pid: str, body: dict[str, Any]) -> dict[str, Any]:
        req = body.get("request")
        if not req:
            # 支持「平铺」请求体：直接传 name/method/url/headers/body 等
            req = new_request()
            req.update(body)
        result = get_project_store().add_request(pid, req)
        if not result:
            raise HTTPException(status_code=404, detail="项目不存在")
        return result

    @router.put("/api/api/projects/{pid}/requests/{rid}")
    async def update_request(pid: str, rid: str, body: dict[str, Any]) -> dict[str, Any]:
        result = get_project_store().update_request(pid, rid, body)
        if not result:
            raise HTTPException(status_code=404, detail="请求不存在")
        return result

    @router.delete("/api/api/projects/{pid}/requests/{rid}")
    async def delete_request(pid: str, rid: str) -> dict[str, Any]:
        ok = get_project_store().delete_request(pid, rid)
        if not ok:
            raise HTTPException(status_code=404, detail="请求不存在")
        return {"success": True, "id": rid}

    # ── 编排 CRUD ──

    @router.post("/api/api/projects/{pid}/sequences")
    async def add_sequence(pid: str, body: dict[str, Any]) -> dict[str, Any]:
        seq = body.get("sequence")
        if not seq:
            # 支持「平铺」请求体：直接传 name/description/steps 等
            seq = new_sequence(body.get("name", "New Sequence"))
            seq.update(body)
        result = get_project_store().add_sequence(pid, seq)
        if not result:
            raise HTTPException(status_code=404, detail="项目不存在")
        return result

    @router.put("/api/api/projects/{pid}/sequences/{sid}")
    async def update_sequence(pid: str, sid: str, body: dict[str, Any]) -> dict[str, Any]:
        result = get_project_store().update_sequence(pid, sid, body)
        if not result:
            raise HTTPException(status_code=404, detail="编排不存在")
        return result

    @router.delete("/api/api/projects/{pid}/sequences/{sid}")
    async def delete_sequence(pid: str, sid: str) -> dict[str, Any]:
        ok = get_project_store().delete_sequence(pid, sid)
        if not ok:
            raise HTTPException(status_code=404, detail="编排不存在")
        return {"success": True, "id": sid}

    # ── 环境 CRUD ──

    @router.post("/api/api/projects/{pid}/environments")
    async def add_environment(pid: str, body: dict[str, Any]) -> dict[str, Any]:
        env = body.get("environment")
        if not env:
            env = new_environment(body.get("name", "dev"))
            env["variables"] = body.get("variables", {})
        result = get_project_store().add_environment(pid, env)
        if not result:
            raise HTTPException(status_code=404, detail="项目不存在")
        return result

    @router.put("/api/api/projects/{pid}/environments/{eid}")
    async def update_environment(pid: str, eid: str, body: dict[str, Any]) -> dict[str, Any]:
        result = get_project_store().update_environment(pid, eid, body)
        if not result:
            raise HTTPException(status_code=404, detail="环境不存在")
        return result

    @router.delete("/api/api/projects/{pid}/environments/{eid}")
    async def delete_environment(pid: str, eid: str) -> dict[str, Any]:
        ok = get_project_store().delete_environment(pid, eid)
        if not ok:
            raise HTTPException(status_code=404, detail="环境不存在")
        return {"success": True, "id": eid}

    # ── 请求执行 ──

    @router.post("/api/api/execute")
    async def execute_request(body: dict[str, Any]) -> dict[str, Any]:
        """执行单个 HTTP 请求。

        body: { request, variables?, base_url? }
        """
        request = body.get("request")
        if not request:
            raise HTTPException(status_code=400, detail="缺少 request 参数")
        variables = body.get("variables", {})
        base_url = body.get("base_url", "")
        result = await get_executor().execute(request, variables, base_url)
        return result

    @router.post("/api/api/run")
    async def run_sequence(body: dict[str, Any]) -> dict[str, Any]:
        """执行编排序列。

        body: { project_id, sequence_id, environment_id?, inputs? }
        inputs: 调用编排时传入的参数，会合并到变量池
        """
        project_id = body.get("project_id")
        sequence_id = body.get("sequence_id")
        env_id = body.get("environment_id")
        run_inputs = body.get("inputs", {})

        if not project_id or not sequence_id:
            raise HTTPException(status_code=400, detail="缺少 project_id 或 sequence_id")

        project = get_project_store().get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")

        sequence = None
        for seq in project.get("sequences", []):
            if seq.get("id") == sequence_id:
                sequence = seq
                break
        if not sequence:
            raise HTTPException(status_code=404, detail="编排不存在")

        results = await get_executor().run_sequence(sequence, project, env_id, run_inputs)
        return {"results": results}

    # ── OpenAPI 导入 ──

    @router.post("/api/api/import")
    async def import_openapi(body: dict[str, Any]) -> dict[str, Any]:
        """导入 OpenAPI 文档。

        body: { project_id, content, format? }
        """
        project_id = body.get("project_id")
        content = body.get("content", "")
        fmt = body.get("format", "auto")

        if not project_id:
            raise HTTPException(status_code=400, detail="缺少 project_id")
        if not content.strip():
            raise HTTPException(status_code=400, detail="文档内容为空")

        try:
            requests = parse_openapi(content, fmt)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        added = get_project_store().add_requests_batch(project_id, requests)
        return {"imported": len(added), "requests": added}

    return router
