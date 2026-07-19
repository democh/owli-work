"""文件快照管理。

提供文件/目录快照的创建、比较和恢复功能，
用于 Agent 操作前的安全检查点。
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
from typing import Any

logger = logging.getLogger(__name__)


class FileSnapshot:
    """文件快照。

    记录指定路径下的所有文件内容哈希，
    支持快照比较和恢复。
    """

    def __init__(self, root: str) -> None:
        self.root = os.path.abspath(root)
        self.timestamp = time.time()
        self._files: dict[str, str] = {}  # rel_path -> sha256
        self._backup_dir: str | None = None

    def take(self) -> dict[str, Any]:
        """创建快照。

        扫描 root 目录下所有文件，记录内容哈希。
        同时备份所有文件到临时目录。

        Returns:
            dict with snapshot info
        """
        self._files.clear()
        file_count = 0

        # 创建备份目录
        self._backup_dir = os.path.join(
            self.root, ".owli-snapshots", str(int(self.timestamp))
        )
        os.makedirs(self._backup_dir, exist_ok=True)

        for dirpath, dirnames, filenames in os.walk(self.root):
            # 跳过隐藏目录和备份目录
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith('.') and
                os.path.join(dirpath, d) != self._backup_dir
            ]

            for filename in filenames:
                full_path = os.path.join(dirpath, filename)
                rel_path = os.path.relpath(full_path, self.root)

                try:
                    with open(full_path, "rb") as f:
                        content = f.read()
                    file_hash = hashlib.sha256(content).hexdigest()
                    self._files[rel_path] = file_hash

                    # 备份文件
                    backup_path = os.path.join(self._backup_dir, rel_path)
                    os.makedirs(os.path.dirname(backup_path), exist_ok=True)
                    shutil.copy2(full_path, backup_path)

                    file_count += 1
                except (PermissionError, OSError):
                    pass

        logger.info(f"快照已创建: {file_count} 个文件, root={self.root}")
        return {
            "timestamp": self.timestamp,
            "file_count": file_count,
            "root": self.root,
        }

    def diff(self) -> list[dict[str, Any]]:
        """比较当前文件系统与快照的差异。

        Returns:
            list of changed files with status
        """
        changes: list[dict[str, Any]] = []

        # 检查已存在的文件是否被修改
        current_files: set[str] = set()
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith('.') and
                os.path.join(dirpath, d) != self._backup_dir
            ]
            for filename in filenames:
                full_path = os.path.join(dirpath, filename)
                rel_path = os.path.relpath(full_path, self.root)
                current_files.add(rel_path)

                try:
                    with open(full_path, "rb") as f:
                        content = f.read()
                    current_hash = hashlib.sha256(content).hexdigest()

                    if rel_path in self._files:
                        if self._files[rel_path] != current_hash:
                            changes.append({
                                "path": rel_path,
                                "status": "modified",
                            })
                    else:
                        changes.append({
                            "path": rel_path,
                            "status": "added",
                        })
                except (PermissionError, OSError):
                    pass

        # 检查被删除的文件
        for rel_path in self._files:
            if rel_path not in current_files:
                changes.append({
                    "path": rel_path,
                    "status": "deleted",
                })

        return changes

    def restore(self, file_path: str | None = None) -> dict[str, Any]:
        """恢复文件到快照状态。

        Args:
            file_path: 指定文件恢复，None 则恢复全部

        Returns:
            dict with restore result
        """
        if not self._backup_dir or not os.path.exists(self._backup_dir):
            return {"error": "快照备份目录不存在"}

        restored_count = 0

        if file_path:
            # 恢复单个文件
            backup_path = os.path.join(self._backup_dir, file_path)
            target_path = os.path.join(self.root, file_path)

            if os.path.exists(backup_path):
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                shutil.copy2(backup_path, target_path)
                restored_count = 1
            elif file_path in self._files:
                # 文件在快照中存在但备份丢失 - 可能是新文件，删除它
                if os.path.exists(target_path):
                    os.remove(target_path)
                    restored_count = 1
        else:
            # 恢复全部
            for dirpath, _, filenames in os.walk(self._backup_dir):
                for filename in filenames:
                    backup_path = os.path.join(dirpath, filename)
                    rel_path = os.path.relpath(backup_path, self._backup_dir)
                    target_path = os.path.join(self.root, rel_path)
                    os.makedirs(os.path.dirname(target_path), exist_ok=True)
                    shutil.copy2(backup_path, target_path)
                    restored_count += 1

        logger.info(f"快照恢复完成: {restored_count} 个文件")
        return {"restored": restored_count}

    def cleanup(self) -> None:
        """清理快照备份。"""
        if self._backup_dir and os.path.exists(self._backup_dir):
            shutil.rmtree(self._backup_dir, ignore_errors=True)
            self._backup_dir = None


# ── 便捷函数 ──

def create_snapshot(root: str) -> FileSnapshot:
    """创建文件快照。"""
    snapshot = FileSnapshot(root)
    snapshot.take()
    return snapshot


def restore_snapshot(snapshot: FileSnapshot, file_path: str | None = None) -> dict[str, Any]:
    """从快照恢复。"""
    return snapshot.restore(file_path)
