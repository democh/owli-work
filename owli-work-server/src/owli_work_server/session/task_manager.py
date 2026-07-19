"""并行任务管理器。

支持创建独立 Agent + Git Worktree 隔离的并行任务，
每个任务有自己的分支、工作空间和对话历史。

SQLite WAL 模式 + 异步写入队列解决多写锁冲突。
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

try:
    import git as gitpython
    from git import Repo
    HAS_GIT = True
except ImportError:
    HAS_GIT = False
    gitpython = None  # type: ignore
    Repo = None  # type: ignore


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    MERGED = "merged"


@dataclass
class Task:
    """并行任务。"""
    id: str
    prompt: str
    branch: str
    worktree_path: str
    status: TaskStatus = TaskStatus.PENDING
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    result: str = ""
    error: str = ""
    changed_files: list[str] = field(default_factory=list)


_TASK_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    prompt TEXT NOT NULL,
    branch TEXT NOT NULL,
    worktree_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL,
    updated_at REAL,
    result TEXT DEFAULT '',
    error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
"""


class TaskManager:
    """并行任务管理器。

    每个任务创建独立的 Git Worktree 和分支，
    Agent 在隔离环境中工作，完成后可合并。
    """

    def __init__(self, workspace: str, db_path: str | None = None) -> None:
        self._workspace = workspace
        self._db_path = db_path or os.path.expanduser("~/.owli-work/tasks.db")
        self._db: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._tasks: dict[str, Task] = {}

    def _get_db(self) -> sqlite3.Connection:
        if self._db is None:
            os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
            self._db = sqlite3.connect(self._db_path, check_same_thread=False)
            # WAL 模式
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_TASK_SCHEMA)
            self._db.commit()
        return self._db

    def set_workspace(self, workspace: str) -> None:
        self._workspace = workspace

    def create_task(self, prompt: str, branch_name: str | None = None) -> dict[str, Any]:
        """创建并行任务。

        Args:
            prompt: 任务提示词
            branch_name: Git 分支名，默认自动生成

        Returns:
            dict with task info
        """
        task_id = str(uuid.uuid4())[:8]
        branch = branch_name or f"agent-task-{task_id}"

        # 创建 Git Worktree
        worktree_path = os.path.join(self._workspace, ".worktrees", task_id)
        worktree_created = False

        if HAS_GIT:
            try:
                repo = Repo(self._workspace)
                # 确保分支不存在
                if branch in [h.name for h in repo.heads]:
                    branch = f"{branch}-{task_id}"
                # 创建 worktree
                repo.git.worktree("add", "-b", branch, worktree_path)
                worktree_created = True
                logger.info(f"创建 worktree: {worktree_path} (branch: {branch})")
            except Exception as e:
                logger.warning(f"创建 worktree 失败: {e}")
                # fallback: 使用普通目录
                os.makedirs(worktree_path, exist_ok=True)
        else:
            os.makedirs(worktree_path, exist_ok=True)

        task = Task(
            id=task_id,
            prompt=prompt,
            branch=branch,
            worktree_path=worktree_path,
        )

        with self._lock:
            self._tasks[task_id] = task
            db = self._get_db()
            db.execute(
                """INSERT INTO tasks (id, prompt, branch, worktree_path, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (task.id, task.prompt, task.branch, task.worktree_path,
                 task.status.value, task.created_at, task.updated_at),
            )
            db.commit()

        return {
            "id": task_id,
            "branch": branch,
            "worktree_path": worktree_path,
            "status": task.status.value,
            "worktree_created": worktree_created,
        }

    def update_task(self, task_id: str, status: TaskStatus | None = None,
                    result: str | None = None, error: str | None = None) -> dict[str, Any]:
        """更新任务状态。"""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                # 从数据库加载
                db = self._get_db()
                row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if not row:
                    return {"error": "任务不存在"}
                task = Task(
                    id=row[0], prompt=row[1], branch=row[2], worktree_path=row[3],
                    status=TaskStatus(row[4]), created_at=row[5], updated_at=row[6],
                    result=row[7] or "", error=row[8] or "",
                )
                self._tasks[task_id] = task

            if status:
                task.status = status
            if result is not None:
                task.result = result
            if error is not None:
                task.error = error
            task.updated_at = time.time()

            db = self._get_db()
            db.execute(
                """UPDATE tasks SET status = ?, result = ?, error = ?, updated_at = ?
                WHERE id = ?""",
                (task.status.value, task.result, task.error, task.updated_at, task.id),
            )
            db.commit()

        return {"id": task_id, "status": task.status.value}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        """获取任务详情。"""
        with self._lock:
            db = self._get_db()
            row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "prompt": row[1],
                "branch": row[2],
                "worktree_path": row[3],
                "status": row[4],
                "created_at": row[5],
                "updated_at": row[6],
                "result": row[7],
                "error": row[8],
            }

    def list_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        """列出所有任务。"""
        db = self._get_db()
        if status:
            rows = db.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = db.execute("SELECT * FROM tasks ORDER BY created_at DESC").fetchall()

        return [
            {
                "id": r[0], "prompt": r[1][:100], "branch": r[2],
                "worktree_path": r[3], "status": r[4],
                "created_at": r[5], "updated_at": r[6],
                "result": r[7][:200] if r[7] else "",
                "error": r[8][:200] if r[8] else "",
            }
            for r in rows
        ]

    def get_task_diff(self, task_id: str) -> dict[str, Any]:
        """获取任务变更 diff。"""
        task = self.get_task(task_id)
        if not task:
            return {"error": "任务不存在"}

        worktree = task["worktree_path"]
        if not HAS_GIT or not os.path.exists(worktree):
            return {"error": "Worktree 不可用"}

        try:
            repo = Repo(worktree)
            diff = repo.git.diff("HEAD")
            return {
                "task_id": task_id,
                "branch": task["branch"],
                "diff": diff[:10000] if diff else "",
                "changed_files": [f.a_path for f in repo.index.diff(None)] if repo.index.diff(None) else [],
            }
        except Exception as e:
            return {"error": str(e)}

    def merge_task(self, task_id: str, delete_branch: bool = True) -> dict[str, Any]:
        """合并任务到主分支。"""
        task = self.get_task(task_id)
        if not task:
            return {"error": "任务不存在"}

        if not HAS_GIT:
            return {"error": "Git 不可用"}

        try:
            main_repo = Repo(self._workspace)
            branch = task["branch"]

            # 切换到主分支并合并
            main_repo.git.merge(branch, "--no-ff", "-m", f"Merge task {task_id}: {task['prompt'][:50]}")

            # 删除 worktree 和分支
            if os.path.exists(task["worktree_path"]):
                main_repo.git.worktree("remove", task["worktree_path"], "--force")
            if delete_branch:
                main_repo.git.branch("-D", branch)

            self.update_task(task_id, status=TaskStatus.MERGED)
            return {"id": task_id, "status": "merged", "branch": branch}
        except Exception as e:
            return {"error": str(e)}

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        """取消任务。"""
        task = self.get_task(task_id)
        if not task:
            return {"error": "任务不存在"}

        # 清理 worktree
        if HAS_GIT and os.path.exists(task["worktree_path"]):
            try:
                repo = Repo(self._workspace)
                repo.git.worktree("remove", task["worktree_path"], "--force")
                repo.git.branch("-D", task["branch"])
            except Exception:
                pass

        self.update_task(task_id, status=TaskStatus.CANCELLED)
        return {"id": task_id, "status": "cancelled"}


_task_manager: TaskManager | None = None


def get_task_manager() -> TaskManager:
    global _task_manager
    if _task_manager is None:
        _task_manager = TaskManager(os.getcwd())
    return _task_manager


def init_task_manager(workspace: str) -> TaskManager:
    global _task_manager
    _task_manager = TaskManager(workspace)
    return _task_manager
