"""变更暂存管理器。

在 suggest 模式下，Agent 的文件修改先暂存为 pending change，
等待用户 Accept（真正写入）或 Reject（丢弃）。
"""
from __future__ import annotations

import difflib
import logging
import os
import threading
import time
import uuid
from typing import Any

logger = logging.getLogger(__name__)


class PendingChange:
    """单个待审批的文件变更。"""

    def __init__(
        self,
        file_path: str,
        original_content: str,
        new_content: str,
        change_type: str = "edit",  # edit / create / delete
        source: str = "agent",      # agent / user
    ) -> None:
        self.id = str(uuid.uuid4())[:8]
        self.file_path = file_path
        self.original_content = original_content
        self.new_content = new_content
        self.change_type = change_type
        self.source = source
        self.created_at = time.time()
        self.status = "pending"  # pending / accepted / rejected

    @property
    def diff(self) -> str:
        """生成 unified diff。"""
        old_lines = self.original_content.splitlines(keepends=True)
        new_lines = self.new_content.splitlines(keepends=True)
        diff_lines = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile=f"a/{self.file_path}",
            tofile=f"b/{self.file_path}",
        ))
        return "".join(diff_lines)

    @property
    def added_lines(self) -> int:
        diff = self.diff
        return sum(1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))

    @property
    def removed_lines(self) -> int:
        diff = self.diff
        return sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "file_path": self.file_path,
            "change_type": self.change_type,
            "source": self.source,
            "status": self.status,
            "created_at": self.created_at,
            "diff": self.diff,
            "added_lines": self.added_lines,
            "removed_lines": self.removed_lines,
        }


