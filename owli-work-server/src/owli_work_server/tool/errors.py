"""结构化工具错误：统一的错误传播格式。

取代简单的 "Error: ..." 字符串，提供：
- 可枚举的错误类型（便于 Agent 理解和决策）
- 建议操作（引导 LLM 正确处理）
- 重试建议（避免无效重试浪费迭代）
- 上下文信息（辅助纠正，如相似路径）

向后兼容：to_result_str() 保持字符串返回格式，不破坏 LLM 消费协议。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# 标准错误类型枚举
ERROR_TYPES = {
    "file_not_found",       # 文件/路径不存在
    "permission_denied",    # 权限不足
    "syntax_error",         # 语法/解析错误
    "timeout",              # 操作超时
    "validation_failed",    # 验证失败（lint/type check）
    "command_failed",       # Shell 命令非零退出
    "connection_failed",    # 连接失败（DB/SSH/API）
    "argument_error",       # 参数错误
    "resource_busy",        # 资源占用
    "not_supported",        # 不支持的操作
}


@dataclass
class ToolError:
    """结构化工具错误。

    Attributes:
        error_type: 错误类型（见 ERROR_TYPES）
        message: 人类可读描述
        suggestion: 建议操作（注入给 LLM 参考）
        retryable: 是否建议重试
        context: 辅助信息（similar_paths, exit_code 等）
    """
    error_type: str
    message: str
    suggestion: str = ""
    retryable: bool = True
    context: dict[str, Any] = field(default_factory=dict)

    def to_result_str(self) -> str:
        """序列化为工具结果字符串（兼容现有 LLM 消费格式）。

        格式：
        Error [error_type]: message
        Suggestion: ...
        (此错误不建议重试，请换一种方案)
          key: value
        """
        parts = [f"Error [{self.error_type}]: {self.message}"]
        if self.suggestion:
            parts.append(f"Suggestion: {self.suggestion}")
        if not self.retryable:
            parts.append("(此错误不建议重试，请换一种方案)")
        if self.context:
            for k, v in self.context.items():
                parts.append(f"  {k}: {v}")
        return "\n".join(parts)

    @property
    def is_retryable(self) -> bool:
        return self.retryable


# ── 常用错误工厂函数 ──────────────────────────────────────

def file_not_found_error(
    path: str,
    suggestion: str = "use list_dir or glob to find the correct path",
    similar_paths: list[str] | None = None,
) -> ToolError:
    """文件未找到错误。"""
    ctx: dict[str, Any] = {}
    if similar_paths:
        ctx["similar_paths"] = ", ".join(similar_paths[:5])
    return ToolError(
        error_type="file_not_found",
        message=f"文件不存在: {path}",
        suggestion=suggestion,
        retryable=True,
        context=ctx,
    )


def permission_denied_error(path: str) -> ToolError:
    """权限不足错误。"""
    return ToolError(
        error_type="permission_denied",
        message=f"权限不足，无法访问: {path}",
        suggestion="check file permissions or try a different path",
        retryable=False,
    )


def command_failed_error(
    command: str,
    exit_code: int,
    stderr: str = "",
    suggestion: str = "",
) -> ToolError:
    """Shell 命令执行失败。"""
    msg = f"命令执行失败 (exit code {exit_code}): {command[:100]}"
    if stderr:
        msg += f"\nstderr: {stderr[:300]}"
    return ToolError(
        error_type="command_failed",
        message=msg,
        suggestion=suggestion or "check the command syntax and arguments",
        retryable=exit_code not in (126, 127),  # 126=permission denied, 127=not found
        context={"exit_code": exit_code},
    )


def timeout_error(operation: str, timeout_seconds: float) -> ToolError:
    """操作超时错误。"""
    return ToolError(
        error_type="timeout",
        message=f"操作超时 ({timeout_seconds}s): {operation}",
        suggestion="try a simpler operation or increase timeout",
        retryable=True,
        context={"timeout_seconds": timeout_seconds},
    )


def argument_error(tool_name: str, message: str) -> ToolError:
    """参数错误。"""
    return ToolError(
        error_type="argument_error",
        message=f"工具 '{tool_name}' 参数错误: {message}",
        suggestion="check the tool's parameter schema and provide valid arguments",
        retryable=True,
    )


def validation_failed_error(
    path: str, tool: str, errors: list[str]
) -> ToolError:
    """验证失败错误。"""
    error_text = "\n".join(f"  - {e}" for e in errors[:5])
    return ToolError(
        error_type="validation_failed",
        message=f"验证失败 ({tool}): {path}\n{error_text}",
        suggestion="fix the reported errors and try again",
        retryable=True,
        context={"tool": tool, "error_count": len(errors)},
    )
