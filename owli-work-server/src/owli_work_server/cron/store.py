"""定时任务存储：基于 SQLite 的 cron 任务持久化。

数据库路径：{workspace}/schedules/cron_tasks.db
表结构：
  - cron_tasks: 任务定义（名称、类型、调度、命令、状态）
  - cron_runs:  执行历史记录
"""
from __future__ import annotations

import logging
import os
import sqlite3
import uuid
from datetime import datetime
from threading import Lock

logger = logging.getLogger(__name__)

# 合法任务类型
VALID_TASK_TYPES = {"shell", "agent"}

# cron 别名映射
_CRON_ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

# 建表 SQL
_CREATE_TASKS_SQL = """\
CREATE TABLE IF NOT EXISTS cron_tasks (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT DEFAULT '',
    task_type   TEXT NOT NULL,
    schedule    TEXT NOT NULL,
    is_once     INTEGER DEFAULT 0,
    command     TEXT NOT NULL,
    enabled     INTEGER DEFAULT 1,
    last_run    TEXT,
    next_run    TEXT,
    last_status TEXT,
    last_error  TEXT,
    run_count   INTEGER DEFAULT 0,
    created_at  TEXT,
    updated_at  TEXT
)
"""

_CREATE_RUNS_SQL = """\
CREATE TABLE IF NOT EXISTS cron_runs (
    id          TEXT PRIMARY KEY,
    task_id     TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT,
    output      TEXT,
    error       TEXT,
    FOREIGN KEY (task_id) REFERENCES cron_tasks(id) ON DELETE CASCADE
)
"""

_CREATE_RUNS_INDEX_SQL = """\
CREATE INDEX IF NOT EXISTS idx_cron_runs_task_id ON cron_runs(task_id, started_at DESC)
"""

_CREATE_TASKS_INDEX_SQL = """\
CREATE INDEX IF NOT EXISTS idx_cron_tasks_next_run ON cron_tasks(next_run) WHERE enabled = 1
"""


def _row_to_dict(row: sqlite3.Row | tuple, keys: list[str]) -> dict:
    """将 sqlite 行转为字典。"""
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(keys, row))


def _normalize_task(data: dict) -> dict:
    """规范化任务数据：补默认值、校正类型。"""
    result = dict(data)
    # task_type 校验
    tt = result.get("task_type", "shell")
    if tt not in VALID_TASK_TYPES:
        tt = "shell"
    result["task_type"] = tt
    # is_once → int
    result["is_once"] = 1 if result.get("is_once") else 0
    # 可选字段补空串
    result.setdefault("description", "")
    result.setdefault("enabled", 1)
    return result


