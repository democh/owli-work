"""API 测试 Agent 工具：供 LLM 在对话中调用 API 测试能力。

提供六个工具：
- api_list_projects: 列出所有 API 项目
- api_get_project: 获取项目详情（含请求、环境、编排）
- api_list_requests: 列出项目中的所有请求
- api_list_environments: 列出项目中的所有环境
- api_execute_request: 执行单个 API 请求
- api_run_sequence: 执行编排序列

架构要点：
- 通过 ProjectStore 读写项目数据（JSON 文件持久化）
- 通过 ApiExecutor 执行 HTTP 请求（基于 httpx）
- 工具在线程池中调用，异步协程通过 _run_async 提交到事件循环
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any

from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from .project_store import get_project_store
from .executor import get_executor

logger = logging.getLogger(__name__)

# ── 后台事件循环 ─
_bg_loop: asyncio.AbstractEventLoop | None = None
_bg_thread: threading.Thread | None = None
_bg_lock = threading.Lock()


def _ensure_bg_loop() -> asyncio.AbstractEventLoop:
    """后台事件循环（懒创建）。"""
    global _bg_loop, _bg_thread
    with _bg_lock:
        if _bg_loop is None or _bg_loop.is_closed():
            _bg_loop = asyncio.new_event_loop()
            _bg_thread = threading.Thread(
                target=_bg_loop.run_forever,
                name="api-tools-bg-loop",
                daemon=True,
            )
            _bg_thread.start()
            logger.info("API 工具后台事件循环已启动")
        return _bg_loop


def _run_async(coro, timeout: float = 60) -> Any:
    """将异步协程提交到事件循环同步执行。"""
    loop = _ensure_bg_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result(timeout=timeout)


def _json(data: Any) -> str:
    """序列化为 JSON 字符串（确保中文不转义）。"""
    return json.dumps(data, ensure_ascii=False, default=str)


# ── 工具类 ──


class ApiListProjectsTool(Tool):
    """列出所有 API 项目。"""

    name = "api_list_projects"
    description = (
        "列出所有 API 测试项目。返回项目名称、base_url、请求数量等摘要信息。"
        "获取项目详情（含请求列表、环境等）需调用 api_get_project。"
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    def run(self, **kwargs: Any) -> str:
        store = get_project_store()
        projects = store.list_projects()
        return _json({
            "success": True,
            "count": len(projects),
            "projects": projects,
        })


class ApiGetProjectTool(Tool):
    """获取项目详情。"""

    name = "api_get_project"
    description = (
        "获取指定 API 项目的完整详情，包含所有请求、环境、编排序列。"
        "可通过 api_list_projects 获取项目 ID。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {
                "type": "string",
                "description": "项目 ID（必填），可通过 api_list_projects 获取",
            },
        },
        "required": ["project_id"],
    }

    def run(self, **kwargs: Any) -> str:
        project_id = kwargs.get("project_id", "")
        if not project_id:
            return _json({"success": False, "error": "project_id 不能为空"})
        store = get_project_store()
        project = store.get_project(project_id)
        if not project:
            return _json({"success": False, "error": f"项目不存在: {project_id}"})
        # 返回摘要，避免过大
        summary = {
            "id": project.get("id"),
            "name": project.get("name"),
            "description": project.get("description"),
            "base_url": project.get("base_url"),
            "request_count": len(project.get("requests", [])),
            "sequence_count": len(project.get("sequences", [])),
            "environment_count": len(project.get("environments", [])),
            "requests": [
                {
                    "id": r.get("id"),
                    "name": r.get("name"),
                    "method": r.get("method"),
                    "url": r.get("url"),
                }
                for r in project.get("requests", [])
            ],
            "sequences": [
                {
                    "id": s.get("id"),
                    "name": s.get("name"),
                    "step_count": len(s.get("steps", [])),
                }
                for s in project.get("sequences", [])
            ],
            "environments": [
                {
                    "id": e.get("id"),
                    "name": e.get("name"),
                    "variable_count": len(e.get("variables", {})),
                }
                for e in project.get("environments", [])
            ],
        }
        return _json({"success": True, "project": summary})


class ApiListRequestsTool(Tool):
    """列出项目中的所有请求。"""

    name = "api_list_requests"
    description = (
        "列出指定 API 项目中的所有请求。返回每个请求的 ID、名称、方法、URL。"
        "获取请求完整配置（headers/body/auth/assertions 等）需调用 api_get_project。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {
                "type": "string",
                "description": "项目 ID（必填）",
            },
        },
        "required": ["project_id"],
    }

    def run(self, **kwargs: Any) -> str:
        project_id = kwargs.get("project_id", "")
        if not project_id:
            return _json({"success": False, "error": "project_id 不能为空"})
        store = get_project_store()
        project = store.get_project(project_id)
        if not project:
            return _json({"success": False, "error": f"项目不存在: {project_id}"})
        requests = [
            {
                "id": r.get("id"),
                "name": r.get("name"),
                "method": r.get("method"),
                "url": r.get("url"),
            }
            for r in project.get("requests", [])
        ]
        return _json({
            "success": True,
            "project_id": project_id,
            "count": len(requests),
            "requests": requests,
        })


class ApiListEnvironmentsTool(Tool):
    """列出项目中的所有环境。"""

    name = "api_list_environments"
    description = (
        "列出指定 API 项目中的所有环境变量配置。"
        "返回环境名称和变量列表，用于选择执行请求时使用的环境。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {
                "type": "string",
                "description": "项目 ID（必填）",
            },
        },
        "required": ["project_id"],
    }

    def run(self, **kwargs: Any) -> str:
        project_id = kwargs.get("project_id", "")
        if not project_id:
            return _json({"success": False, "error": "project_id 不能为空"})
        store = get_project_store()
        project = store.get_project(project_id)
        if not project:
            return _json({"success": False, "error": f"项目不存在: {project_id}"})
        environments = [
            {
                "id": e.get("id"),
                "name": e.get("name"),
                "variables": e.get("variables", {}),
            }
            for e in project.get("environments", [])
        ]
        return _json({
            "success": True,
            "project_id": project_id,
            "count": len(environments),
            "environments": environments,
        })


class ApiExecuteRequestTool(Tool):
    """执行单个 API 请求。"""

    name = "api_execute_request"
    description = (
        "执行指定的 API 请求并返回响应结果。"
        "支持变量替换（{{variable}} 语法）、断言验证、变量提取。"
        "可通过 api_list_projects 和 api_get_project 获取项目 ID 和请求 ID。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {
                "type": "string",
                "description": "项目 ID（必填）",
            },
            "request_id": {
                "type": "string",
                "description": "请求 ID（必填），指定要执行的请求",
            },
            "environment_id": {
                "type": "string",
                "description": "环境 ID（可选），指定使用的环境变量",
            },
            "variables": {
                "type": "object",
                "description": "额外变量（可选），会与环境变量合并，用于 {{variable}} 替换",
                "additionalProperties": {"type": "string"},
            },
        },
        "required": ["project_id", "request_id"],
    }

    def run(self, **kwargs: Any) -> str:
        project_id = kwargs.get("project_id", "")
        request_id = kwargs.get("request_id", "")
        if not project_id or not request_id:
            return _json({"success": False, "error": "project_id 和 request_id 不能为空"})

        store = get_project_store()
        project = store.get_project(project_id)
        if not project:
            return _json({"success": False, "error": f"项目不存在: {project_id}"})

        # 查找请求
        target_req = None
        for req in project.get("requests", []):
            if req.get("id") == request_id:
                target_req = req
                break
        if not target_req:
            return _json({"success": False, "error": f"请求不存在: {request_id}"})

        # 构建变量池
        variables: dict[str, str] = {}
        env_id = kwargs.get("environment_id", "")
        if env_id:
            for env in project.get("environments", []):
                if env.get("id") == env_id:
                    variables.update(env.get("variables", {}))
                    break
        # 合并额外变量
        extra_vars = kwargs.get("variables", {})
        if extra_vars:
            variables.update(extra_vars)

        # 执行请求
        executor = get_executor()
        try:
            result = _run_async(
                executor.execute(target_req, variables, project.get("base_url", "")),
                timeout=30,
            )
        except Exception as e:
            return _json({"success": False, "error": f"请求执行异常: {e}"})

        # 精简返回（截断 body）
        body = result.get("body", "")
        max_body = 4000
        if len(body) > max_body:
            body = body[:max_body] + f"\n...[body 已截断，共 {len(result.get('body', ''))} 字符]"
        result["body"] = body

        return _json({"success": True, "result": result})


class ApiRunSequenceTool(Tool):
    """执行编排序列。"""

    name = "api_run_sequence"
    description = (
        "执行指定的 API 编排序列（多步骤顺序执行）。"
        "支持步骤依赖、条件分支、变量提取传递、错误策略。"
        "可通过 api_get_project 获取项目中的编排序列 ID。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "project_id": {
                "type": "string",
                "description": "项目 ID（必填）",
            },
            "sequence_id": {
                "type": "string",
                "description": "编排序列 ID（必填）",
            },
            "environment_id": {
                "type": "string",
                "description": "环境 ID（可选）",
            },
            "inputs": {
                "type": "object",
                "description": "编排入参（可选），key-value 形式传入",
                "additionalProperties": {"type": "string"},
            },
        },
        "required": ["project_id", "sequence_id"],
    }

    def run(self, **kwargs: Any) -> str:
        project_id = kwargs.get("project_id", "")
        sequence_id = kwargs.get("sequence_id", "")
        if not project_id or not sequence_id:
            return _json({"success": False, "error": "project_id 和 sequence_id 不能为空"})

        store = get_project_store()
        project = store.get_project(project_id)
        if not project:
            return _json({"success": False, "error": f"项目不存在: {project_id}"})

        # 查找序列
        target_seq = None
        for seq in project.get("sequences", []):
            if seq.get("id") == sequence_id:
                target_seq = seq
                break
        if not target_seq:
            return _json({"success": False, "error": f"编排序列不存在: {sequence_id}"})

        env_id = kwargs.get("environment_id", "")
        inputs = kwargs.get("inputs", {})

        executor = get_executor()
        try:
            results = _run_async(
                executor.run_sequence(target_seq, project, env_id=env_id, run_inputs=inputs),
                timeout=120,
            )
        except Exception as e:
            return _json({"success": False, "error": f"序列执行异常: {e}"})

        # 精简返回（截断每个步骤的 body）
        for step_result in results:
            result = step_result.get("result")
            if result and isinstance(result, dict):
                body = result.get("body", "")
                if len(body) > 2000:
                    result["body"] = body[:2000] + f"\n...[截断]"

        return _json({
            "success": True,
            "sequence_id": sequence_id,
            "sequence_name": target_seq.get("name", ""),
            "step_count": len(results),
            "results": results,
        })


# ── 注册入口 ──


def register_api_tools(registry: ToolRegistry) -> None:
    """注册所有 api_* 工具到工具注册表。"""
    registry.register(ApiListProjectsTool())
    registry.register(ApiGetProjectTool())
    registry.register(ApiListRequestsTool())
    registry.register(ApiListEnvironmentsTool())
    registry.register(ApiExecuteRequestTool())
    registry.register(ApiRunSequenceTool())
    logger.info("api_* 工具已注册 (6 个)")
