"""SessionStore：Session JSON 文件持久化（schema_version=2）。

存储路径：{workspace}/sessions/{session_id}.json
原子写入：先写临时文件再 rename，防止写入中途崩溃。
直写策略：turn 在 block 边界通过 upsert_turn 直接落盘，无内存缓冲/去重合并。

P19 优化：
  * 引入 (session_id -> (mtime_ns, Session)) 内存缓存，get/upsert 命中时免去
    磁盘读取+JSON 反序列化+dataclass 重建（历史长会话中它占 upsert_turn 总
    耗时的多数）。
  * write_atomic 写入后同步刷新缓存 mtime，避免马上又 miss。
  * 外部修改文件（如 IDE 手改）时缓存自动失效，保证一致性。
"""
from __future__ import annotations

import copy
import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

from .models import Session, SessionMetadata, Turn, SCHEMA_VERSION

logger = logging.getLogger("owli_work.session")


class SessionStore:
    """Session 持久化（JSON 文件，存储在 workspace/sessions/）。"""

    def __init__(self, base_dir: str):
        self._dir = Path(base_dir) / "sessions"
        # 惰性创建：不主动创建目录，仅在写入时创建
        # 缓存列表结果，仅在目录变化时重新读取
        self._list_cache: list[dict[str, Any]] | None = None
        self._list_cache_ts: float = 0.0
        # P19: 单会话缓存 session_id -> (mtime_ns, Session)，仅当缓存 mtime 与
        # 盘上 mtime 一致时命中。
        self._session_cache: dict[str, tuple[int, Session]] = {}
        # 缓存容量上限：避免长时间运行下无限堆积
        self._session_cache_max: int = 32

    def _path(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def _write_atomic(self, session_id: str, data: dict[str, Any]) -> None:
        # 惰性创建目录
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(session_id)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(data, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        os.replace(str(tmp_path), str(path))
        # 写盘后失效内存缓存：仅刷新 mtime 而不更新对象会导致后续 get() 返回过期
        # 的 Session（其上的修改被下一次 _write_atomic 覆盖回退），历史 bug 表现为
        # turns 字段丢失、只剩 llm_messages。这里直接删除条目，让下一次 get() 从
        # 磁盘 fresh 读，保证读到自身刚写入的新内容。
        self._session_cache.pop(session_id, None)

    def _cache_put(self, session_id: str, session: Session, mtime_ns: int) -> None:
        """P19: 写入 session 内存缓存。"""
        if len(self._session_cache) >= self._session_cache_max and session_id not in self._session_cache:
            # 容量保护：删除任意一个旧条目（简单 FIFO）
            try:
                first_key = next(iter(self._session_cache))
                self._session_cache.pop(first_key, None)
            except StopIteration:
                pass
        self._session_cache[session_id] = (mtime_ns, session)

    def create(
        self,
        title: str = "",
        source: str = "web",
        channel_user: str = "",
    ) -> Session:
        """创建新会话。

        Args:
            title: 会话标题（空则用默认名）
            source: 会话来源 web / dingtalk / feishu
            channel_user: 渠道会话的展示用户名（可选）
        """
        now = time.time()
        session = Session(
            session_id=f"sess_{uuid.uuid4().hex[:12]}",
            title=title or "新会话",
            created_at=now,
            updated_at=now,
            turns=[],
            llm_messages=[],
            metadata=SessionMetadata(),
            source=source or "web",
            channel_user=channel_user or "",
        )
        self.save(session)
        return session

    def get(self, session_id: str) -> Session | None:
        """读取会话。旧 schema（version != 2）直接跳过，返回 None。

        P19: 先查内存缓存（按 mtime 验证），命中则直返 deep-copy，避免同一会话上
        层修改带回 deferred 改变存入缓存。miss 时写回缓存。
        """
        path = self._path(session_id)
        if not path.exists():
            self._session_cache.pop(session_id, None)
            return None
        try:
            mtime_ns = os.stat(path).st_mtime_ns
        except OSError:
            mtime_ns = 0
        cached = self._session_cache.get(session_id)
        if cached is not None and cached[0] == mtime_ns and mtime_ns != 0:
            # 命中：返回 deep-copy，保护缓存不受外部修改影响
            return copy.deepcopy(cached[1])
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema_version") != SCHEMA_VERSION:
                logger.info(f"跳过旧格式会话（schema 不兼容）: {session_id}")
                return None
            session = Session.from_dict(data)
            self._cache_put(session_id, copy.deepcopy(session), mtime_ns)
            return session
        except Exception:
            return None

    def save(self, session: Session) -> None:
        """原子写入整个会话。"""
        session.updated_at = time.time()
        self._write_atomic(session.session_id, session.to_dict())
        self._list_cache = None

    def upsert_turn(self, session_id: str, turn: Turn) -> bool:
        """按 turn.id 原子直写：新增或替换会话中的一个 turn。

        用于 assistant turn 在 block 边界增量落盘，以及追加 user turn。
        """
        session = self.get(session_id)
        if not session:
            return False
        for i, t in enumerate(session.turns):
            if t.id == turn.id:
                session.turns[i] = turn
                break
        else:
            session.turns.append(turn)
        # 截断：最多保留 400 个 turn，超出丢弃早期
        if len(session.turns) > 400:
            session.turns = session.turns[-400:]
        session.updated_at = time.time()
        self._write_atomic(session_id, session.to_dict())
        self._list_cache = None
        return True

    def save_llm_context(
        self,
        session_id: str,
        llm_messages: list[dict[str, Any]],
        metadata: SessionMetadata | None = None,
    ) -> bool:
        """保存 LLM 上下文与元数据（不触碰 turns 渲染状态）。"""
        session = self.get(session_id)
        if not session:
            return False
        session.llm_messages = llm_messages
        if metadata is not None:
            session.metadata = metadata
        session.updated_at = time.time()
        self._write_atomic(session_id, session.to_dict())
        self._list_cache = None
        return True

    def list_sessions(
        self,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """列出最近会话（按 updated_at 升序，最新的在下方）。

        Args:
            limit: 返回最多条数
        """
        import os as _os
        dir_mtime = _os.path.getmtime(str(self._dir)) if self._dir.exists() else 0
        if self._list_cache is not None and dir_mtime == self._list_cache_ts:
            cached = self._list_cache
        else:
            cached = None

        if cached is not None:
            sessions = list(cached)
        else:
            sessions: list[dict[str, Any]] = []
            for path in self._dir.glob("*.json"):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("schema_version") != SCHEMA_VERSION:
                        continue  # 跳过旧格式会话
                    sessions.append({
                        "session_id": data.get("session_id", ""),
                        "title": data.get("title", ""),
                        "updated_at": data.get("updated_at", 0),
                        "message_count": len(data.get("turns", [])),
                        "source": data.get("source", "web") or "web",
                        "channel_user": data.get("channel_user", "") or "",
                    })
                except Exception:
                    continue
            # 按 updated_at 升序，最新的会话显示在列表下方
            sessions.sort(key=lambda s: s.get("updated_at", 0), reverse=False)
            self._list_cache = sessions
            self._list_cache_ts = dir_mtime

        return sessions[:limit]

    def delete(self, session_id: str) -> bool:
        """删除会话。"""
        path = self._path(session_id)
        if path.exists():
            path.unlink()
            self._list_cache = None
            self._session_cache.pop(session_id, None)
            return True
        return False

    def update_title(self, session_id: str, title: str) -> bool:
        """更新会话标题。"""
        session = self.get(session_id)
        if not session:
            return False
        session.title = title
        self.save(session)
        return True

    def get_recent_sessions(self, days: int = 2) -> list[Session]:
        """返回最近 N 天内更新的会话（按 updated_at 升序）。"""
        import time as _time
        cutoff = _time.time() - days * 86400
        sessions: list[Session] = []
        for path in self._dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("schema_version") != SCHEMA_VERSION:
                    continue
                session = Session.from_dict(data)
                if session.updated_at >= cutoff:
                    sessions.append(session)
            except Exception:
                continue
        sessions.sort(key=lambda s: s.updated_at)
        return sessions
