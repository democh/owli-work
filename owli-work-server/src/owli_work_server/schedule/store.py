"""行程存储：基于 SQLite 的日程事件持久化。

数据库路径：{workspace}/schedules/calendar.db
表结构：events(id, title, description, start_time, end_time, all_day, location, category, color, recurrence, created_at, updated_at)
"""
from __future__ import annotations

import logging
import os
import sqlite3
import uuid
from datetime import datetime
from threading import Lock

logger = logging.getLogger(__name__)

# 合法分类
VALID_CATEGORIES = {"work", "personal", "important", "other"}

# 建表 SQL
_CREATE_TABLE_SQL = """\
CREATE TABLE IF NOT EXISTS events (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT DEFAULT '',
    start_time  TEXT NOT NULL,
    end_time    TEXT,
    all_day     INTEGER DEFAULT 0,
    location    TEXT DEFAULT '',
    category    TEXT DEFAULT 'other',
    color       TEXT,
    recurrence  TEXT,
    created_at  TEXT,
    updated_at  TEXT
)
"""

# 索引：加速时间范围查询
_CREATE_INDEX_SQL = """\
CREATE INDEX IF NOT EXISTS idx_events_start_time ON events(start_time)
"""


def _row_to_dict(row: sqlite3.Row | tuple) -> dict:
    """将 sqlite 行转为字典。"""
    if isinstance(row, sqlite3.Row):
        return dict(row)
    # tuple 回退（不应发生，但防御）
    keys = [
        "id", "title", "description", "start_time", "end_time",
        "all_day", "location", "category", "color", "recurrence",
        "created_at", "updated_at",
    ]
    return dict(zip(keys, row))


def _normalize_event(data: dict) -> dict:
    """规范化行程数据：补默认值、校正类型。"""
    result = dict(data)
    # all_day → int
    result["all_day"] = 1 if result.get("all_day") else 0
    # category 默认 other
    cat = result.get("category", "other")
    if cat not in VALID_CATEGORIES:
        cat = "other"
    result["category"] = cat
    # 可选字段补空串
    result.setdefault("description", "")
    result.setdefault("location", "")
    result.setdefault("color", None)
    result.setdefault("recurrence", None)
    return result


