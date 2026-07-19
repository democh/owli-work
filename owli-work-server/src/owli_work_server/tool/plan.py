"""update_plan 工具：Codex 风格的模型自主计划管理。

模型在需要时调用此工具建立或更新计划，无需独立 Planner LLM 调用。
首次调用发射 plan_created 事件，后续调用发射 plan_update 事件。
前端复用现有 Flow/计划视图渲染，保持联动。
"""
from __future__ import annotations

import uuid
from typing import Any, Callable

from .base import Tool

# 事件回调类型
OnEvent = Callable[[dict[str, Any]], None]


class UpdatePlanTool(Tool):
    """让模型自主维护任务计划的轻量工具。

    - 首次调用 → 发射 plan_created 事件（创建计划视图）
    - 后续调用 → 发射 plan_update 事件（更新步骤状态）
    - 无额外 LLM 调用，纯本地状态管理
    """

    name = "update_plan"
    description = (
        "创建或更新任务计划。复杂任务建议先用此工具列出步骤并随进度更新状态。\n"
        "每个步骤包含 step（描述）和 status（pending/in_progress/completed）。\n"
        "首次调用创建计划，后续调用更新进度。\n"
        "简单任务可直接跳过此工具。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step": {
                            "type": "string",
                            "description": "步骤描述",
                        },
                        "status": {
                            "type": "string",
                            "enum": ["pending", "in_progress", "completed"],
                            "description": "步骤当前状态",
                        },
                    },
                    "required": ["step", "status"],
                },
                "description": "计划步骤列表（包含描述和状态）",
            },
        },
        "required": ["steps"],
    }

    def __init__(self, on_event: OnEvent | None = None) -> None:
        self._on_event = on_event
        self._plan_created = False

    def run(self, **kwargs: Any) -> str:
        steps_raw = kwargs.get("steps", [])
        if not steps_raw:
            return "Error: steps 参数不能为空"

        # 标准化步骤数据
        steps: list[dict[str, str]] = []
        for s in steps_raw:
            if isinstance(s, dict):
                step_desc = s.get("step", "").strip()
                if not step_desc:
                    continue
                status = s.get("status", "pending")
                if status not in ("pending", "in_progress", "completed"):
                    status = "pending"
                steps.append({"step": step_desc, "status": status})

        if not steps:
            return "Error: 无有效步骤"

        if not self._plan_created:
            # 首次调用 → plan_created 事件
            plan_id = f"plan-{uuid.uuid4().hex[:8]}"
            step_descs = [s["step"] for s in steps]
            if self._on_event:
                self._on_event({
                    "type": "plan_created",
                    "plan_id": plan_id,
                    "steps": step_descs,
                })
            self._plan_created = True
            return f"计划已创建（{len(steps)} 步）。请按计划执行，每完成一步后调用 update_plan 更新状态。"
        else:
            # 后续调用 → plan_update 事件
            if self._on_event:
                self._on_event({
                    "type": "plan_update",
                    "steps": steps,
                })
            completed = sum(1 for s in steps if s["status"] == "completed")
            total = len(steps)
            return f"计划已更新（{completed}/{total} 完成）。"


def register_plan_tool(registry, on_event: OnEvent | None = None) -> None:
    """注册 update_plan 工具到注册表。"""
    registry.register(UpdatePlanTool(on_event=on_event))
