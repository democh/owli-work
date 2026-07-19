"""API 测试数据模型。

使用 TypedDict 定义类型约束，兼顾灵活性与类型安全。
所有模型通过 ProjectStore 以 JSON 文件持久化。
"""
from __future__ import annotations

from typing import Literal, TypedDict


class Environment(TypedDict, total=False):
    id: str
    name: str
    variables: dict[str, str]


class Folder(TypedDict, total=False):
    id: str
    name: str
    parent_id: str | None


class VariableExtractor(TypedDict, total=False):
    id: str
    source: Literal["status", "header", "body_json", "body_text"]
    path: str
    variable_name: str


class Assertion(TypedDict, total=False):
    id: str
    source: Literal["status", "header", "body_json", "body_text", "time"]
    path: str
    operator: Literal["eq", "neq", "contains", "not_contains", "gt", "lt", "exists", "regex"]
    expected: str


class RequestBody(TypedDict, total=False):
    type: Literal["none", "json", "form", "text", "raw"]
    content: str


class RequestAuth(TypedDict, total=False):
    type: Literal["none", "bearer", "basic", "apikey"]
    token: str
    username: str
    password: str
    key: str
    value: str
    addTo: Literal["header", "query"]


class ApiRequest(TypedDict, total=False):
    id: str
    folder_id: str | None
    name: str
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]
    url: str
    headers: dict[str, str]
    params: dict[str, str]
    body: RequestBody
    auth: RequestAuth
    extractors: list[VariableExtractor]
    assertions: list[Assertion]


class StepInputMapping(TypedDict, total=False):
    """步骤入参映射：将变量池中的值映射为当前步骤的请求变量。"""
    target: str          # 目标变量名（注入到 step 的 variables 中）
    source: str           # 源表达式，如 {{token}} / {{inputs.username}} / {{$step1.body_json($.id)}}


class StepOutputMapping(TypedDict, total=False):
    """步骤出参映射：从当前步骤的响应中提取值到全局变量池。"""
    name: str             # 输出变量名
    source: Literal["status", "header", "body_json", "body_text"]
    path: str             # JSONPath / header name


class SequenceInput(TypedDict, total=False):
    """编排入参定义：调用编排时可传入的参数。"""
    name: str
    type: Literal["string", "number", "boolean"]
    default: str
    required: bool
    description: str


class SequenceStep(TypedDict, total=False):
    id: str
    request_id: str
    enabled: bool
    # 变量覆盖（简单模式，直接设置 key=value）
    variable_overrides: dict[str, str]
    # 入参映射（高级模式，从变量池/编排入参映射到当前步骤）
    input_mappings: list[StepInputMapping]
    # 出参映射（从当前步骤响应提取到全局变量池，独立于 request 自身的 extractors）
    output_mappings: list[StepOutputMapping]
    # 依赖的步骤 ID 列表（依赖步骤失败/跳过时，当前步骤自动跳过）
    depends_on: list[str]
    # 执行条件表达式（为空则无条件执行；支持 {{var}} op value 格式）
    condition: str
    # 错误策略：stop=停止后续，continue=继续执行
    on_error: Literal["stop", "continue"]


class TestSequence(TypedDict, total=False):
    id: str
    name: str
    description: str
    steps: list[SequenceStep]
    # 编排入参定义
    inputs: list[SequenceInput]
    # 全局错误策略（步骤未指定时使用）
    on_error: Literal["stop", "continue"]


class ApiProject(TypedDict, total=False):
    id: str
    name: str
    description: str
    base_url: str
    created_at: str
    updated_at: str
    environments: list[Environment]
    folders: list[Folder]
    requests: list[ApiRequest]
    sequences: list[TestSequence]


class AssertionResult(TypedDict, total=False):
    id: str
    passed: bool
    source: str
    path: str
    operator: str
    expected: str
    actual: str
    error: str


class ExecutionResult(TypedDict, total=False):
    request_id: str
    request_name: str
    method: str
    url: str
    status_code: int
    reason: str
    headers: dict[str, str]
    body: str
    time_ms: float
    assertions: list[AssertionResult]
    assertions_passed: int
    assertions_total: int
    extracted_variables: dict[str, str]
    error: str


class SequenceStepResult(TypedDict, total=False):
    step_id: str
    step_index: int
    request_id: str
    request_name: str
    result: ExecutionResult
    skipped: bool
    skip_reason: str          # "disabled" | "dependency_failed" | "condition_false"
    condition_eval: str       # 条件表达式的求值结果描述


# ── 默认值工厂 ──

def new_request() -> ApiRequest:
    return {
        "id": "",
        "folder_id": None,
        "name": "New Request",
        "method": "GET",
        "url": "",
        "headers": {},
        "params": {},
        "body": {"type": "none", "content": ""},
        "auth": {"type": "none"},
        "extractors": [],
        "assertions": [],
    }


def new_environment(name: str = "dev") -> Environment:
    return {"id": "", "name": name, "variables": {}}


def new_sequence(name: str = "New Sequence") -> TestSequence:
    return {"id": "", "name": name, "description": "", "steps": [], "inputs": [], "on_error": "stop"}


def new_project(name: str, base_url: str = "") -> ApiProject:
    from datetime import datetime
    now = datetime.now().isoformat()
    return {
        "id": "",
        "name": name,
        "description": "",
        "base_url": base_url,
        "created_at": now,
        "updated_at": now,
        "environments": [],
        "folders": [],
        "requests": [],
        "sequences": [],
    }


def gen_id(prefix: str = "") -> str:
    import uuid
    return f"{prefix}{uuid.uuid4().hex[:12]}"
