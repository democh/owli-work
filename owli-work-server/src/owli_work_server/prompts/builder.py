"""提示词构建器：从 md/ 子目录加载模板，组装 system prompt / tools overview / guardrails。

每次调用都从文件重新读取，修改 md 文件后无需重启即可生效。

P1 优化：_load_md 按 (path, mtime_ns) 缓存文件内容，避免高频磁盘 IO；
           mtime 变化时自动失效，保留热更新语义。
P2 优化：build_system_prompt 支持可选 token 预算，在头部超预算时
           优先裁剪易变部分（evolution_adaptations → tools_overview），
           保护低位的核心系统提示不被陆遗。
"""
from __future__ import annotations

import os
import platform
from datetime import date
from pathlib import Path

_MD_DIR = Path(__file__).parent / "md"

# (abs_path_str, mtime_ns) -> text
_MD_CACHE: dict[tuple[str, int], str] = {}
_MD_CACHE_MAX = 128  # 文件总数有限，宽松上限即可；超限则清空重建


def _load_md(filename: str) -> str:
    """读取 prompts/md/ 目录下的 Markdown 文件（带 mtime 版本键缓存）。

    P1: 高频重复调用（每 turn 很可能碰 3~5 个 md）下避免磁盘 IO；
    读到后以 (path, mtime_ns) 作为键写入缓存，文件内容修改后 mtime 变
    化会自然失效，保持“修改 md 无需重启即生效”的特性。
    若 stat 失败则退化到直读（不影响主流程）。
    """
    p = _MD_DIR / filename
    try:
        st = os.stat(p)
        key = (str(p), st.st_mtime_ns)
    except OSError:
        # 文件不存在时直接抛（保持原行为：调用方负责 FileNotFoundError）
        return p.read_text(encoding="utf-8").strip()
    cached = _MD_CACHE.get(key)
    if cached is not None:
        return cached
    text = p.read_text(encoding="utf-8").strip()
    # 简单容量保护：超限时整体清空（内容体量可控，不需要 LRU）
    if len(_MD_CACHE) >= _MD_CACHE_MAX:
        _MD_CACHE.clear()
    _MD_CACHE[key] = text
    return text


