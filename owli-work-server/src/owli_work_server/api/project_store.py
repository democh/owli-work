"""API 项目持久化存储。

每个项目独立一个 JSON 文件，存于 workspace/api-projects/ 目录。
模式参照 database/connection_store.py：线程安全 Lock + JSON 读写。
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from threading import Lock

from .models import gen_id

logger = logging.getLogger(__name__)


def _get_store_dir() -> str:
    """获取项目存储目录路径。"""
    env_dir = os.getenv("WORKSPACE_DIR") or os.getenv("SQLITE_DB_DIR", "workspace")
    if os.path.isabs(env_dir):
        base_dir = env_dir
    else:
        base = Path(__file__).resolve().parent.parent.parent.parent.parent
        base_dir = str(base / env_dir)
    store_dir = os.path.join(base_dir, "api-projects")
    Path(store_dir).mkdir(parents=True, exist_ok=True)
    return store_dir


class ProjectStore:
    """API 项目持久化存储，每个项目一个 JSON 文件。"""

    def __init__(self, store_dir: str | None = None) -> None:
        self.store_dir = store_dir or _get_store_dir()
        Path(self.store_dir).mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

    def _project_path(self, project_id: str) -> str:
        return os.path.join(self.store_dir, f"{project_id}.json")

    def _load_project(self, project_id: str) -> dict | None:
        path = self._project_path(project_id)
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"读取项目 {project_id} 失败: {e}")
            return None

    def _save_project(self, project: dict) -> None:
        path = self._project_path(project["id"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(project, f, ensure_ascii=False, indent=2)

    def list_projects(self) -> list[dict]:
        """列出所有项目（摘要信息，不含 requests/sequences 详情）。"""
        with self._lock:
            result = []
            for fname in os.listdir(self.store_dir):
                if not fname.endswith(".json"):
                    continue
                path = os.path.join(self.store_dir, fname)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    result.append({
                        "id": data.get("id", ""),
                        "name": data.get("name", ""),
                        "description": data.get("description", ""),
                        "base_url": data.get("base_url", ""),
                        "created_at": data.get("created_at", ""),
                        "updated_at": data.get("updated_at", ""),
                        "request_count": len(data.get("requests", [])),
                        "sequence_count": len(data.get("sequences", [])),
                        "environment_count": len(data.get("environments", [])),
                    })
                except Exception:
                    continue
            result.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
            return result

    def get_project(self, project_id: str) -> dict | None:
        """获取项目完整详情。"""
        with self._lock:
            return self._load_project(project_id)

    def create_project(self, name: str, base_url: str = "", description: str = "") -> dict:
        """创建新项目。"""
        with self._lock:
            from .models import new_project
            project = new_project(name, base_url)
            project["id"] = gen_id("proj-")
            project["description"] = description
            self._save_project(project)
            logger.info(f"API 项目已创建: {project['id']} ({name})")
            return project

    def save_project(self, project: dict) -> dict:
        """保存（创建或更新）整个项目。"""
        with self._lock:
            if not project.get("id"):
                project["id"] = gen_id("proj-")
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return project

    def update_project_meta(self, project_id: str, patch: dict) -> dict | None:
        """更新项目元信息（name/description/base_url）。"""
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            for key in ("name", "description", "base_url"):
                if key in patch:
                    project[key] = patch[key]
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return project

    def delete_project(self, project_id: str) -> bool:
        """删除项目。"""
        with self._lock:
            path = self._project_path(project_id)
            if os.path.exists(path):
                os.remove(path)
                logger.info(f"API 项目已删除: {project_id}")
                return True
            return False

    # ── 请求 CRUD ──

    def add_request(self, project_id: str, request: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            request["id"] = gen_id("req-")
            project.setdefault("requests", []).append(request)
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return request

    def update_request(self, project_id: str, request_id: str, patch: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            for req in project.get("requests", []):
                if req.get("id") == request_id:
                    req.update(patch)
                    project["updated_at"] = datetime.now().isoformat()
                    self._save_project(project)
                    return req
            return None

    def delete_request(self, project_id: str, request_id: str) -> bool:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return False
            before = len(project.get("requests", []))
            project["requests"] = [r for r in project.get("requests", []) if r.get("id") != request_id]
            if len(project["requests"]) < before:
                project["updated_at"] = datetime.now().isoformat()
                self._save_project(project)
                return True
            return False

    # ── 编排 CRUD ──

    def add_sequence(self, project_id: str, sequence: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            sequence["id"] = gen_id("seq-")
            project.setdefault("sequences", []).append(sequence)
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return sequence

    def update_sequence(self, project_id: str, sequence_id: str, patch: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            for seq in project.get("sequences", []):
                if seq.get("id") == sequence_id:
                    seq.update(patch)
                    project["updated_at"] = datetime.now().isoformat()
                    self._save_project(project)
                    return seq
            return None

    def delete_sequence(self, project_id: str, sequence_id: str) -> bool:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return False
            before = len(project.get("sequences", []))
            project["sequences"] = [s for s in project.get("sequences", []) if s.get("id") != sequence_id]
            if len(project["sequences"]) < before:
                project["updated_at"] = datetime.now().isoformat()
                self._save_project(project)
                return True
            return False

    # ── 环境 CRUD ──

    def add_environment(self, project_id: str, env: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            env["id"] = gen_id("env-")
            project.setdefault("environments", []).append(env)
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return env

    def update_environment(self, project_id: str, env_id: str, patch: dict) -> dict | None:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return None
            for env in project.get("environments", []):
                if env.get("id") == env_id:
                    env.update(patch)
                    project["updated_at"] = datetime.now().isoformat()
                    self._save_project(project)
                    return env
            return None

    def delete_environment(self, project_id: str, env_id: str) -> bool:
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return False
            before = len(project.get("environments", []))
            project["environments"] = [e for e in project.get("environments", []) if e.get("id") != env_id]
            if len(project["environments"]) < before:
                project["updated_at"] = datetime.now().isoformat()
                self._save_project(project)
                return True
            return False

    def add_requests_batch(self, project_id: str, requests: list[dict]) -> list[dict]:
        """批量添加请求（OpenAPI 导入用）。"""
        with self._lock:
            project = self._load_project(project_id)
            if not project:
                return []
            added = []
            for req in requests:
                req["id"] = gen_id("req-")
                project.setdefault("requests", []).append(req)
                added.append(req)
            project["updated_at"] = datetime.now().isoformat()
            self._save_project(project)
            return added


# 模块级单例
_store: ProjectStore | None = None


def get_project_store() -> ProjectStore:
    """获取 ProjectStore 单例。"""
    global _store
    if _store is None:
        _store = ProjectStore()
    return _store

