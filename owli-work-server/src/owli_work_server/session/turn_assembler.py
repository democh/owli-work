"""TurnAssembler：事件流 → 权威 turn/blocks 组装器（后端为渲染权威）。

职责：
- 消费 Agent 的 on_event 事件流，增量构建 assistant turn 的有序 block 列表。
- 在 block 边界（非 content 事件 / stream_end / done）直接落盘（upsert_turn），
  不使用内存缓冲区、不做去重合并。
- finish() 返回本次交互产生的权威 turns，供 turn_complete 事件回传前端替换。

组装规则与前端 chatStore 的 block reducer 完全一致，保证实时/刷新/历史三态渲染统一。
"""
from __future__ import annotations

from typing import Any

from .models import Turn, new_id
from .store import SessionStore

# 简单事件 → block 的映射（无需状态跟踪）
_SIMPLE_KEYS = {
    "warning": ("content",),
    "error": ("content",),
    "usage": ("prompt_tokens", "completion_tokens", "total_tokens"),
    "context_compressed": (
        "before_messages", "after_messages", "before_tokens",
        "after_tokens", "saved_tokens", "has_summary", "kept",
    ),
}


class TurnAssembler:
    """将一次用户消息触发的事件流组装为一组 assistant turns。"""

    def __init__(self, store: SessionStore, session_id: str):
        self._store = store
        self._session_id = session_id
        self._turns: list[Turn] = []
        self._current: Turn | None = None
        # 工具匹配：name -> 未匹配 block 索引队列（FIFO，支持并行同名工具）
        self._pending_tools: dict[str, list[int]] = {}
        self._pending_search_idx: int = -1
        # 计划跟踪
        self._plan_block: dict[str, Any] | None = None
        self._plan_step: int = 0

    # ── 内部辅助 ──────────────────────────────────────

    def _reset_turn_state(self) -> None:
        self._pending_tools = {}
        self._pending_search_idx = -1
        self._plan_block = None
        self._plan_step = 0

    def _ensure_current(self) -> None:
        if self._current is None:
            self._current = Turn.new_assistant()
            self._turns.append(self._current)
            self._reset_turn_state()

    def _last_markdown(self) -> dict[str, Any] | None:
        if self._current and self._current.blocks and self._current.blocks[-1].get("type") == "markdown":
            return self._current.blocks[-1]
        return None

    def _flush(self) -> None:
        if self._current is not None:
            self._store.upsert_turn(self._session_id, self._current)

    # ── 事件入口 ──────────────────────────────────────

    def feed(self, event: dict[str, Any]) -> None:
        et = event.get("type")

        # 流式正文：仅累积，不落盘（高频），在 block 边界统一落盘
        if et == "content_delta":
            content = event.get("content") or ""
            if not content or content == "None":
                return
            self._ensure_current()
            md = self._last_markdown()
            if md is None:
                self._current.blocks.append({"type": "markdown", "text": content})
            else:
                md["text"] += content
            return

        if et in ("reasoning_delta", "reasoning"):
            content = event.get("content") or ""
            if not content or content == "None":
                return
            self._ensure_current()
            rb = next((b for b in self._current.blocks if b.get("type") == "reasoning"), None)
            if rb is None:
                self._current.blocks.insert(0, {"type": "reasoning", "text": content})
            else:
                rb["text"] += content
            return

        if et == "tool_call":
            self._ensure_current()
            name = event.get("name", "")
            args = event.get("args", {})
            block = {
                "type": "tool",
                "id": event.get("id") or new_id("tool"),
                "name": name,
                "args": args,
                "result": None,
                "status": "running",
            }
            idx = len(self._current.blocks)
            self._current.blocks.append(block)
            self._pending_tools.setdefault(name, []).append(idx)
            args_str = args.get("command", "") if isinstance(args, dict) else str(args)
            if (name == "run_shell" and "search.py" in str(args_str)) or name == "web_search":
                self._pending_search_idx = idx
            self._flush()
            return

        if et == "tool_result":
            self._ensure_current()
            name = event.get("name") or ""
            result = event.get("result", "") or ""
            queue = self._pending_tools.get(name)
            match_idx = queue.pop(0) if queue else -1
            if 0 <= match_idx < len(self._current.blocks):
                block = self._current.blocks[match_idx]
                block["result"] = result
                block["status"] = "error" if result.startswith("Error:") else "success"
                if self._pending_search_idx == match_idx and not result.startswith("Error:"):
                    self._current.blocks.append({"type": "search", "resultText": result})
                    self._pending_search_idx = -1
            self._flush()
            return

        if et == "plan_created":
            self._ensure_current()
            steps = event.get("steps", []) or []
            block = {
                "type": "plan",
                "steps": steps,
                "statuses": ["active" if i == 0 else "pending" for i in range(len(steps))],
            }
            self._current.blocks.append(block)
            self._plan_block = block
            self._plan_step = 0
            self._flush()
            return

        if et == "plan_update":
            self._ensure_current()
            updates = event.get("steps", []) or []
            if self._plan_block:
                existing_steps = self._plan_block.get("steps", [])
                existing_statuses = self._plan_block.get("statuses", [])
                _STATUS_MAP = {"completed": "done", "in_progress": "active", "pending": "pending"}

                def _normalize(s: str) -> str:
                    """归一化步骤描述：去空白、转小写，用于模糊匹配。"""
                    return "".join(s.lower().split())

                norm_existing = [_normalize(es) for es in existing_steps]
                for u in updates:
                    step_desc = u.get("step", "")
                    new_status = u.get("status", "pending")
                    mapped = _STATUS_MAP.get(new_status, new_status)
                    norm_desc = _normalize(step_desc)
                    # 1. 精确匹配 → 2. 归一化匹配 → 3. 包含匹配
                    matched = False
                    for i, es in enumerate(existing_steps):
                        if i >= len(existing_statuses):
                            break
                        if es == step_desc or norm_existing[i] == norm_desc:
                            existing_statuses[i] = mapped
                            matched = True
                            break
                    if not matched:
                        for i, nes in enumerate(norm_existing):
                            if i >= len(existing_statuses):
                                break
                            if norm_desc and (norm_desc in nes or nes in norm_desc):
                                existing_statuses[i] = mapped
                                matched = True
                                break
                    # 4. 兜底：若仍未匹配且更新数 == 步骤数，按索引顺序匹配
                    if not matched:
                        u_idx = updates.index(u)
                        if u_idx < len(existing_statuses):
                            existing_statuses[u_idx] = mapped
            self._flush()
            return

        if et == "file_ready":
            self._ensure_current()
            self._current.blocks.append({
                "type": "file",
                "filename": event.get("filename"),
                "path": event.get("path"),
                "size": event.get("size"),
                "description": event.get("description"),
            })
            self._flush()
            return

        if et == "confirmation_request":
            self._ensure_current()
            self._current.blocks.append({
                "type": "confirmation",
                "tool_name": event.get("tool_name"),
                "args": event.get("args"),
                "reason": event.get("reason"),
                "request_id": event.get("request_id"),
            })
            self._flush()
            return

        if et in _SIMPLE_KEYS:
            self._ensure_current()
            block: dict[str, Any] = {"type": et if et != "file_ready" else "file"}
            for k in _SIMPLE_KEYS[et]:
                block[k] = event.get(k)
            self._current.blocks.append(block)
            self._flush()
            return

        if et == "stream_end":
            self._flush()
            return

        # 其它事件（info/session_*/separator 等）不产生渲染块
        return

    # ── 结束 ──────────────────────────────────────────

    def finish(self, done_content: str | None = None) -> list[dict[str, Any]]:
        """收尾：done.content 作为无流式正文时的回退，落盘并返回权威 turns。"""
        if done_content:
            self._ensure_current()
            has_md = any(
                b.get("type") == "markdown" and b.get("text") for b in self._current.blocks
            )
            if not has_md:
                self._current.blocks.append({"type": "markdown", "text": done_content})
        self._flush()
        return [t.to_dict() for t in self._turns]

    def result_turns(self) -> list[dict[str, Any]]:
        return [t.to_dict() for t in self._turns]