class PendingChangeManager:
    """变更暂存管理器。"""

    def __init__(self, workspace: str | None = None) -> None:
        self._workspace = workspace or os.getcwd()
        self._pending: dict[str, PendingChange] = {}  # id -> change
        self._file_changes: dict[str, str] = {}  # file_path -> change_id (latest)
        self._lock = threading.Lock()
        self._event_callbacks: list = []

    def set_workspace(self, workspace: str) -> None:
        self._workspace = workspace

    def register_event_callback(self, callback) -> None:
        """注册事件回调（用于 WebSocket 推送）。"""
        self._event_callbacks.append(callback)

    def _emit_event(self, event: dict[str, Any]) -> None:
        """发射事件。"""
        for cb in self._event_callbacks:
            try:
                cb(event)
            except Exception:
                pass

    def stage_change(
        self,
        file_path: str,
        new_content: str,
        change_type: str = "edit",
        source: str = "agent",
    ) -> PendingChange:
        """暂存一个文件变更。

        Args:
            file_path: 文件路径（相对 workspace）
            new_content: 新文件内容
            change_type: edit / create / delete
            source: 变更来源

        Returns:
            PendingChange 对象
        """
        full_path = os.path.join(self._workspace, file_path)

        # 读取原始内容
        original_content = ""
        try:
            if os.path.exists(full_path):
                with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                    original_content = f.read()
        except Exception:
            pass

        # 如果内容没变，不暂存
        if original_content == new_content and change_type == "edit":
            raise ValueError("文件内容无变化")

        with self._lock:
            change = PendingChange(
                file_path=file_path,
                original_content=original_content,
                new_content=new_content,
                change_type=change_type,
                source=source,
            )
            self._pending[change.id] = change
            self._file_changes[file_path] = change.id

        logger.info(f"变更已暂存: {file_path} (id={change.id}, type={change_type})")

        self._emit_event({
            "type": "file_change_pending",
            "change_id": change.id,
            "file_path": file_path,
            "change_type": change_type,
            "added_lines": change.added_lines,
            "removed_lines": change.removed_lines,
        })

        return change

    def accept_change(self, change_id: str) -> dict[str, Any]:
        """接受变更（真正写入文件）。

        Args:
            change_id: 变更 ID

        Returns:
            dict with result
        """
        with self._lock:
            change = self._pending.get(change_id)
            if not change:
                return {"error": "变更不存在"}
            if change.status != "pending":
                return {"error": f"变更状态为 {change.status}，无法接受"}

            full_path = os.path.join(self._workspace, change.file_path)

            try:
                # 确保目录存在
                os.makedirs(os.path.dirname(full_path), exist_ok=True)

                if change.change_type == "delete":
                    if os.path.exists(full_path):
                        os.remove(full_path)
                else:
                    with open(full_path, "w", encoding="utf-8") as f:
                        f.write(change.new_content)

                change.status = "accepted"
                # 清理文件映射
                if self._file_changes.get(change.file_path) == change_id:
                    del self._file_changes[change.file_path]

                logger.info(f"变更已接受: {change.file_path}")

                self._emit_event({
                    "type": "file_change_accepted",
                    "change_id": change.id,
                    "file_path": change.file_path,
                })

                return {"success": True, "file_path": change.file_path}

            except Exception as e:
                return {"error": f"写入文件失败: {e}"}

    def reject_change(self, change_id: str) -> dict[str, Any]:
        """拒绝变更（丢弃）。

        Args:
            change_id: 变更 ID

        Returns:
            dict with result
        """
        with self._lock:
            change = self._pending.get(change_id)
            if not change:
                return {"error": "变更不存在"}
            if change.status != "pending":
                return {"error": f"变更状态为 {change.status}，无法拒绝"}

            change.status = "rejected"
            if self._file_changes.get(change.file_path) == change_id:
                del self._file_changes[change.file_path]

            logger.info(f"变更已拒绝: {change.file_path}")

            self._emit_event({
                "type": "file_change_rejected",
                "change_id": change.id,
                "file_path": change.file_path,
            })

            return {"success": True, "file_path": change.file_path}

    def accept_all(self) -> dict[str, Any]:
        """接受所有待处理变更。"""
        results = []
        with self._lock:
            pending_ids = [cid for cid, c in self._pending.items() if c.status == "pending"]
        for cid in pending_ids:
            results.append(self.accept_change(cid))
        return {"accepted": len([r for r in results if r.get("success")]), "total": len(results)}

    def reject_all(self) -> dict[str, Any]:
        """拒绝所有待处理变更。"""
        results = []
        with self._lock:
            pending_ids = [cid for cid, c in self._pending.items() if c.status == "pending"]
        for cid in pending_ids:
            results.append(self.reject_change(cid))
        return {"rejected": len([r for r in results if r.get("success")]), "total": len(results)}

    def list_pending(self) -> list[dict[str, Any]]:
        """列出所有待处理变更。"""
        with self._lock:
            return [
                c.to_dict() for c in self._pending.values()
                if c.status == "pending"
            ]

    def get_change(self, change_id: str) -> dict[str, Any] | None:
        """获取单个变更详情。"""
        with self._lock:
            change = self._pending.get(change_id)
            if not change:
                return None
            return change.to_dict()

    def has_pending(self, file_path: str) -> bool:
        """检查指定文件是否有待处理变更。"""
        with self._lock:
            change_id = self._file_changes.get(file_path)
            if not change_id:
                return False
            change = self._pending.get(change_id)
            return change is not None and change.status == "pending"

    def clear(self) -> None:
        """清空所有变更（包括已处理的）。"""
        with self._lock:
            self._pending.clear()
            self._file_changes.clear()


# ── 全局单例 ──

_pending_manager: PendingChangeManager | None = None


def get_pending_manager() -> PendingChangeManager:
    """获取全局变更暂存管理器。"""
    global _pending_manager
    if _pending_manager is None:
        _pending_manager = PendingChangeManager()
    return _pending_manager


def init_pending_manager(workspace: str) -> PendingChangeManager:
    """初始化变更暂存管理器。"""
    global _pending_manager
    _pending_manager = PendingChangeManager(workspace)
    return _pending_manager