def _estimate_prompt_tokens(text: str) -> int:
    """与 ContextManager 统一口径：2 字符/token。"""
    return max(1, len(text) // 2)


def build_system_prompt(
    workspace: str,
    tools_overview: str = "",
    evolution_adaptations: str = "",
    token_budget: int | None = None,
) -> str:
    """根据当前 workspace 与工具概览构建最终 system prompt。

    Args:
        workspace: 工作目录路径
        tools_overview: 工具使用指南
        evolution_adaptations: 自进化 prompt 补丁（动态追加）
        token_budget: 可选 token 预算。不为 None 时，超预算会分层裁剪（P2）：
            先砍 evolution_adaptations → 再砍 tools_overview，避免核心系统提示陆遗。
    """
    parts = [
        _load_md("system/system.md"),
        _load_md("system/skills.md"),
    ]
    if tools_overview:
        parts.append(f"\n# 可用工具\n{tools_overview}\n")
    # 运行环境：OS + shell + 工作目录 + 当前日期 + 编码
    # Prefix Cache 优化：使用 date.today() 代替 datetime.now()，同一天内 system prompt
    # 保持不变，避免跨 turn 时前缀变化导致缓存失效。
    system = platform.system()
    release = platform.release()
    machine = platform.machine()
    python_version = platform.python_version()
    today = date.today().isoformat()
    parts.append(
        f"# 运行环境\n"
        f"- 操作系统: {system} {release} ({machine})\n"
        f"- Python: {python_version}\n"
        f"- 默认编码: UTF-8\n"
        f"- 工作目录: {workspace}\n"
        f"- 当前日期: {today}\n"
        f"- 文件读写统一使用 UTF-8 编码\n"
    )
    # 自进化补丁（基于历史表现动态生成）
    if evolution_adaptations:
        parts.append(evolution_adaptations)
    result = "".join(parts)

    # P2: 分层 token 预算——超预算时按优先级裁剪易变部分
    if token_budget is not None and token_budget > 0:
        est = _estimate_prompt_tokens(result)
        if est > token_budget:
            import logging as _lg
            _lg.getLogger(__name__).info(
                f"build_system_prompt: {est} tokens > 预算 {token_budget}，开启分层裁剪"
            )
            # 策略 1：先丢 evolution_adaptations
            if evolution_adaptations and est > token_budget:
                parts = parts[:-1]
                result = "".join(parts)
                est = _estimate_prompt_tokens(result)
            # 策略 2：再砍 tools_overview 到 60%
            if tools_overview and est > token_budget:
                keep_chars = int(len(tools_overview) * 0.6)
                trimmed_tools = tools_overview[:keep_chars] + "\n\n[为适应 token 预算，工具概览已被截断]"
                # 定位到工具概览部分（包含 `# 可用工具` 标题的那一块）
                for i, p in enumerate(parts):
                    if p.startswith("\n# 可用工具\n"):
                        parts[i] = f"\n# 可用工具\n{trimmed_tools}\n"
                        break
                result = "".join(parts)
    return result


def build_tools_overview() -> str:
    """读取 tools.md 作为工具使用指南，每次调用重新加载。"""
    return _load_md("system/tools.md")


def build_group_guides(groups: set[str]) -> str:
    """加载已激活领域工具组的使用指南（按需加载）。

    Args:
        groups: 已激活的领域组名集合（如 {"browser", "db"}）

    Returns:
        拼接后的指南文本；空集返回空字符串
    """
    if not groups:
        return ""
    from ..tool.intent_router import TOOL_GROUPS
    parts = []
    for grp in sorted(groups):
        info = TOOL_GROUPS.get(grp)
        if not info:
            continue
        try:
            content = _load_md(info["guide"])
            if content:
                parts.append(content)
        except FileNotFoundError:
            pass
    return "\n\n".join(parts) if parts else ""


def build_multi_turn_guardrails() -> str:
    """读取 guardrails.md 作为多轮约束，每次调用重新加载。"""
    return _load_md("system/guardrails.md")


def build_intent_prompt(text: str) -> str:
    """构建 LLM 意图多标签分类提示词。

    从 TOOL_GROUPS 动态渲染领域组目录（组名 + 描述），与用户输入
    一同填入 intent.md 模板。

    Args:
        text: 用户输入文本

    Returns:
        渲染后的分类提示词
    """
    from ..tool.intent_router import TOOL_GROUPS
    catalog_lines = [
        f"- {name}：{info.get('desc', '')}"
        for name, info in TOOL_GROUPS.items()
    ]
    template = _load_md("system/intent.md")
    return template.format(
        group_catalog="\n".join(catalog_lines),
        user_input=text.strip()[:1000],
    )


# ── 上下文管理 prompt ────────────────────────────────────────


def build_summarize_prompt(conversation: str) -> str:
    """读取 context/summarize.md，构建对话历史摘要提示词。"""
    template = _load_md("context/summarize.md")
    return template.format(conversation=conversation[:4000])


# ── Vision Agent prompt ──────────────────────────────────────


def build_vision_system_prompt() -> str:
    """读取 vision/agent.md，返回浏览器视觉 Agent 系统提示词。"""
    return _load_md("vision/agent.md")


def build_vision_user_first(
    instruction: str, url: str, title: str,
    viewport_w: int, viewport_h: int, page_text: str,
) -> str:
    """读取 vision/user_first.md，构建首步用户消息。"""
    template = _load_md("vision/user_first.md")
    return template.format(
        instruction=instruction,
        url=url,
        title=title,
        viewport=f"{viewport_w}x{viewport_h}",
        viewport_w=viewport_w,
        viewport_h=viewport_h,
        page_text=page_text,
    )


def build_vision_user_next(
    last_action: str, last_result: str, url: str, title: str,
    viewport_w: int, viewport_h: int, page_text: str,
    navigation_hint: str = "", repeat_hint: str = "",
) -> str:
    """读取 vision/user_next.md，构建后续步骤用户消息。"""
    template = _load_md("vision/user_next.md")
    return template.format(
        last_action=last_action,
        last_result=last_result,
        url=url,
        title=title,
        viewport=f"{viewport_w}x{viewport_h}",
        viewport_w=viewport_w,
        viewport_h=viewport_h,
        page_text=page_text,
        navigation_hint=navigation_hint,
        repeat_hint=repeat_hint,
    )


# ── 运行时消息模板（短消息，无需 .md 文件）────────────────────────


def build_loop_warning_msg() -> str:
    """循环检测警告消息（注入为 system 消息）。"""
    return _load_md("messages/loop_warning.md")


def build_page_navigate_msg(url: str, detail: str) -> str:
    """页面跳转提示消息。"""
    template = _load_md("messages/page_navigate.md")
    return template.format(url=url, detail=detail)