class CronStore:
    """定时任务存储（线程安全）。"""

    _TASK_KEYS = [
        "id", "name", "description", "task_type", "schedule", "is_once",
        "command", "enabled", "last_run", "next_run", "last_status",
        "last_error", "run_count", "created_at", "updated_at",
    ]
    _RUN_KEYS = [
        "id", "task_id", "started_at", "finished_at", "status", "output", "error",
    ]

    def __init__(self, workspace: str) -> None:
        self._db_path = os.path.join(workspace, "schedules", "cron_tasks.db")
        self._lock = Lock()
        self._init_db()

    def _init_db(self) -> None:
        """创建目录、数据库文件与表结构。"""
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA encoding='UTF-8'")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(_CREATE_TASKS_SQL)
            conn.execute(_CREATE_RUNS_SQL)
            conn.execute(_CREATE_RUNS_INDEX_SQL)
            conn.execute(_CREATE_TASKS_INDEX_SQL)
            conn.commit()
        finally:
            conn.close()
        logger.info(f"CronStore 已初始化: {self._db_path}")

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ── CRUD ──

    def add_task(self, data: dict) -> dict:
        """创建定时任务，自动计算 next_run。

        Args:
            data: 至少包含 name, task_type, schedule, command；
                  可选 description, is_once

        Returns:
            完整的任务记录（含 id, created_at, next_run 等）
        """
        name = (data.get("name") or "").strip()
        if not name:
            raise ValueError("name 不能为空")
        schedule = (data.get("schedule") or "").strip()
        if not schedule:
            raise ValueError("schedule 不能为空")
        command = (data.get("command") or "").strip()
        if not command:
            raise ValueError("command 不能为空")

        normalized = _normalize_task(data)

        # 校验 schedule 格式
        next_run = self._compute_next_run(
            normalized["schedule"], bool(normalized["is_once"])
        )

        now = datetime.now().isoformat()
        task_id = f"cron-{uuid.uuid4().hex[:12]}"

        record = {
            "id": task_id,
            "name": name,
            "description": normalized["description"],
            "task_type": normalized["task_type"],
            "schedule": normalized["schedule"],
            "is_once": normalized["is_once"],
            "command": command,
            "enabled": 1,
            "last_run": None,
            "next_run": next_run,
            "last_status": None,
            "last_error": None,
            "run_count": 0,
            "created_at": now,
            "updated_at": now,
        }

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """INSERT INTO cron_tasks
                       (id, name, description, task_type, schedule, is_once,
                        command, enabled, last_run, next_run, last_status,
                        last_error, run_count, created_at, updated_at)
                       VALUES
                       (:id, :name, :description, :task_type, :schedule, :is_once,
                        :command, :enabled, :last_run, :next_run, :last_status,
                        :last_error, :run_count, :created_at, :updated_at)""",
                    record,
                )
                conn.commit()
            finally:
                conn.close()

        logger.info(f"定时任务已创建: {task_id} - {name} (next_run={next_run})")
        return record

    def list_tasks(self, enabled_only: bool = False) -> list[dict]:
        """列出所有任务。"""
        query = "SELECT * FROM cron_tasks"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY created_at ASC"

        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(query)
                rows = cursor.fetchall()
            finally:
                conn.close()

        return [_row_to_dict(r, self._TASK_KEYS) for r in rows]

    def get_task(self, task_id: str) -> dict | None:
        """获取单个任务。"""
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(
                    "SELECT * FROM cron_tasks WHERE id = ?", (task_id,)
                )
                row = cursor.fetchone()
            finally:
                conn.close()

        return _row_to_dict(row, self._TASK_KEYS) if row else None

    def update_task(self, task_id: str, data: dict) -> dict | None:
        """部分更新任务。如果 schedule 或 is_once 变化，重新计算 next_run。

        Args:
            task_id: 任务 ID
            data: 仅包含需要更新的字段

        Returns:
            更新后的完整记录，若 ID 不存在返回 None
        """
        updatable_fields = {
            "name", "description", "task_type", "schedule",
            "is_once", "command",
        }
        updates = {k: v for k, v in data.items() if k in updatable_fields}

        existing = self.get_task(task_id)
        if existing is None:
            return None

        if not updates:
            return existing

        # is_once → int
        if "is_once" in updates:
            updates["is_once"] = 1 if updates["is_once"] else 0
        # task_type 校验
        if "task_type" in updates and updates["task_type"] not in VALID_TASK_TYPES:
            updates["task_type"] = "shell"

        # 如果 schedule 或 is_once 变化，重新计算 next_run
        new_schedule = updates.get("schedule", existing["schedule"])
        new_is_once = updates.get("is_once", existing["is_once"])
        next_run = self._compute_next_run(new_schedule, bool(new_is_once))
        updates["next_run"] = next_run

        updates["updated_at"] = datetime.now().isoformat()

        set_clauses = ", ".join(f"{k} = :{k}" for k in updates)
        params = dict(updates)
        params["id"] = task_id

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    f"UPDATE cron_tasks SET {set_clauses} WHERE id = :id", params
                )
                conn.commit()
                cursor = conn.execute(
                    "SELECT * FROM cron_tasks WHERE id = ?", (task_id,)
                )
                row = cursor.fetchone()
            finally:
                conn.close()

        if row:
            logger.info(f"定时任务已更新: {task_id}")
            return _row_to_dict(row, self._TASK_KEYS)
        return None

    def delete_task(self, task_id: str) -> bool:
        """删除任务（同时级联删除执行历史）。"""
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("DELETE FROM cron_runs WHERE task_id = ?", (task_id,))
                cursor = conn.execute(
                    "DELETE FROM cron_tasks WHERE id = ?", (task_id,)
                )
                conn.commit()
                deleted = cursor.rowcount > 0
            finally:
                conn.close()

        if deleted:
            logger.info(f"定时任务已删除: {task_id}")
        return deleted

    def toggle_task(self, task_id: str, enabled: bool) -> dict | None:
        """启用/禁用任务。启用时重新计算 next_run。"""
        existing = self.get_task(task_id)
        if existing is None:
            return None

        now = datetime.now().isoformat()
        next_run = None
        if enabled:
            next_run = self._compute_next_run(
                existing["schedule"], bool(existing["is_once"])
            )

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """UPDATE cron_tasks
                       SET enabled = ?, next_run = ?, updated_at = ?
                       WHERE id = ?""",
                    (1 if enabled else 0, next_run, now, task_id),
                )
                conn.commit()
                cursor = conn.execute(
                    "SELECT * FROM cron_tasks WHERE id = ?", (task_id,)
                )
                row = cursor.fetchone()
            finally:
                conn.close()

        if row:
            state = "启用" if enabled else "禁用"
            logger.info(f"定时任务已{state}: {task_id}")
            return _row_to_dict(row, self._TASK_KEYS)
        return None

    # ── 调度查询 ──

    def get_due_tasks(self) -> list[dict]:
        """获取所有到期任务（next_run <= now 且 enabled）。"""
        now = datetime.now().isoformat()
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(
                    """SELECT * FROM cron_tasks
                       WHERE enabled = 1
                         AND next_run IS NOT NULL
                         AND next_run <= ?
                       ORDER BY next_run ASC""",
                    (now,),
                )
                rows = cursor.fetchall()
            finally:
                conn.close()

        return [_row_to_dict(r, self._TASK_KEYS) for r in rows]

    def mark_running(self, task_id: str) -> str:
        """标记任务开始执行，返回 run_id。"""
        now = datetime.now().isoformat()
        run_id = f"run-{uuid.uuid4().hex[:12]}"

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """INSERT INTO cron_runs (id, task_id, started_at, status)
                       VALUES (?, ?, ?, 'running')""",
                    (run_id, task_id, now),
                )
                conn.execute(
                    """UPDATE cron_tasks
                       SET last_status = 'running', last_run = ?, updated_at = ?
                       WHERE id = ?""",
                    (now, now, task_id),
                )
                conn.commit()
            finally:
                conn.close()

        return run_id

    def mark_finished(
        self, run_id: str, task_id: str, status: str,
        output: str, error: str,
    ) -> None:
        """标记任务执行完成，更新执行历史和任务状态。"""
        now = datetime.now().isoformat()

        # 截断输出到合理长度
        if output and len(output) > 10000:
            output = output[:10000] + f"\n... (输出已截断，总长度 {len(output)} 字符)"
        if error and len(error) > 5000:
            error = error[:5000] + f"\n... (错误已截断)"

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    """UPDATE cron_runs
                       SET finished_at = ?, status = ?, output = ?, error = ?
                       WHERE id = ?""",
                    (now, status, output, error, run_id),
                )
                # 更新任务状态
                # 如果是一次性任务且执行成功，自动禁用
                task = None
                cursor = conn.execute(
                    "SELECT is_once, enabled FROM cron_tasks WHERE id = ?",
                    (task_id,),
                )
                row = cursor.fetchone()
                if row:
                    is_once = row[0]
                    if is_once and status == "success":
                        conn.execute(
                            """UPDATE cron_tasks
                               SET last_status = ?, last_error = ?,
                                   next_run = NULL, enabled = 0,
                                   run_count = run_count + 1,
                                   updated_at = ?
                               WHERE id = ?""",
                            (status, error, now, task_id),
                        )
                    else:
                        # 重新计算 next_run（非一次性任务）
                        cursor2 = conn.execute(
                            "SELECT schedule, is_once FROM cron_tasks WHERE id = ?",
                            (task_id,),
                        )
                        row2 = cursor2.fetchone()
                        next_run = None
                        if row2 and not row2[1]:
                            next_run = self._compute_next_run(row2[0], False)
                        conn.execute(
                            """UPDATE cron_tasks
                               SET last_status = ?, last_error = ?,
                                   next_run = ?, run_count = run_count + 1,
                                   updated_at = ?
                               WHERE id = ?""",
                            (status, error, next_run, now, task_id),
                        )
                conn.commit()
            finally:
                conn.close()

    def get_runs(self, task_id: str, limit: int = 20) -> list[dict]:
        """获取任务的执行历史。"""
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.execute(
                    """SELECT * FROM cron_runs
                       WHERE task_id = ?
                       ORDER BY started_at DESC
                       LIMIT ?""",
                    (task_id, limit),
                )
                rows = cursor.fetchall()
            finally:
                conn.close()

        return [_row_to_dict(r, self._RUN_KEYS) for r in rows]

    # ── 调度时间计算 ──

    def _compute_next_run(
        self, schedule: str, is_once: bool
    ) -> str | None:
        """计算下次执行时间。

        Args:
            schedule: cron 表达式或别名；is_once=True 时为 ISO8601 时间
            is_once: 是否一次性任务

        Returns:
            ISO8601 时间字符串，或 None（无法计算时）
        """
        if not schedule:
            return None

        if is_once:
            # 一次性任务：直接使用 schedule 作为执行时间
            try:
                dt = datetime.fromisoformat(schedule)
                return dt.isoformat()
            except ValueError:
                logger.warning(f"一次性任务时间格式无效: {schedule}")
                return None

        # cron 表达式
        expr = _CRON_ALIASES.get(schedule.strip().lower(), schedule.strip())
        try:
            from croniter import croniter
            now = datetime.now()
            cron = croniter(expr, now)
            next_dt = cron.get_next(datetime)
            return next_dt.isoformat()
        except Exception as e:
            logger.warning(f"cron 表达式无效 '{schedule}': {e}")
            return None


# ── 模块级单例 ──

_store: CronStore | None = None


def get_cron_store(workspace: str | None = None) -> CronStore:
    """获取 CronStore 单例。

    首次调用必须提供 workspace 参数以初始化数据库路径。
    后续调用可省略 workspace。
    """
    global _store
    if _store is None:
        if workspace is None:
            workspace = os.getenv("WORKSPACE_DIR") or os.getcwd()
        _store = CronStore(workspace)
    return _store


def reset_cron_store() -> None:
    """重置单例（主要用于测试）。"""
    global _store
    _store = None

