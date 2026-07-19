"""技能管理路由。

包含：技能列表、详情、创建、启用/禁用、删除等端点。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ...skill import SkillManager


def create_skills_router(shared_skills: SkillManager) -> APIRouter:
    """创建技能管理路由。"""
    router = APIRouter()

    @router.get("/api/skills")
    async def list_skills() -> dict[str, Any]:
        """列出所有技能。"""
        shared_skills.reload()
        return {
            "skills": [s.to_summary() for s in shared_skills.list_skills()],
            "total": shared_skills.count(),
            "active": shared_skills.active_count(),
        }

    @router.get("/api/skills/{name}")
    async def get_skill(name: str) -> dict[str, Any]:
        """获取技能详情。"""
        skill = shared_skills.get_skill(name)
        if not skill:
            return {"error": f"技能 '{name}' 不存在"}
        return {
            "name": skill.name,
            "description": skill.description,
            "enabled": skill.enabled,
            "triggers": skill.triggers,
            "instructions": skill.instructions,
            "updated": skill.updated,
        }

    @router.post("/api/skills")
    async def create_skill(body: dict[str, Any]) -> dict[str, Any]:
        """创建新技能。"""
        result = shared_skills.create(
            name=body.get("name", ""),
            description=body.get("description", ""),
            instructions=body.get("instructions", ""),
            triggers=body.get("triggers", ""),
        )
        return {"result": result}

    @router.post("/api/skills/{name}/enable")
    async def enable_skill(name: str) -> dict[str, Any]:
        """启用技能。"""
        return {"result": shared_skills.enable(name)}

    @router.post("/api/skills/{name}/disable")
    async def disable_skill(name: str) -> dict[str, Any]:
        """禁用技能。"""
        return {"result": shared_skills.disable(name)}

    @router.delete("/api/skills/{name}")
    async def delete_skill(name: str) -> dict[str, Any]:
        """删除技能。"""
        return {"result": shared_skills.delete(name)}

    return router
