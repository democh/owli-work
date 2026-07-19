"""操作录制器：记录每步浏览器操作为结构化数据，支持持久化。"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class RecordedAction:
    """单次录制的操作记录。"""
    timestamp: float
    action: str  # navigate/click/fill/press_key/scroll/screenshot
    params: dict[str, Any] = field(default_factory=dict)
    screenshot_before: str | None = None  # base64 JPEG
    screenshot_after: str | None = None   # base64 JPEG
    aria_snapshot: str | None = None

    def to_dict(self, include_screenshots: bool = True) -> dict[str, Any]:
        """转为可序列化字典。"""
        d = {
            "timestamp": self.timestamp,
            "action": self.action,
            "params": self.params,
            "aria_snapshot": self.aria_snapshot,
        }
        if include_screenshots:
            d["screenshot_before"] = self.screenshot_before
            d["screenshot_after"] = self.screenshot_after
        return d

    def to_summary(self) -> dict[str, Any]:
        """不含截图的摘要（用于列表展示）。"""
        return {
            "timestamp": self.timestamp,
            "action": self.action,
            "params": self.params,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RecordedAction":
        return cls(
            timestamp=d.get("timestamp", 0),
            action=d.get("action", ""),
            params=d.get("params", {}),
            screenshot_before=d.get("screenshot_before"),
            screenshot_after=d.get("screenshot_after"),
            aria_snapshot=d.get("aria_snapshot"),
        )


@dataclass
class Recording:
    """一次完整录制。"""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""
    start_time: float = 0
    end_time: float = 0
    actions: list[RecordedAction] = field(default_factory=list)
    file_path: Path | None = None  # 关联的磁盘文件路径（懒加载模式使用）

    @property
    def duration(self) -> float:
        return self.end_time - self.start_time if self.end_time else 0

    @property
    def action_count(self) -> int:
        # 支持懒加载模式：actions 为空时使用 hint
        if not self.actions and hasattr(self, '_action_count_hint'):
            return self._action_count_hint  # type: ignore[attr-defined]
        return len(self.actions)

    def load_actions(self) -> None:
        """从磁盘加载完整 actions 数据（懒加载模式）。"""
        if self.actions or not self.file_path:
            return
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            self.actions = [RecordedAction.from_dict(a) for a in data.get("actions", [])]
        except Exception as e:
            logger.warning(f"加载录制 actions 失败: {e}")

    def to_summary(self) -> dict[str, Any]:
        """录制摘要（不含详细操作数据）。"""
        return {
            "id": self.id,
            "name": self.name,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration": self.duration,
            "action_count": self.action_count,
        }


class OperationRecorder:
    """操作录制器：管理录制生命周期与持久化。

    优化：启动时只加载录制元数据（id/name/time/action_count），
    完整 actions 数据在 get_recording() 时按需加载，避免大量截图驻留内存。
    """

    def __init__(self, storage_dir: str | None = None) -> None:
        self._storage_dir = Path(storage_dir) if storage_dir else None
        self._current: Recording | None = None
        self._recordings: list[Recording] = []
        # 记录哪些录制是懒加载的（只有元数据，actions 为空占位）
        self._lazy_ids: set[str] = set()
        # Bug-33: 元数据索引文件路径
        self._index_file = self._storage_dir / "_metadata_index.json" if self._storage_dir else None

        # 从磁盘加载已有录制（仅元数据）
        if self._storage_dir:
            self._storage_dir.mkdir(parents=True, exist_ok=True)
            self._load_recordings_metadata()

    @property
    def is_recording(self) -> bool:
        return self._current is not None

    @property
    def current_recording(self) -> Recording | None:
        return self._current

    def start(self, name: str = "") -> str:
        """开始新录制，返回录制 ID。"""
        self._current = Recording(
            name=name or f"recording-{time.strftime('%H%M%S')}",
            start_time=time.time(),
        )
        logger.info(f"开始录制: {self._current.id} ({self._current.name})")
        return self._current.id

    def record(self, action: RecordedAction) -> None:
        """记录一次操作。"""
        if self._current is None:
            return
        self._current.actions.append(action)

    def stop(self) -> Recording | None:
        """停止录制，返回录制结果。"""
        if self._current is None:
            return None
        self._current.end_time = time.time()
        recording = self._current
        self._current = None
        self._recordings.append(recording)
        logger.info(
            f"录制完成: {recording.id}, "
            f"操作数: {recording.action_count}, "
            f"时长: {recording.duration:.1f}s"
        )
        # 自动保存
        if self._storage_dir:
            self._save_recording(recording)
        return recording

    def list_recordings(self) -> list[dict[str, Any]]:
        """列出所有录制摘要。"""
        return [r.to_summary() for r in self._recordings]

    def get_recording(self, recording_id: str) -> Recording | None:
        """获取指定录制（按需加载完整 actions 数据）。"""
        for r in self._recordings:
            if r.id == recording_id:
                # 懒加载：首次访问时加载完整数据
                if recording_id in self._lazy_ids:
                    full = self._load_file_full(recording_id)
                    if full:
                        r.actions = full.actions
                        self._lazy_ids.discard(recording_id)
                return r
        # 尝试从磁盘加载
        if self._storage_dir:
            path = self._storage_dir / f"{recording_id}.json"
            if path.exists():
                return self._load_file(path)
        return None

    def delete_recording(self, recording_id: str) -> bool:
        """删除指定录制。"""
        found = any(r.id == recording_id for r in self._recordings)
        self._recordings = [r for r in self._recordings if r.id != recording_id]
        if self._storage_dir:
            path = self._storage_dir / f"{recording_id}.json"
            if path.exists():
                path.unlink()
                # Bug-33: 更新元数据索引
                self._rebuild_metadata_index()
                return True
        return found

    # Bug-33: 元数据索引管理

    def _update_metadata_index(self, recording: Recording) -> None:
        """更新元数据索引文件（增量更新单条记录）。"""
        if not self._index_file:
            return
        try:
            index_data = {"recordings": []}
            if self._index_file.exists():
                index_data = json.loads(self._index_file.read_text(encoding="utf-8"))
            # 移除旧条目（如果有）
            entries = [e for e in index_data.get("recordings", []) if e.get("id") != recording.id]
            # 添加新条目
            entries.append({
                "id": recording.id,
                "name": recording.name,
                "start_time": recording.start_time,
                "end_time": recording.end_time,
                "action_count": len(recording.actions),
            })
            self._index_file.write_text(
                json.dumps({"recordings": entries}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"更新元数据索引失败: {e}")

    def _rebuild_metadata_index(self) -> None:
        """从 _recordings 列表重建完整的元数据索引文件。"""
        if not self._index_file:
            return
        try:
            entries = [{
                "id": r.id,
                "name": r.name,
                "start_time": r.start_time,
                "end_time": r.end_time,
                "action_count": r.action_count,
            } for r in self._recordings]
            self._index_file.write_text(
                json.dumps({"recordings": entries}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"重建元数据索引失败: {e}")

    # ── 持久化 ──

    def _save_recording(self, recording: Recording) -> None:
        """保存录制到磁盘。"""
        if not self._storage_dir:
            return
        path = self._storage_dir / f"{recording.id}.json"
        data = {
            "id": recording.id,
            "name": recording.name,
            "start_time": recording.start_time,
            "end_time": recording.end_time,
            "actions": [a.to_dict(include_screenshots=True) for a in recording.actions],
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        # Bug-33: 更新元数据索引文件
        self._update_metadata_index(recording)

    def _load_file(self, path: Path) -> Recording | None:
        """从文件加载单个录制（含完整 actions）。"""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            recording = Recording(
                id=data["id"],
                name=data.get("name", ""),
                start_time=data.get("start_time", 0),
                end_time=data.get("end_time", 0),
                actions=[RecordedAction.from_dict(a) for a in data.get("actions", [])],
            )
            return recording
        except Exception as e:
            logger.warning(f"加载录制文件失败 {path}: {e}")
            return None

    def _load_file_full(self, recording_id: str) -> Recording | None:
        """按 ID 从磁盘加载完整录制数据。"""
        if not self._storage_dir:
            return None
        path = self._storage_dir / f"{recording_id}.json"
        if path.exists():
            return self._load_file(path)
        return None

    def _load_recordings_metadata(self) -> None:
        """从存储目录加载所有录制元数据（不含 actions/截图，节省内存）。

        Bug-33: 优先从元数据索引文件加载，避免读取完整 JSON 文件。
        """
        if not self._storage_dir:
            return

        # Bug-33: 尝试从索引文件加载
        if self._index_file and self._index_file.exists():
            try:
                index_data = json.loads(self._index_file.read_text(encoding="utf-8"))
                for entry in index_data.get("recordings", []):
                    path = self._storage_dir / f"{entry['id']}.json"
                    if not path.exists():
                        continue  # 索引中有但文件不存在，跳过
                    recording = Recording(
                        id=entry["id"],
                        name=entry.get("name", ""),
                        start_time=entry.get("start_time", 0),
                        end_time=entry.get("end_time", 0),
                        actions=[],
                        file_path=path,
                    )
                    recording._action_count_hint = entry.get("action_count", 0)  # type: ignore[attr-defined]
                    self._recordings.append(recording)
                    self._lazy_ids.add(entry["id"])
                if self._recordings:
                    return  # 索引加载成功
            except Exception:
                pass  # 索引文件损坏，回退到逐文件加载

        # 回退：逐文件加载（读取完整 JSON 仅获取 action_count）
        for path in sorted(self._storage_dir.glob("*.json")):
            if path.name.startswith("_"):
                continue  # 跳过索引文件
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                action_count = len(data.get("actions", []))
                recording = Recording(
                    id=data["id"],
                    name=data.get("name", ""),
                    start_time=data.get("start_time", 0),
                    end_time=data.get("end_time", 0),
                    actions=[],
                    file_path=path,
                )
                recording._action_count_hint = action_count  # type: ignore[attr-defined]
                self._recordings.append(recording)
                self._lazy_ids.add(data["id"])
            except Exception:
                pass
        # 从逐文件加载结果重建索引
        if self._recordings:
            self._rebuild_metadata_index()
