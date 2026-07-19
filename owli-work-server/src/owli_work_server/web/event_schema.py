"""服务端事件 Schema 定义（Pydantic 模型）。

此模块是前后端事件类型的「单一事实来源」。
前端 src/lib/types.ts 中的 ServerEvent 类型应与此模块保持同步。

使用方式：
    from owli_work_server.web.event_schema import ServerEvent
    # 验证事件
    validated = ServerEvent.model_validate(raw_dict)

生成前端 TS 类型：
    python -m owli_work_server.web.event_schema --export > events.schema.json
    # 然后使用 json-schema-to-typescript 等工具转换为 TS 类型
"""
from __future__ import annotations

import json
import sys
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field


# ── 通用子模型 ──────────────────────────────────────

class SkillSummary(BaseModel):
    name: str
    description: str
    enabled: bool
    triggers: list[str] = Field(default_factory=list)
    scope: Literal["common", "agent"] | None = None


class UploadedFileInfo(BaseModel):
    filename: str
    path: str
    size: int
    type: str
    markdown: str


class SessionSummary(BaseModel):
    session_id: str
    title: str
    updated_at: float
    message_count: int | None = None


# ── 流式 & 推理事件 ─────────────────────────────────

class ReasoningDeltaEvent(BaseModel):
    type: Literal["reasoning_delta"] = "reasoning_delta"
    content: str


class ContentDeltaEvent(BaseModel):
    type: Literal["content_delta"] = "content_delta"
    content: str


class StreamEndEvent(BaseModel):
    type: Literal["stream_end"] = "stream_end"


class ReasoningEvent(BaseModel):
    type: Literal["reasoning"] = "reasoning"
    content: str


class UsageEvent(BaseModel):
    type: Literal["usage"] = "usage"
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class WarningEvent(BaseModel):
    type: Literal["warning"] = "warning"
    content: str


class TokenWarningEvent(BaseModel):
    type: Literal["token_warning"] = "token_warning"
    total_tokens: int
    threshold: int
    usage_pct: float
    message: str


# ── 工具事件 ────────────────────────────────────────

class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    name: str
    args: dict[str, Any] | str


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    name: str | None = None
    result: str
    preview: str | None = None


class SeparatorEvent(BaseModel):
    type: Literal["separator"] = "separator"


# ── 上下文压缩事件 ──────────────────────────────────

class ContextCompressedEvent(BaseModel):
    type: Literal["context_compressed"] = "context_compressed"
    compressed: bool
    before_messages: int | None = None
    after_messages: int | None = None
    before_tokens: int | None = None
    after_tokens: int | None = None
    saved_tokens: int | None = None
    has_summary: bool | None = None
    kept: int | None = None


class CompressResultEvent(BaseModel):
    type: Literal["compress_result"] = "compress_result"
    compressed: bool
    reason: str | None = None
    before_messages: int | None = None
    after_messages: int | None = None
    before_tokens: int | None = None
    after_tokens: int | None = None
    saved_tokens: int | None = None
    has_summary: bool | None = None


# ── 规划 & 反思事件 ─────────────────────────────────

class PlanCreatedEvent(BaseModel):
    type: Literal["plan_created"] = "plan_created"
    plan_id: str  # Bug-fix: 添加唯一 ID，用于关联后续状态更新
    steps: list[str]


class PlanUpdateEvent(BaseModel):
    type: Literal["plan_update"] = "plan_update"
    steps: list[dict[str, Any]]


# ── 完成 & 错误事件 ──────────────────────────────────

class DoneEvent(BaseModel):
    type: Literal["done"] = "done"
    content: str | None = None


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    content: str


class FileReadyEvent(BaseModel):
    type: Literal["file_ready"] = "file_ready"
    path: str
    filename: str
    size: int
    description: str | None = None


class ResetOkEvent(BaseModel):
    type: Literal["reset_ok"] = "reset_ok"


# ── Info 事件 ────────────────────────────────────────

class InfoEvent(BaseModel):
    type: Literal["info"] = "info"
    model: str | None = None
    workspace: str | None = None
    stream: bool | None = None
    enable_thinking: bool | None = None
    tools: list[str] | None = None
    skills: list[SkillSummary] | None = None
    total_tokens: int | None = None


class SkillListEvent(BaseModel):
    type: Literal["skill_list"] = "skill_list"
    skills: list[SkillSummary]


class SkillUpdatedEvent(BaseModel):
    type: Literal["skill_updated"] = "skill_updated"
    result: str


class MemoryListResultEvent(BaseModel):
    type: Literal["memory_list_result"] = "memory_list_result"
    result: str


class ConfirmationRequestEvent(BaseModel):
    type: Literal["confirmation_request"] = "confirmation_request"
    tool_name: str
    args: dict[str, Any]
    reason: str
    request_id: str


# ── 面板工具事件 ─────────────────────────────────────

class BrowserStartedEvent(BaseModel):
    type: Literal["browser_started"] = "browser_started"
    session_id: str
    url: str | None = None