class ScheduleStore:
    """行程事件存储（线程安全）。"""

    def __init__(self, workspace: str) -> None:
        self._db_path = os.path.join(workspace, "schedules", "calendar.db")
        self._lock = Lock()
        self._init_db()

    def _init_db(self) -> None:
        """创建目录、数据库文件与表结构。"""
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA encoding='UTF-8'")
            conn.execute(_CREATE_TABLE_SQL)
            conn.execute(_CREATE_INDEX_SQL)
            conn.commit()
        finally:
            conn.close()
        logger.info(f"ScheduleStore 已初始化: {self._db_path}")

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ── CRUD ──

    def add_event(self, data: dict) -> dict:
        """添加行程事件。

        Args:
            data: 至少包含 title 和 start_time；可选 end_time, all_day,
                  description, location, category, color, recurrence

        Returns:
            完整的行程记录（含 id, created_at, updated_at）
        """
        title = (data.get("title") or "").strip()
        if not title:
            raise ValueError("title 不能为空")
        start_time = (data.get("start_time") or "").strip()
        if not start_time:
            raise ValueError("start_time 不能为空")

        normalized = _normalize_event(data)
        now = datetime.now().isoformat()
        event_id = f"evt-{uuid.uuid4().hex[:12]}"

        record = {
            "id": event_id,
            "title": title,
            "description": normalized["description"],
            "start_time": start_time,
            "end_time": normalized.get("end_time") or None,
            "all_day": normalized["all_day"],
            "location": normalized["location"],
            "category": normalized["category"],
            "color": normalized["color"],
            "recurrence": normalized["recurrence"],
            "created_at": now,
            "updated_at": now,
        }

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """INSERT INTO events
                       (id, title, description, start_time, end_time, all_day,
                        location, category, color, recurrence, created_at, updated_at)
                       VALUES
                       (:id, :title, :description, :start_time, :end_time, :all_day,
                        :location, :category, :color, :recurrence, :created_at, :updated_at)""",
                    record,
                )
                conn.commit()
            finally:
                conn.close()

        logger.info(f"行程已添加: {event_id} - {title}")
        return record

    def list_events(self, start: str | None = None, end: str | None = None,
                    category: str | None = None) -> list[dict]:
        """查询时间范围内的行程。

        使用重叠判断：event.start_time < end AND (event.end_time IS NULL OR event.end_time > start)

        Args:
            start: ISO8601 起始（含），None 表示不限制
            end: ISO8601 结束（不含），None 表示不限制
            category: 按分类过滤

        Returns:
            按 start_time 升序排列的行程列表
        """
        query = "SELECT * FROM events WHERE 1=1"
        params: list = []

        if start:
            query += " AND (end_time IS NULL OR end_time > ?)"
            params.append(start)
        if end:
            query += " AND start_time < ?"
            params.append(end)
        if category:
            query += " AND category = ?"
            params.append(category)

        query += " ORDER BY start_time ASC"

        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(query, params)
                rows = cursor.fetchall()
            finally:
                conn.close()

        return [_row_to_dict(r) for r in rows]

    def get_event(self, event_id: str) -> dict | None:
        """获取单个行程。"""
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,))
                row = cursor.fetchone()
            finally:
                conn.close()

        return _row_to_dict(row) if row else None

    def update_event(self, event_id: str, data: dict) -> dict | None:
        """部分更新行程。

        Args:
            event_id: 行程 ID
            data: 仅包含需要更新的字段

        Returns:
            更新后的完整记录，若 ID 不存在返回 None
        """
        # 可更新字段白名单
        updatable_fields = {
            "title", "description", "start_time", "end_time",
            "all_day", "location", "category", "color", "recurrence",
        }
        updates = {k: v for k, v in data.items() if k in updatable_fields}

        if not updates:
            existing = self.get_event(event_id)
            return existing

        # all_day → int
        if "all_day" in updates:
            updates["all_day"] = 1 if updates["all_day"] else 0
        # category 校验
        if "category" in updates and updates["category"] not in VALID_CATEGORIES:
            updates["category"] = "other"

        updates["updated_at"] = datetime.now().isoformat()

        set_clauses = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [event_id]

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(f"UPDATE events SET {set_clauses} WHERE id = ?", params)
                conn.commit()
                cursor = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,))
                row = cursor.fetchone()
            finally:
                conn.close()

        if row:
            logger.info(f"行程已更新: {event_id}")
            return _row_to_dict(row)
        return None

    def delete_event(self, event_id: str) -> bool:
        """删除行程。"""
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
                conn.commit()
                deleted = cursor.rowcount > 0
            finally:
                conn.close()

        if deleted:
            logger.info(f"行程已删除: {event_id}")
        return deleted

    def search_events(self, keyword: str) -> list[dict]:
        """按关键词搜索行程（标题 + 描述模糊匹配）。"""
        pattern = f"%{keyword}%"
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(
                    """SELECT * FROM events
                       WHERE title LIKE ? OR description LIKE ?
                       ORDER BY start_time DESC""",
                    (pattern, pattern),
                )
                rows = cursor.fetchall()
            finally:
                conn.close()

        return [_row_to_dict(r) for r in rows]


# ── 模块级单例 ──

_store: ScheduleStore | None = None


def get_schedule_store(workspace: str | None = None) -> ScheduleStore:
    """获取 ScheduleStore 单例。

    首次调用必须提供 workspace 参数以初始化数据库路径。
    后续调用可省略 workspace。
    """
    global _store
    if _store is None:
        if workspace is None:
            # 回退：尝试环境变量或当前目录
            workspace = os.getenv("WORKSPACE_DIR") or os.getcwd()
        _store = ScheduleStore(workspace)
    return _store


def reset_schedule_store() -> None:
    """重置单例（主要用于测试）。"""
    global _store
    _store = None

