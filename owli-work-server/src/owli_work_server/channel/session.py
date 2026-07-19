"""SessionManager：按 channel:user_id 管理独立 Agent 实例。

关键设计：
- 每个渠道用户拥有独立 Agent 实例，互不干扰
- Config 副本：强制 stream=False（渠道不支持流式推送）、hitl_mode="none"（无前端确认）
- 线程锁保护 _sessions 字典，避免 cleanup 与 get_or_create 竞争
- TTL 自动清理：空闲超过阈值则回收 Agent
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Dict

from ..agent import Agent
from ..config import Config
from ..core import get_event_hub
from ..session import SessionStore
from ..session.models import SessionMetadata, Turn
from ..session.turn_assembler import TurnAssembler
from .base import UserInfo

logger = logging.getLogger("owli_work.channel")

# 用户信息持久化文件
_USER_INFO_FILE = "channel_users.json"


class SessionManager:
    """按 channel:user_id 缓存 Agent 实例，空闲超时自动回收。

    同时维护 channel:user_id -> 统一 session_id 的稳定映射，使渠道对话
    落盘到与 Web 共享的 SessionStore，并可被前端查看/实时联动。
    """

    def __init__(self, config: Config, ttl: int = 1800) -> None:
        self._base_config = config
        self._ttl = ttl  # 默认 30 分钟
        self._sessions: Dict[str, Agent] = {}
        self._last_active: Dict[str, float] = {}
        self._user_infos: Dict[str, UserInfo] = {}  # 用户身份信息
        self._session_ids: Dict[str, str] = {}  # session_key -> 统一 session_id
        self._assemblers: Dict[str, TurnAssembler] = {}  # session_key -> 当前 turn 组装器
        self._lock = threading.Lock()
        # 与 Web 共享同一 sessions 目录，保证渠道会话在前端可见
        workspace = os.path.normpath(os.getenv("WORKSPACE_DIR") or os.getcwd())
        self._store = SessionStore(workspace)
        # 从磁盘加载历史用户信息 + 会话映射
        self._load_user_infos()

    @property
    def store(self) -> SessionStore:
        """统一会话存储（与 Web 共享）。"""
        return self._store

    def get_session_id(self, session_key: str) -> str | None:
        """返回 session_key 已映射的统一 session_id（无则 None）。"""
        with self._lock:
            return self._session_ids.get(session_key)

    def get_or_create_session_id(
        self, session_key: str, source: str, channel_user: str = ""
    ) -> str:
        """获取或创建 session_key 对应的统一 session_id。

        映射不存在或对应会话文件已丢失时，创建一个带 source 标记的新会话。
        """
        with self._lock:
            sid = self._session_ids.get(session_key)
        if sid and self._store.get(sid) is not None:
            return sid
        title = channel_user or session_key
        session = self._store.create(title=title, source=source, channel_user=channel_user)
        with self._lock:
            self._session_ids[session_key] = session.session_id
            self._save_user_infos()
        logger.info(
            f"渠道会话映射: {session_key} -> {session.session_id} (source={source})"
        )
        return session.session_id

    def set_assembler(self, session_key: str, assembler: TurnAssembler | None) -> None:
        """设置/清除指定会话的当前 turn 组装器（供 on_event 喂入落盘）。"""
        with self._lock:
            if assembler is None:
                self._assemblers.pop(session_key, None)
            else:
                self._assemblers[session_key] = assembler

    def begin_turn(self, session_key: str, sid: str, user_content: str) -> None:
        """开启一轮渠道对话：落盘 user turn + 创建 assistant 组装器 + 实时广播 user_message。"""
        try:
            self._store.upsert_turn(sid, Turn.new_user(content=user_content))
        except Exception as e:
            logger.warning(f"渠道 user turn 落盘失败 ({session_key}): {e}")
        assembler = TurnAssembler(self._store, sid)
        self.set_assembler(session_key, assembler)
        # 无前端订阅时自动丢弃（不联动），有则实时显示用户消息
        get_event_hub().emit(sid, {"type": "user_message", "content": user_content})

    def finalize_turn(self, session_key: str, sid: str, reply: str, agent: Agent) -> None:
        """收尾一轮渠道对话：assistant turns 落盘 + 保存 LLM 上下文 + 实时回传 turn_complete。

        turns 始终落盘（供前端打开查看 / TTL 回收后仍可读历史）；
        turn_complete 仅在有前端订阅该 sid 时实际送达（event_hub 自动过滤）。
        """
        with self._lock:
            assembler = self._assemblers.get(session_key)
        turns: list = []
        if assembler is not None:
            try:
                turns = assembler.finish(reply or None)
            except Exception as e:
                logger.warning(f"渠道 assistant turns 落盘失败 ({session_key}): {e}")
        self.set_assembler(session_key, None)
        # 保存 LLM 上下文（渲染 turns 与上下文分离），供前端切换恢复
        try:
            messages = [
                m for m in (getattr(agent, "messages", []) or [])
                if m.get("role") in ("user", "assistant", "tool")
            ]
            if len(messages) > 200:
                messages = messages[-200:]
            total = getattr(agent, "_total_tokens", 0)
            self._store.save_llm_context(
                sid, messages,
                SessionMetadata(total_tokens=total, model=self._base_config.model),
            )
        except Exception as e:
            logger.warning(f"渠道 LLM 上下文保存失败 ({session_key}): {e}")
        get_event_hub().emit(sid, {
            "type": "turn_complete",
            "session_id": sid,
            "turns": turns,
        })

    def _make_on_event(self, session_key: str):
        """构造渠道 Agent 的事件回调：喉给当前组装器落盘 + 按 session_id 实时路由。

        无前端订阅该 session 时，event_hub.emit 自动丢弃实时事件（不联动），
        但 turns 仍通过组装器落盘。
        """
        hub = get_event_hub()

        def on_event(event: dict) -> None:
            evt_type = event.get("type", "")
            if evt_type in ("browser_frame", "browser_marks"):
                return
            asm = self._assemblers.get(session_key)
            if asm is not None and evt_type != "user_message":
                try:
                    asm.feed(event)
                except Exception:
                    pass
            sid = self._session_ids.get(session_key)
            if sid:
                hub.emit(sid, event)

        return on_event

    def get_or_create(self, session_key: str, user_info: UserInfo | None = None) -> Agent:
        """获取或创建 Agent 实例。

        使用 Config 副本，stream=True（供前端打开时看流式）、hitl_mode="none"，
        避免影响全局 Config 或其他渠道会话。

        Args:
            session_key: 格式 "channel:user_id"
            user_info: 用户身份信息（可选，有则记录）

        Returns:
            对应的 Agent 实例
        """
        with self._lock:
            self._last_active[session_key] = time.time()
            # 记录用户信息
            if user_info:
                self._user_infos[session_key] = user_info
                self._save_user_infos()
            agent = self._sessions.get(session_key)
            if agent is not None:
                return agent

            # 创建 Config 副本，不影响全局配置
            ch_config = dataclasses.replace(
                self._base_config,
                stream=True,            # 渠道会话开启流式，供前端打开时实时联动
                hitl_mode="none",       # 渠道无前端，跳过人工确认
                enable_evolution=False, # 渠道会话不触发自进化
            )
            workspace = os.path.normpath(os.getenv("WORKSPACE_DIR") or os.getcwd())
            agent = Agent(
                ch_config,
                workspace=workspace,
                on_event=self._make_on_event(session_key),
            )
            self._sessions[session_key] = agent
            logger.info(f"渠道会话已创建: {session_key} (活跃会话数: {len(self._sessions)})")
            return agent

    def get_user_info(self, session_key: str) -> UserInfo | None:
        """获取指定会话的用户信息。"""
        with self._lock:
            return self._user_infos.get(session_key)

    def get_all_user_infos(self) -> list[dict]:
        """获取所有已记录的用户信息（用于审计/展示）。"""
        with self._lock:
            return [
                {"session_key": k, **v.to_dict()}
                for k, v in self._user_infos.items()
            ]

    def _save_user_infos(self) -> None:
        """持久化用户信息 + 会话映射到 JSON 文件。

        格式：{session_key: {...user_info, "session_id": sid}}，向后兼容（旧文件无 session_id）。
        调用方已持有 self._lock。
        """
        try:
            path = Path(os.getcwd()) / _USER_INFO_FILE
            data: dict = {}
            for k, v in self._user_infos.items():
                entry = v.to_dict()
                sid = self._session_ids.get(k)
                if sid:
                    entry["session_id"] = sid
                data[k] = entry
            # 补录仅有会话映射、尚无用户信息的条目
            for k, sid in self._session_ids.items():
                if k not in data:
                    data[k] = {"session_id": sid}
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"保存渠道用户信息失败: {e}")

    def _load_user_infos(self) -> None:
        """从 JSON 文件加载历史用户信息 + 会话映射。"""
        try:
            path = Path(os.getcwd()) / _USER_INFO_FILE
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            for session_key, info_dict in data.items():
                if not isinstance(info_dict, dict):
                    continue
                sid = info_dict.get("session_id")
                if sid:
                    self._session_ids[session_key] = sid
                if info_dict.get("user_id"):
                    self._user_infos[session_key] = UserInfo(**{
                        k: v for k, v in info_dict.items()
                        if k in UserInfo.__dataclass_fields__  # 只取已知字段
                    })
            if self._user_infos or self._session_ids:
                logger.info(
                    f"已加载 {len(self._user_infos)} 条渠道用户信息，"
                    f"{len(self._session_ids)} 条会话映射"
                )
        except Exception as e:
            logger.warning(f"加载渠道用户信息失败: {e}")

    def cleanup(self) -> int:
        """清理过期会话，返回清理数量。

        检查 last_active 时间戳，超过 TTL 则关闭 Agent 并移除。
        """
        now = time.time()
        expired_keys: list[str] = []
        with self._lock:
            for key, last_time in self._last_active.items():
                if now - last_time > self._ttl:
                    expired_keys.append(key)

            for key in expired_keys:
                agent = self._sessions.pop(key, None)
                self._last_active.pop(key, None)
                if agent:
                    try:
                        agent.close()
                    except Exception as e:
                        logger.warning(f"关闭过期会话 {key} 时出错: {e}")

            if expired_keys:
                logger.info(f"清理了 {len(expired_keys)} 个过期渠道会话")

        return len(expired_keys)

    def close_all(self) -> None:
        """关闭所有 Agent 实例。"""
        with self._lock:
            for key, agent in self._sessions.items():
                try:
                    agent.close()
                except Exception as e:
                    logger.warning(f"关闭会话 {key} 时出错: {e}")
            count = len(self._sessions)
            self._sessions.clear()
            self._last_active.clear()
            if count:
                logger.info(f"已关闭全部 {count} 个渠道会话")