class BrowserClosedEvent(BaseModel):
    type: Literal["browser_closed"] = "browser_closed"


class SSHToolConnectedEvent(BaseModel):
    type: Literal["ssh_tool_connected"] = "ssh_tool_connected"
    host: str
    username: str
    session_id: str | None = None


class SSHToolDisconnectedEvent(BaseModel):
    type: Literal["ssh_tool_disconnected"] = "ssh_tool_disconnected"
    host: str | None = None
    username: str | None = None
    session_id: str | None = None


class SSHToolExecEvent(BaseModel):
    type: Literal["ssh_tool_exec"] = "ssh_tool_exec"
    command: str
    host: str | None = None
    session_id: str | None = None


class SSHToolResultEvent(BaseModel):
    type: Literal["ssh_tool_result"] = "ssh_tool_result"
    command: str
    exit_code: int
    session_id: str | None = None
    preview: str | None = None


class FileOpenedEvent(BaseModel):
    type: Literal["file_opened"] = "file_opened"
    path: str
    editor_type: Literal["code", "md"]


class FileWrittenEvent(BaseModel):
    type: Literal["file_written"] = "file_written"
    path: str
    created: bool | None = None  # True=新建文件，False=覆盖已有，None=未知
    added: int | None = None  # diff 新增行数
    deleted: int | None = None  # diff 删除行数


class FileEditedEvent(BaseModel):
    type: Literal["file_edited"] = "file_edited"
    path: str
    added: int | None = None  # diff 新增行数
    deleted: int | None = None  # diff 删除行数


class FileChangeEvent(BaseModel):
    """Code Agent 结构化文件变更事件（含 unified diff，供前端渲染 diff 视图）。"""
    type: Literal["file_change"] = "file_change"
    path: str
    operation: Literal["create", "edit", "delete"]
    diff: str = ""  # unified diff 文本
    additions: int = 0
    deletions: int = 0


class VerifyResultEvent(BaseModel):
    """AutoVerifier 验证结果事件（代码修改后自动运行的语法/类型检查）。"""
    type: Literal["verify_result"] = "verify_result"
    path: str
    passed: bool
    tool: str = ""  # 使用的验证工具
    errors: list[str] = []
    warnings: list[str] = []
    summary: str = ""


class DBConnectedEvent(BaseModel):
    type: Literal["db_connected"] = "db_connected"
    connection_id: str
    db_type: str
    host: str


class DBQueryResultEvent(BaseModel):
    type: Literal["db_query_result"] = "db_query_result"
    connection_id: str
    sql: str


class DBDisconnectedEvent(BaseModel):
    type: Literal["db_disconnected"] = "db_disconnected"
    connection_id: str


# ── Session 事件 ─────────────────────────────────────

class SessionCreatedEvent(BaseModel):
    type: Literal["session_created"] = "session_created"
    session_id: str
    title: str


class SessionSwitchedEvent(BaseModel):
    type: Literal["session_switched"] = "session_switched"
    session_id: str
    turns: list[TurnData]
    metadata: dict[str, Any]


class SessionListEvent(BaseModel):
    type: Literal["session_list"] = "session_list"
    sessions: list[SessionSummary]


# ── ConversationHistory 事件 ─────────────────────────

class ConversationHistoryEvent(BaseModel):
    type: Literal["conversation_history"] = "conversation_history"
    messages: list[dict[str, Any]]


# ── Turn/Block 渲染模型（schema_version=2）───────────
#
# 一次完整 agent 回复 = 一个 assistant turn，由有序 block 列表构成。
# Block 与事件一一映射；markdown 块承载连续文本段。
# 后端为权威：TurnAssembler 组装 blocks 并直接落盘，前端直接渲染同一 block 数组。

class MarkdownBlock(BaseModel):
    type: Literal["markdown"] = "markdown"
    text: str


class ReasoningBlock(BaseModel):
    type: Literal["reasoning"] = "reasoning"
    text: str


class ToolBlock(BaseModel):
    type: Literal["tool"] = "tool"
    id: str
    name: str
    args: dict[str, Any] | str = ""
    result: str | None = None
    status: Literal["running", "success", "error"] = "running"


class SearchBlock(BaseModel):
    type: Literal["search"] = "search"
    resultText: str


class PlanBlock(BaseModel):
    type: Literal["plan"] = "plan"
    steps: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)


class FileBlock(BaseModel):
    type: Literal["file"] = "file"
    filename: str | None = None
    path: str | None = None
    size: int | None = None
    description: str | None = None


class ConfirmationBlock(BaseModel):
    type: Literal["confirmation"] = "confirmation"
    tool_name: str | None = None
    args: dict[str, Any] | None = None
    reason: str | None = None
    request_id: str | None = None


class WarningBlock(BaseModel):
    type: Literal["warning"] = "warning"
    content: str


class ErrorBlock(BaseModel):
    type: Literal["error"] = "error"
    content: str


