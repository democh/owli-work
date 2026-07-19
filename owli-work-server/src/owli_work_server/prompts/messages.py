"""集中管理的运行时消息模板。

这些消息较短且高度动态（含运行时变量），不适合独立 .md 文件，
但仍从代码中抽出统一管理，便于维护和调整措辞。
"""
from __future__ import annotations


# ── 用户交互消息 ─────────────────────────────────────────────────


def user_rejected_msg(tool_name: str) -> str:
    """用户拒绝执行某工具操作时的 system 消息。"""
    return f"用户拒绝了 {tool_name} 操作。请采用替代方案。"


def user_rejected_tool_result(tool_name: str) -> str:
    """用户拒绝执行时的 tool 结果消息。"""
    return f"[用户拒绝执行: {tool_name}，请采用替代方案]"


def user_stop_tool_result(tool_name: str) -> str:
    """用户请求停止时的 tool 结果消息。"""
    return f"[用户请求停止，跳过: {tool_name}]"


def confirmation_timeout_result(tool_name: str) -> str:
    """确认超时时的 tool 结果消息。"""
    return f"[确认超时，跳过: {tool_name}]"


# ── 上下文管理消息 ────────────────────────────────────────────────


def history_summary_msg(summary: str) -> str:
    """压缩后注入历史摘要的 system 消息。"""
    return (
        f"## 历史对话摘要\n\n{summary}\n\n"
        f"（以上为早期对话的压缩摘要，后续为最近消息）"
    )


EMERGENCY_COMPRESS_MSG = "[上下文紧急压缩：仅保留最近消息]"


# ── 浏览器运行时消息 ────────────────────────────────────────────


def browser_page_status_msg(
    url: str = "", title: str = "", detail: str = "", aria: str = ""
) -> str:
    """无多模态 LLM 时注入的浏览器页面状态 system 消息。"""
    parts = ["[浏览器页面状态]"]
    if url:
        parts.append(f"URL: {url}")
    if title:
        parts.append(f"Title: {title}")
    if detail:
        parts.append(f"操作结果: {detail}")
    if aria:
        parts.append(f"页面结构: {aria[:2000]}")
    return "\n".join(parts)


def browser_vision_analysis_msg(analysis: str) -> str:
    """多模态视觉分析结果注入的 system 消息。"""
    return f"[浏览器页面视觉分析]\n{analysis}"


# ── 视觉 Agent 动态提示 ────────────────────────────────────────


NAVIGATION_HINT = (
    "\n\nℹ️ 上一步操作导致了页面跳转/变化。"
    "请先判断用户任务是否已完成（如视频已在播放、已导航到目标页面）。"
    "如果任务已完成，请返回 {\"action\": \"done\", \"summary\": \"...\"}。"
)


def repeat_warning_hint(dup_count: int) -> str:
    """检测到重复操作时的提示。"""
    return (
        f"\n\n⚠️ 警告: 上一步操作已重复 {dup_count} 次且未生效。"
        f"请尝试不同的策略：1) 点击视频播放按钮图标而不是视频封面;"
        f" 2) 检查是否有弹窗覆盖层需要先关闭;"
        f" 3) 尝试滚动页面或等待;"
        f" 4) 使用 press Enter/Space 键盘快捷键。"
    )


# ── 循环检测工具结果 ─────────────────────────────────────────────


LOOP_SKIP_RESULT = "操作已在循环检测中跳过，请获取最新页面状态后尝试不同方案"
