"""连接配置持久化存储：将数据库连接元信息保存到 JSON 文件。

密码策略：
- 密码以 base64 编码存储，重连时自动解码，实现一键快速连接
- SQLite 连接的 database 字段（文件路径）保存，可直接重连
- 连接名默认 {db_type}@{host}/{database}，用户可自定义
"""
from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock

logger = logging.getLogger(__name__)


def _encode_pwd(pwd: str) -> str:
    """将密码 base64 编码存储。"""
    if not pwd:
        return ""
    return base64.b64encode(pwd.encode("utf-8")).decode("ascii")


def _decode_pwd(enc: str) -> str:
    """将 base64 编码的密码解码。"""
    if not enc:
        return ""
    try:
        return base64.b64decode(enc.encode("ascii")).decode("utf-8")
    except Exception:
        return ""


def _get_store_path() -> str:
    """获取连接配置存储文件路径。"""
    env_dir = os.getenv("SQLITE_DB_DIR", "workspace/databases")
    if os.path.isabs(env_dir):
        base_dir = env_dir
    else:
        base = Path(__file__).resolve().parent.parent.parent.parent.parent
        base_dir = str(base / env_dir)
    return os.path.join(base_dir, ".connections.json")


class ConnectionStore:
    """连接配置持久化存储。"""

    def __init__(self, store_path: str | None = None) -> None:
        self.store_path = store_path or _get_store_path()
        self._lock = Lock()

    def _load(self) -> list[dict]:
        """读取存储文件。"""
        if not os.path.exists(self.store_path):
            return []
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            logger.warning(f"读取连接配置文件失败: {e}")
            return []

    def _save(self, connections: list[dict]) -> None:
        """写入存储文件。"""
        Path(self.store_path).parent.mkdir(parents=True, exist_ok=True)
        with open(self.store_path, "w", encoding="utf-8") as f:
            json.dump(connections, f, ensure_ascii=False, indent=2)

    def save(self, config: dict) -> dict:
        """保存连接配置（含 base64 编码密码）。

        Args:
            config: { db_type, host, port, username, database, password?, name? }

        Returns:
            完整的连接配置（含 id, saved_at, enc_password）
        """
        with self._lock:
            connections = self._load()

            # 检查是否已有相同目标的连接（db_type + host + port + database）
            existing = None
            for c in connections:
                if (
                    c.get("db_type") == config.get("db_type")
                    and c.get("host") == config.get("host")
                    and c.get("port") == config.get("port")
                    and c.get("database") == config.get("database")
                ):
                    existing = c
                    break

            enc_pwd = _encode_pwd(config.get("password", ""))

            if existing:
                # 更新已有配置
                existing["username"] = config.get("username", "")
                existing["enc_password"] = enc_pwd
                if config.get("name"):
                    existing["name"] = config["name"]
                existing["saved_at"] = datetime.now().isoformat()
                result = existing
            else:
                # 创建新配置
                result = {
                    "id": f"conn-{uuid.uuid4().hex[:8]}",
                    "name": config.get("name") or self._default_name(config),
                    "db_type": config.get("db_type", ""),
                    "host": config.get("host", ""),
                    "port": config.get("port", 0),
                    "username": config.get("username", ""),
                    "database": config.get("database", ""),
                    "enc_password": enc_pwd,
                    "saved_at": datetime.now().isoformat(),
                }
                connections.append(result)

            self._save(connections)
            logger.info(f"连接配置已保存: {result['name']}")
            return result

    def list(self) -> list[dict]:
        """列出所有保存的连接配置（含解码后的密码）。"""
        with self._lock:
            connections = self._load()
            # 按保存时间倒序
            result = sorted(
                connections,
                key=lambda c: c.get("saved_at", ""),
                reverse=True,
            )
            # 解码密码供前端使用
            for c in result:
                c["password"] = _decode_pwd(c.get("enc_password", ""))
            return result

    def delete(self, conn_id: str) -> dict:
        """删除指定连接配置。"""
        with self._lock:
            connections = self._load()
            filtered = [c for c in connections if c.get("id") != conn_id]
            if len(filtered) == len(connections):
                raise FileNotFoundError(f"连接配置不存在: {conn_id}")
            self._save(filtered)
            logger.info(f"连接配置已删除: {conn_id}")
            return {"success": True, "id": conn_id}

    def get(self, conn_id: str) -> dict | None:
        """获取单个连接配置。"""
        with self._lock:
            connections = self._load()
            for c in connections:
                if c.get("id") == conn_id:
                    return c
            return None

    @staticmethod
    def _default_name(config: dict) -> str:
        """生成默认连接名。"""
        db_type = config.get("db_type", "")
        host = config.get("host", "")
        database = config.get("database", "")
        if db_type == "sqlite":
            # SQLite 用文件名作为显示
            db_display = os.path.basename(database) if database else "unknown"
            return f"SQLite@{db_display}"
        return f"{db_type}@{host}/{database}"


# 模块级单例
_store: ConnectionStore | None = None


def get_connection_store() -> ConnectionStore:
    """获取 ConnectionStore 单例。"""
    global _store
    if _store is None:
        _store = ConnectionStore()
    return _store

