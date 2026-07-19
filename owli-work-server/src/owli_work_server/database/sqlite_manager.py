"""SQLite 文件级管理器：创建、列表、删除 .db 文件。

提供独立于数据库连接的文件管理能力，支持：
- 创建新的 SQLite 数据库文件
- 列出工作目录下所有 .db 文件及基本信息
- 删除数据库文件（需确认无活跃连接）
- 获取单个数据库文件详情
"""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def _get_default_db_dir() -> str:
    """获取默认 SQLite 数据库存储目录。"""
    env_dir = os.getenv("SQLITE_DB_DIR", "workspace/databases")
    if os.path.isabs(env_dir):
        return env_dir
    # 相对于项目根目录（workspace 的父目录）
    base = Path(__file__).resolve().parent.parent.parent.parent.parent
    return str(base / env_dir)


class SQLiteManager:
    """SQLite 数据库文件管理器。"""

    def __init__(self, base_dir: str | None = None) -> None:
        self.base_dir = base_dir or _get_default_db_dir()

    def ensure_dir(self) -> None:
        """确保数据库目录存在。"""
        Path(self.base_dir).mkdir(parents=True, exist_ok=True)

    def _db_path(self, name: str) -> str:
        """根据数据库名称获取完整路径。"""
        # 自动补 .db 扩展名
        if not name.endswith(".db"):
            name = f"{name}.db"
        # 防止路径遍历
        safe_name = os.path.basename(name)
        return os.path.join(self.base_dir, safe_name)

    def create_database(self, name: str) -> dict:
        """创建新的 SQLite 数据库文件。

        Args:
            name: 数据库名（不含 .db 扩展名）

        Returns:
            { name, path, size, created }
        """
        self.ensure_dir()
        path = self._db_path(name)

        if os.path.exists(path):
            raise FileExistsError(f"数据库文件已存在: {path}")

        # 创建文件并初始化
        conn = sqlite3.connect(path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA encoding='UTF-8'")
            conn.commit()
        finally:
            conn.close()

        logger.info(f"SQLite 数据库已创建: {path}")
        return {
            "name": os.path.basename(path),
            "path": path,
            "size": os.path.getsize(path),
            "created": datetime.now().isoformat(),
        }

    def list_databases(self) -> list[dict]:
        """列出所有 .db 文件。

        Returns:
            [{ name, path, size, tables, modified }]
        """
        self.ensure_dir()
        result = []
        db_dir = Path(self.base_dir)

        for entry in sorted(db_dir.glob("*.db")):
            info = {
                "name": entry.name,
                "path": str(entry),
                "size": entry.stat().st_size,
                "tables": 0,
                "modified": datetime.fromtimestamp(
                    entry.stat().st_mtime
                ).isoformat(),
            }
            # 读取表数量
            try:
                conn = sqlite3.connect(str(entry))
                try:
                    cursor = conn.execute(
                        "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
                    )
                    info["tables"] = cursor.fetchone()[0]
                finally:
                    conn.close()
            except Exception as e:
                logger.warning(f"读取数据库 {entry.name} 表数量失败: {e}")

            result.append(info)

        return result

    def delete_database(self, name: str) -> dict:
        """删除 .db 文件。

        Args:
            name: 数据库名（含或不含 .db 扩展名）

        Returns:
            { success, name }
        """
        path = self._db_path(name)

        if not os.path.exists(path):
            raise FileNotFoundError(f"数据库文件不存在: {path}")

        # 删除 .db 文件及可能的 WAL/SHM 文件
        os.remove(path)
        for suffix in ("-wal", "-shm"):
            sidecar = f"{path}{suffix}"
            if os.path.exists(sidecar):
                os.remove(sidecar)

        logger.info(f"SQLite 数据库已删除: {path}")
        return {"success": True, "name": os.path.basename(path)}

    def get_database_info(self, name: str) -> dict:
        """获取单个数据库文件详情。

        Args:
            name: 数据库名（含或不含 .db 扩展名）

        Returns:
            { name, path, size, tables, modified, table_list }
        """
        path = self._db_path(name)

        if not os.path.exists(path):
            raise FileNotFoundError(f"数据库文件不存在: {path}")

        entry = Path(path)
        info = {
            "name": entry.name,
            "path": str(entry),
            "size": entry.stat().st_size,
            "tables": 0,
            "modified": datetime.fromtimestamp(
                entry.stat().st_mtime
            ).isoformat(),
            "table_list": [],
        }

        try:
            conn = sqlite3.connect(str(entry))
            try:
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                )
                info["table_list"] = [row[0] for row in cursor.fetchall()]
                info["tables"] = len(info["table_list"])
            finally:
                conn.close()
        except Exception as e:
            logger.warning(f"读取数据库 {entry.name} 详情失败: {e}")

        return info


# 模块级单例
_manager: SQLiteManager | None = None


def get_sqlite_manager() -> SQLiteManager:
    """获取 SQLiteManager 单例。"""
    global _manager
    if _manager is None:
        _manager = SQLiteManager()
    return _manager

