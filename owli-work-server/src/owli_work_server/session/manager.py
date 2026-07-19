"""SessionManager：会话生命周期管理 + Agent 桥接。

负责：
- 创建/恢复/保存/删除会话
- 从 Agent 运行时状态快照保存到 SessionStore
- 从 SessionStore 恢复状态到 Agent

与 WebSocket handler 集成方式：
- session_create: 创建新会话，保存当前 Agent 状态（如有）
- session_switch: 保存当前会话，创建新 Agent 并恢复目标会话状态
- session_delete: 删除会话文件
- session_rename: 更新会话标题
- session_list: 返回会话列表
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from .models import Session, SessionMetadata, Turn
from .store import SessionStore

logger = logging.getLogger("owli_work.session")

# 事件回调类型
OnEvent = Callable[[dict[str, Any]], None]


class SessionManager:
    """会话生命周期管理 + Agent 状态桥接。"""

    def __init__(self, store: SessionStore, config: Any = None):
        self._store = store
        self._config = config
        # 活跃会话 ID
        self._active_session_id: str | None = None

    # ── 活跃会话 ID ──

    @property
    def active_session_id(self) -> str | None:
        return self._active_session_id

    # ── 会话 CRUD ──

    def create_session(self) -> tuple[str, Session]:
        """创建新会话，返回 (session_id, session)。"""
        session = self._store.create()
        self._active_session_id = session.session_id
        logger.info(f"创建会话: {session.session_id}, title={session.title}")
        return session.session_id, session

    def switch_session(self, session_id: str) -> Session | None:
        """切换到指定会话，返回 Session 或 None。"""
        session = self._store.get(session_id)
        if not session:
            return None
        self._active_session_id = session_id
        logger.info(f"切换会话: {session_id}, title={session.title}")
        return session

    def delete_session(self, session_id: str) -> bool:
        """删除会话。自动清除对应的活跃会话 ID。"""
        if self._active_session_id == session_id:
            self._active_session_id = None
        return self._store.delete(session_id)

    def rename_session(self, session_id: str, title: str) -> bool:
        """重命名会话。"""
        return self._store.update_title(session_id, title)

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        """列出会话摘要。"""
        return self._store.list_sessions(limit)

    def append_user_turn(
        self,
        session_id: str,
        content: str,
        files: list[dict[str, Any]] | None = None,
    ) -> tuple[str, str]:
        """追加一个 user turn，直接落盘。

        Returns:
            (session_id, turn_id)：会话不存在时会创建新会话并返回其 id。
        """
        session = self._store.get(session_id)
        if not session:
            session = self._store.create()
            self._active_session_id = session.session_id
            session_id = session.session_id
            logger.info(f"会话不存在，已创建新会话 {session_id}")
        turn = Turn.new_user(content=content, files=files or [])
        self._store.upsert_turn(session_id, turn)
        return session_id, turn.id

    def save_llm_context(
        self,
        session_id: str,
        llm_messages: list[dict[str, Any]],
        total_tokens: int = 0,
        model: str = "",
    ) -> bool:
        """保存 LLM 上下文与元数据（不触碰 turns 渲染状态）。

        只保存 user/assistant/tool 消息，过滤注入的 system 消息，最多 200 条。
        """
        filtered = [
            msg for msg in llm_messages
            if msg.get("role") in ("user", "assistant", "tool")
        ]
        if len(filtered) > 200:
            filtered = filtered[-200:]
        metadata = SessionMetadata(
            total_tokens=total_tokens,
            model=model,
        )
        ok = self._store.save_llm_context(session_id, filtered, metadata)
        logger.debug(f"保存 LLM 上下文: {session_id}, {len(filtered)} 条消息")
        return ok

    def get_turns(self, session_id: str) -> list[dict[str, Any]]:
        """获取会话渲染 turns（用于前端切换/恢复）。

        兑现：若 turns 为空但 llm_messages 非空（可能是早期缓存 bug
        遗留的异常会话），从 llm_messages 重建基础 turns 以保证用户仍能看
        到历史对话内容。重建仅取 role=user/assistant 的 content。
        """
        session = self._store.get(session_id)
        if not session:
            return []
        if session.turns:
            return [t.to_dict() for t in session.turns]
        rebuilt: list[dict[str, Any]] = []
        for msg in session.llm_messages or []:
            role = msg.get("role")
            content = msg.get("content") or ""
            if role not in ("user", "assistant") or not isinstance(content, str) or not content:
                continue
            if role == "user":
                rebuilt.append(Turn.new_user(content).to_dict())
            else:
                rebuilt.append(Turn(
                    id=f"turn-rebuild-{len(rebuilt)}",
                    role="assistant",
                    blocks=[{"type": "markdown", "text": content}],
                ).to_dict())
        return rebuilt

    def get_llm_messages(self, session_id: str) -> list[dict[str, Any]]:
        """获取会话 LLM 上下文（用于恢复 agent.messages）。"""
        session = self._store.get(session_id)
        if not session:
            return []
        return session.llm_messages

    def get_metadata(self, session_id: str) -> dict[str, Any] | None:
        """获取会话元数据。"""
        session = self._store.get(session_id)
        if not session:
            return None
        return session.metadata.to_dict()

    def get_session(self, session_id: str) -> Session | None:
        """获取会话对象。"""
        return self._store.get(session_id)
