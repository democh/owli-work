"""Session 数据模型：turn/block 结构（schema_version=2）。

设计原则：
- 渲染状态（turns/blocks）与 LLM 上下文（llm_messages）彻底分离，互不重建。
- 一次完整 agent 回复 = 一个 assistant turn，由有序 block 数组构成。
- Block 为 dict（discriminated union，通过 "type" 字段区分），与前端 Block 一一映射。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 2


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class Turn:
    """一个对话轮次（渲染单元）。

    - user turn:      role='user'，content 为文本，files 可选。
    - assistant turn: role='assistant'，blocks 为有序渲染块列表。
    """
    id: str
    role: str  # 'user' | 'assistant'
    created_at: float = field(default_factory=time.time)
    # user turn 字段
    content: str = ""
    files: list[dict[str, Any]] = field(default_factory=list)
    # assistant turn 字段
    blocks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "role": self.role,
            "created_at": self.created_at,
        }
        if self.role == "user":
            d["content"] = self.content
            if self.files:
                d["files"] = self.files
        else:
            d["blocks"] = self.blocks
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Turn:
        return cls(
            id=d.get("id") or new_id("turn"),
            role=d.get("role", "assistant"),
            created_at=d.get("created_at", time.time()),
            content=d.get("content", "") or "",
            files=d.get("files", []) or [],
            blocks=d.get("blocks", []) or [],
        )

    @staticmethod
    def new_user(content: str, files: list[dict[str, Any]] | None = None) -> Turn:
        return Turn(id=new_id("turn"), role="user", content=content, files=files or [])

    @staticmethod
    def new_assistant() -> Turn:
        return Turn(id=new_id("turn"), role="assistant", blocks=[])


@dataclass
class SessionMetadata:
    """会话元数据。"""
    total_tokens: int = 0
    model: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tokens": self.total_tokens,
            "model": self.model,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SessionMetadata:
        return cls(
            total_tokens=d.get("total_tokens", 0),
            model=d.get("model", ""),
        )


@dataclass
class Session:
    """一个完整的会话：渲染 turns + LLM 上下文 + 元数据。"""
    session_id: str
    title: str
    created_at: float
    updated_at: float
    turns: list[Turn] = field(default_factory=list)
    llm_messages: list[dict[str, Any]] = field(default_factory=list)
    metadata: SessionMetadata = field(default_factory=SessionMetadata)
    schema_version: int = SCHEMA_VERSION
    # 会话来源：web / dingtalk / feishu；渠道会话可附带展示用户名
    source: str = "web"
    channel_user: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "schema_version": self.schema_version,
            "source": self.source,
            "channel_user": self.channel_user,
            "turns": [t.to_dict() for t in self.turns],
            "llm_messages": self.llm_messages,
            "metadata": self.metadata.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Session:
        return cls(
            session_id=d["session_id"],
            title=d.get("title", ""),
            created_at=d.get("created_at", time.time()),
            updated_at=d.get("updated_at", time.time()),
            schema_version=d.get("schema_version", 0),
            source=d.get("source", "web") or "web",
            channel_user=d.get("channel_user", "") or "",
            turns=[Turn.from_dict(t) for t in d.get("turns", [])],
            llm_messages=d.get("llm_messages", []),
            metadata=SessionMetadata.from_dict(d.get("metadata", {})),
        )

    def to_summary(self) -> dict[str, Any]:
        """返回前端列表使用的摘要（不含 turns/llm 上下文）。"""
        return {
            "session_id": self.session_id,
            "title": self.title,
            "updated_at": self.updated_at,
            "message_count": len(self.turns),
            "source": self.source,
            "channel_user": self.channel_user,
        }
