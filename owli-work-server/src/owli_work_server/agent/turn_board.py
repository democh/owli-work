"""TurnBoard：Turn-scoped 轻量知识板。

黑板模式的轻量实现，作为单轮对话的共享知识层：
- 工具间共享状态（打破信息孤岛）
- 抗压缩锚点（关键状态不随上下文压缩丢失）
- 降低主循环复杂度（决策信息外化到 board）

生命周期：每轮 Agent.run() 创建新实例，轮结束后可选持久化快照。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FileChange:
    """文件变更记录。"""
    action: str  # edit | create | delete
    additions: int = 0
    deletions: int = 0
    diff_snippet: str = ""  # 截断的 diff 片段（前 10 行）


@dataclass
class VerifyResult:
    """验证结果。"""
    passed: bool
    errors: list[str] = field(default_factory=list)
    tool: str = ""  # 使用的验证工具名
    retries: int = 0


@dataclass
class ToolInsight:
    """工具执行洞察。"""
    tool: str
    outcome: str  # success | error | timeout
    lesson: str = ""  # 从失败中学到的教训
    retryable: bool = True


@dataclass
class PlanStep:
    """计划步骤。"""
    desc: str
    status: str = "pending"  # pending | done | failed


class TurnBoard:
    """Turn-scoped 轻量知识板：工具间共享状态、抗压缩锚点。

    核心 Slots:
    - file_changes: 本轮文件变更追踪
    - verify_state: 验证结果状态
    - discovered: 已发现的实体与文件关联
    - tool_insights: 工具执行洞察（失败教训）
    - plan_state: 任务计划状态
    """

    def __init__(self) -> None:
        self.file_changes: dict[str, FileChange] = {}
        self.verify_state: dict[str, VerifyResult] = {}
        self.discovered: dict[str, list[str]] = {}
        self.tool_insights: list[ToolInsight] = []
        self.plan_state: list[PlanStep] = []

    # ── 写入接口 ──────────────────────────────────────────

    def record_file_change(
        self,
        path: str,
        action: str,
        additions: int = 0,
        deletions: int = 0,
        diff_snippet: str = "",
    ) -> None:
        """记录文件变更。同文件多次修改累加行数。"""
        if path in self.file_changes:
            existing = self.file_changes[path]
            existing.additions += additions
            existing.deletions += deletions
            if diff_snippet:
                existing.diff_snippet = diff_snippet  # 保留最新的 diff
        else:
            self.file_changes[path] = FileChange(
                action=action,
                additions=additions,
                deletions=deletions,
                diff_snippet=diff_snippet,
            )

    def record_verify(
        self, path: str, passed: bool, errors: list[str] | None = None, tool: str = ""
    ) -> None:
        """记录验证结果。"""
        existing = self.verify_state.get(path)
        retries = (existing.retries + 1) if existing and not passed else 0
        self.verify_state[path] = VerifyResult(
            passed=passed,
            errors=errors or [],
            tool=tool,
            retries=retries,
        )

    def record_insight(
        self, tool: str, outcome: str, lesson: str = "", retryable: bool = True
    ) -> None:
        """记录工具执行洞察。"""
        self.tool_insights.append(ToolInsight(
            tool=tool,
            outcome=outcome,
            lesson=lesson,
            retryable=retryable,
        ))

    def record_discovery(self, entity: str, file_paths: list[str]) -> None:
        """记录实体发现结果。"""
        if entity in self.discovered:
            existing = set(self.discovered[entity])
            existing.update(file_paths)
            self.discovered[entity] = list(existing)
        else:
            self.discovered[entity] = list(file_paths)

    def update_plan(self, steps: list[dict[str, str]]) -> None:
        """从 update_plan 工具同步计划状态。"""
        self.plan_state = [
            PlanStep(desc=s.get("desc", ""), status=s.get("status", "pending"))
            for s in steps
        ]

    # ── 查询接口 ──────────────────────────────────────────

    def get_failed_paths(self) -> list[str]:
        """获取验证失败的文件路径列表。"""
        return [
            path for path, result in self.verify_state.items()
            if not result.passed
        ]

    def has_unresolved_failures(self) -> bool:
        """是否有未解决的验证失败。"""
        return any(not r.passed for r in self.verify_state.values())

    def get_non_retryable_insights(self) -> list[ToolInsight]:
        """获取不建议重试的工具失败洞察。"""
        return [i for i in self.tool_insights if not i.retryable]

    def is_empty(self) -> bool:
        """黑板是否为空（无任何记录）。"""
        return (
            not self.file_changes
            and not self.verify_state
            and not self.discovered
            and not self.tool_insights
            and not self.plan_state
        )

    # ── 快照（抗压缩锚点）────────────────────────────────

    def snapshot(self, max_chars: int = 2000) -> str:
        """序列化为可注入 system prompt 的摘要文本。

        作为抗压缩锚点，即使上下文压缩也保留关键状态。
        按优先级输出：验证失败 > 文件变更 > 工具洞察 > 计划状态。
        """
        if self.is_empty():
            return ""

        parts: list[str] = []
        chars = 0

        # 1. 验证失败（最高优先级）
        failed = self.get_failed_paths()
        if failed:
            section = "## 验证失败文件\n"
            for path in failed:
                result = self.verify_state[path]
                errs = "; ".join(result.errors[:3]) if result.errors else "未知错误"
                section += f"- {path} ({result.tool}): {errs} [重试 {result.retries} 次]\n"
            parts.append(section)
            chars += len(section)

        # 2. 文件变更摘要
        if self.file_changes and chars < max_chars:
            section = "## 本轮文件变更\n"
            for path, change in list(self.file_changes.items())[:10]:
                section += f"- {path}: {change.action} (+{change.additions}/-{change.deletions})\n"
            if len(section) + chars < max_chars:
                parts.append(section)
                chars += len(section)

        # 3. 不可重试的工具洞察
        non_retryable = self.get_non_retryable_insights()
        if non_retryable and chars < max_chars:
            section = "## 不建议重试的操作\n"
            for insight in non_retryable[:5]:
                section += f"- {insight.tool}: {insight.lesson}\n"
            if len(section) + chars < max_chars:
                parts.append(section)
                chars += len(section)

        # 4. 计划状态
        if self.plan_state and chars < max_chars:
            done = sum(1 for s in self.plan_state if s.status == "done")
            total = len(self.plan_state)
            section = f"## 计划进度: {done}/{total}\n"
            for step in self.plan_state:
                mark = "✓" if step.status == "done" else ("✗" if step.status == "failed" else "○")
                section += f"- [{mark}] {step.desc}\n"
            if len(section) + chars < max_chars:
                parts.append(section)

        if not parts:
            return ""
        return "[TurnBoard 状态快照]\n\n" + "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典（用于持久化或调试）。"""
        return {
            "file_changes": {
                p: {"action": c.action, "additions": c.additions, "deletions": c.deletions}
                for p, c in self.file_changes.items()
            },
            "verify_state": {
                p: {"passed": r.passed, "errors": r.errors, "tool": r.tool, "retries": r.retries}
                for p, r in self.verify_state.items()
            },
            "tool_insights": [
                {"tool": i.tool, "outcome": i.outcome, "lesson": i.lesson, "retryable": i.retryable}
                for i in self.tool_insights
            ],
            "plan_progress": f"{sum(1 for s in self.plan_state if s.status == 'done')}/{len(self.plan_state)}",
        }