class UsageBlock(BaseModel):
    type: Literal["usage"] = "usage"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class ContextCompressedBlock(BaseModel):
    type: Literal["context_compressed"] = "context_compressed"
    before_messages: int | None = None
    after_messages: int | None = None
    before_tokens: int | None = None
    after_tokens: int | None = None
    saved_tokens: int | None = None
    has_summary: bool | None = None
    kept: int | None = None


Block = Annotated[
    Union[
        MarkdownBlock, ReasoningBlock, ToolBlock, SearchBlock, PlanBlock,
        FileBlock, ConfirmationBlock,
        WarningBlock, ErrorBlock, UsageBlock, ContextCompressedBlock,
    ],
    Field(discriminator="type"),
]


class TurnData(BaseModel):
    """一个渲染轮次：user turn(content/files) 或 assistant turn(blocks)。"""
    id: str
    role: Literal["user", "assistant"]
    created_at: float
    content: str = ""
    files: list[dict[str, Any]] = Field(default_factory=list)
    blocks: list[dict[str, Any]] = Field(default_factory=list)


class TurnCompleteEvent(BaseModel):
    """一次交互结束：回传权威 turns，前端替换该次交互对应的 turns。"""
    type: Literal["turn_complete"] = "turn_complete"
    session_id: str
    turns: list[TurnData]


# ── 联合类型 ─────────────────────────────────────────

ServerEvent = Union[
    InfoEvent,
    ReasoningDeltaEvent,
    ContentDeltaEvent,
    StreamEndEvent,
    ReasoningEvent,
    UsageEvent,
    WarningEvent,
    TokenWarningEvent,
    ToolCallEvent,
    ToolResultEvent,
    SeparatorEvent,
    ContextCompressedEvent,
    CompressResultEvent,
    PlanCreatedEvent,
    PlanUpdateEvent,
    DoneEvent,
    ErrorEvent,
    FileReadyEvent,
    ResetOkEvent,
    SkillListEvent,
    SkillUpdatedEvent,
    MemoryListResultEvent,
    ConversationHistoryEvent,
    ConfirmationRequestEvent,
    BrowserStartedEvent,
    BrowserClosedEvent,
    SSHToolConnectedEvent,
    SSHToolDisconnectedEvent,
    SSHToolExecEvent,
    SSHToolResultEvent,
    FileOpenedEvent,
    FileWrittenEvent,
    FileEditedEvent,
    FileChangeEvent,
    VerifyResultEvent,
    DBConnectedEvent,
    DBQueryResultEvent,
    DBDisconnectedEvent,
    SessionCreatedEvent,
    SessionSwitchedEvent,
    SessionListEvent,
    TurnCompleteEvent,
]

# 所有事件模型列表（用于 schema 导出）
ALL_EVENT_MODELS: list[type[BaseModel]] = [
    InfoEvent, ReasoningDeltaEvent, ContentDeltaEvent, StreamEndEvent,
    ReasoningEvent, UsageEvent, WarningEvent, TokenWarningEvent,
    ToolCallEvent, ToolResultEvent, SeparatorEvent,
    ContextCompressedEvent, CompressResultEvent,
    PlanCreatedEvent, PlanUpdateEvent,
    DoneEvent, ErrorEvent, FileReadyEvent, ResetOkEvent,
    SkillListEvent, SkillUpdatedEvent, MemoryListResultEvent,
    ConversationHistoryEvent, ConfirmationRequestEvent,
    BrowserStartedEvent, BrowserClosedEvent,
    SSHToolConnectedEvent, SSHToolDisconnectedEvent,
    SSHToolExecEvent, SSHToolResultEvent,
    FileOpenedEvent, FileWrittenEvent, FileEditedEvent, FileChangeEvent, VerifyResultEvent,
    DBConnectedEvent, DBQueryResultEvent, DBDisconnectedEvent,
    SessionCreatedEvent, SessionSwitchedEvent, SessionListEvent,
    TurnCompleteEvent,
]


def get_event_schemas() -> dict[str, dict]:
    """返回所有事件类型的 JSON Schema，以 type 字段值为 key。"""
    schemas: dict[str, dict] = {}
    for model in ALL_EVENT_MODELS:
        schema = model.model_json_schema()
        # 从 properties 中提取 type 字段的 const 值作为 key
        type_prop = schema.get("properties", {}).get("type", {})
        type_value = type_prop.get("const", type_prop.get("default", "unknown"))
        schemas[type_value] = schema
    return schemas


def validate_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """验证事件是否符合 schema。返回验证后的事件，或 None（验证失败时记录错误）。"""
    event_type = event.get("type", "")
    schemas = get_event_schemas()
    if event_type not in schemas:
        return None
    # 找到对应的模型进行验证
    for model in ALL_EVENT_MODELS:
        type_field = model.model_fields.get("type")
        if type_field and type_field.default == event_type:
            try:
                validated = model.model_validate(event)
                return validated.model_dump(by_alias=True)
            except Exception:
                return None
    return None


if __name__ == "__main__":
    # 导出所有事件 schema 为 JSON
    schemas = get_event_schemas()
    json.dump(schemas, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
