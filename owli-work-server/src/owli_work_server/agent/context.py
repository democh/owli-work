"""智能上下文构建器。

在 Agent 处理消息前，自动收集相关上下文：
- @file 引用文件内容
- 语义搜索相关代码片段
- Git diff（讨论变更时）
- 项目规则
- Token 预算控制
- 自动文件发现（Auto-Context）
- 项目框架/语言检测
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)


def _args_similarity(a: str, b: str) -> float:
    """计算两个工具参数字符串的相似度（0-1）。

    使用 token 集合的 Jaccard 相似度，相比字符级 SequenceMatcher
    能更好地区分结构相似但语义不同的参数（如不同 shell 命令共用 JSON 键名）。
    例：{"command": "ls -la"} vs {"command": "pwd"}
    字符级相似度 ~0.77（被 JSON 键名抬高），Jaccard 仅 0.25（正确区分）。
    """
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # 提取有意义的 token（字母数字序列）
    a_tokens = set(re.findall(r'\w+', a.lower()))
    b_tokens = set(re.findall(r'\w+', b.lower()))
    if not a_tokens and not b_tokens:
        return 1.0
    if not a_tokens or not b_tokens:
        return 0.0
    intersection = a_tokens & b_tokens
    union = a_tokens | b_tokens
    return len(intersection) / len(union)

# Token 估算统一口径：中文/JSON 混合内容约 2 字符 = 1 token（比纯英文更保守）。
# 与文件底部 _estimate_tokens 保持一致，避免同一文本被算出两个不同的 token 数。
_CHARS_PER_TOKEN = 2


class ContextBuilder:
    """智能上下文构建器。

    在 Agent 消息处理前，自动组装上下文信息，
    确保 Agent 能获得足够的代码环境信息。
    """

    def __init__(self, workspace: str, max_context_tokens: int = 8000) -> None:
        self._workspace = workspace
        self._max_tokens = max_context_tokens

    def set_workspace(self, workspace: str) -> None:
        self._workspace = workspace

    def build_context(
        self,
        user_message: str,
        mentioned_files: list[str] | None = None,
        include_git_diff: bool = False,
        include_project_structure: bool = False,
        auto_discover: bool = False,
    ) -> str:
        """构建增强上下文。

        Args:
            user_message: 用户消息文本
            mentioned_files: @file 引用的文件路径列表

        Returns:
            组装好的上下文文本（可能为空）
        """
        parts: list[str] = []
        token_budget = self._max_tokens

        # @file 引用文件内容
        if mentioned_files:
            for file_path in mentioned_files:
                if token_budget < 200:
                    break
                content = self._read_file_context(file_path, token_budget)
                if content:
                    parts.append(content)
                    token_budget -= self._estimate_tokens(content)

        if not parts:
            return ""

        return "\n\n".join(parts)

    def _estimate_tokens(self, text: str) -> int:
        """粗略估算 token 数（与全局 _estimate_tokens 统一口径：2 字符/token）。"""
        return max(1, len(text) // _CHARS_PER_TOKEN)

    def _read_file_context(self, file_path: str, token_budget: int) -> str:
        """读取文件内容作为上下文（P6：超长时按头 70% / 尾 30% 保留）。"""
        full_path = file_path
        if not os.path.isabs(full_path):
            full_path = os.path.join(self._workspace, file_path)

        if not os.path.exists(full_path):
            return f"--- 引用文件: {file_path} (不存在) ---"

        try:
            with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

            max_chars = token_budget * _CHARS_PER_TOKEN
            if len(content) > max_chars:
                head = int(max_chars * 0.7)
                tail = max_chars - head
                omitted = len(content) - max_chars
                content = (
                    content[:head]
                    + f"\n... (中间省略 {omitted} 字符) ...\n"
                    + content[-tail:]
                )

            return f"--- 引用文件: {file_path} ---\n```\n{content}\n```"
        except Exception as e:
            return f"--- 引用文件: {file_path} (读取失败: {e}) ---"

    # ── 项目框架/语言自动检测 ──

    def detect_project_tech(self) -> str:
        """检测项目使用的框架和语言，生成摘要注入 prompt。

        检测源：package.json / pyproject.toml / go.mod / Cargo.toml / pom.xml
        """
        detections: list[str] = []

        # Python
        pyproject = os.path.join(self._workspace, "pyproject.toml")
        if os.path.exists(pyproject):
            try:
                with open(pyproject, "r", encoding="utf-8") as f:
                    content = f.read()
                detections.append("项目类型: Python (pyproject.toml)")
                if "fastapi" in content.lower():
                    detections.append("框架: FastAPI")
                elif "django" in content.lower():
                    detections.append("框架: Django")
                elif "flask" in content.lower():
                    detections.append("框架: Flask")
                if "pytest" in content.lower():
                    detections.append("测试: pytest")
            except Exception:
                pass

        # requirements.txt fallback
        elif os.path.exists(os.path.join(self._workspace, "requirements.txt")):
            detections.append("项目类型: Python (requirements.txt)")

        # Node.js / JS / TS
        pkg_json = os.path.join(self._workspace, "package.json")
        if os.path.exists(pkg_json):
            try:
                import json
                with open(pkg_json, "r", encoding="utf-8") as f:
                    pkg = json.load(f)
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                if "next" in deps:
                    detections.append("框架: Next.js")
                elif "react" in deps:
                    detections.append("框架: React")
                elif "vue" in deps:
                    detections.append("框架: Vue.js")
                elif "angular" in deps or "@angular/core" in deps:
                    detections.append("框架: Angular")
                if "typescript" in deps:
                    detections.append("语言: TypeScript")
                else:
                    detections.append("语言: JavaScript")
                if "vitest" in deps:
                    detections.append("测试: Vitest")
                elif "jest" in deps:
                    detections.append("测试: Jest")
                if "tailwindcss" in deps:
                    detections.append("样式: Tailwind CSS")
            except Exception:
                detections.append("项目类型: Node.js (package.json)")

        # Go
        if os.path.exists(os.path.join(self._workspace, "go.mod")):
            detections.append("项目类型: Go (go.mod)")

        # Rust
        if os.path.exists(os.path.join(self._workspace, "Cargo.toml")):
            detections.append("项目类型: Rust (Cargo.toml)")

        # Java
        if os.path.exists(os.path.join(self._workspace, "pom.xml")):
            detections.append("项目类型: Java (Maven)")
        elif os.path.exists(os.path.join(self._workspace, "build.gradle")):
            detections.append("项目类型: Java/Kotlin (Gradle)")

        if not detections:
            return ""

        return "--- 项目技术栈检测 ---\n" + "\n".join(detections)


# ── 全局单例 ──

_builder: ContextBuilder | None = None


def get_context_builder() -> ContextBuilder:
    global _builder
    if _builder is None:
        workspace = os.getcwd()
        _builder = ContextBuilder(workspace)
    return _builder


def init_context_builder(workspace: str) -> ContextBuilder:
    global _builder
    _builder = ContextBuilder(workspace)
    return _builder


# ── 原有上下文管理：token 追踪、压缩、循环检测、guardrails/skills 注入 ──
# 从原 lats.py 拆分而来（Codex 式极简循环重构）。
# 职责：
# - token 累计与压缩：超阈值时裁剪历史，可选 LLM 摘要保留关键上下文
# - Token 预警：达到阈值比例时发射警告事件
# - 手动/紧急压缩：支持前端主动触发与 400 超长错误恢复
# - 循环检测：滑动窗口检测重复工具调用模式
# - guardrails 定期注入、skills 注入

from typing import Any

from ..prompts import (
    build_multi_turn_guardrails,
    build_summarize_prompt,
)
from ..prompts.messages import (
    history_summary_msg,
    EMERGENCY_COMPRESS_MSG,
)


def _estimate_tokens(text: str | list) -> int:
    """基于字符数的粗略 token 估算。

    支持 str 和 list[dict] 两种输入。当传入 messages 列表时，序列化所有
    消息内容后估算。中文/JSON 混合内容约 2 字符/token（比纯英文更保守），
    宁可高估也不要低估，避免触发 400 错误。
    """
    if isinstance(text, list):
        return sum(_estimate_msg_tokens(m) if isinstance(m, dict) else max(1, len(str(m)) // 2)
                   for m in text)
    return max(1, len(text) // 2)


def _estimate_msg_tokens(msg: dict) -> int:
    """带缓存的单条消息 token 估算（P11）。

    在消息内部写入 `_token_cache = (特征, tokens)`，下次命中相同特征时直接返回。
    特征 = (content 字符数, tool_calls 字符数)，任一变化即失效。
    _token_cache 以 _ 开头， LLMClient._sanitize_messages 会自动剥离，不会透传给 API。
    """
    content = msg.get('content') or ''
    if isinstance(content, str):
        content_len = len(content)
    elif isinstance(content, list):
        content_len = 0
        for part in content:
            if isinstance(part, dict):
                if part.get('type') == 'text':
                    content_len += len(part.get('text', ''))
                elif part.get('type') == 'image_url':
                    content_len += 4000  # image 约 2000 tokens 估值
    else:
        content_len = len(str(content))

    tc_len = 0
    for tc in (msg.get('tool_calls') or []):
        fn = tc.get('function') or {}
        tc_len += len(fn.get('name', '')) + len(fn.get('arguments', ''))

    sig = (content_len, tc_len)
    cached = msg.get('_token_cache')
    if cached is not None and cached[0] == sig:
        return cached[1]
    tokens = max(1, (content_len + tc_len) // 2)
    msg['_token_cache'] = (sig, tokens)
    return tokens


# 历史工具结果折叠后的标记前缀，用于识别与避免重复折叠
_FOLD_MARKER = "➤⬜"
# 折叠后保留的摘要字符数上限
_FOLD_KEEP_CHARS = 300

# ── 分层上下文优先级 ──────────────────────────────────────
PRIORITY_CRITICAL = 0   # 永不压缩：system prompt, 用户约束声明, TurnBoard snapshot
PRIORITY_HIGH = 1       # 最后压缩：最近用户消息, 当前轮工具调用
PRIORITY_NORMAL = 2     # 正常压缩：历史工具结果, 早期 assistant 回复
PRIORITY_DISPOSABLE = 3 # 优先丢弃：早期 system 注入(guardrails/skills), 折叠过的工具结果

# 用户约束声明关键词（包含其中任一则标记为 CRITICAL）
_CRITICAL_KEYWORDS = (
    "记住", "一定要", "不要", "永远", "必须", "禁止", "不允许", "不可以",
    "remember", "always", "never", "must", "important",
)


class ContextManager:
    """上下文管理：token 追踪、压缩、循环检测、guardrails/skills 注入。

    接受任何具有上下文管理接口的对象（Agent）。

    Prefix Cache 优化：
    - messages 列表作为"不可变前缀"保持稳定，不再原地修改历史消息内容
    - guardrails/skills/board_failures 独立维护，在 build_llm_messages() 时追加到末尾
    - fold_old_tool_results() 改为记录索引，在组装时做替换，不修改原始数据
    """

    def __init__(self, agent: Any) -> None:
        self._agent = agent
        # P10: 上次 orphan 扫描时 messages 的长度快照，用于跳过冗余扫描
        self._last_orphan_check_len: int = -1
        # ── Prefix Cache 优化字段 ──
        # 已折叠的 tool 消息索引集合（不修改原始 content，在 build_llm_messages 时替换）
        self._folded_indices: dict[int, str] = {}  # msg_index -> folded_content
        # 独立维护的动态注入内容（不插入 messages 数组，避免破坏前缀）
        self._current_guardrails: str = ""
        self._current_skills: str = ""
        self._current_board_failures: str = ""
        # 缓存命中率追踪
        self._consecutive_cache_misses: int = 0

    # ── token 追踪 ──────────────────────────────────────────

    def track_usage(self, resp: dict) -> None:
        """从 LLM 响应中提取 token 用量并累加到累计值。"""
        usage = resp.get("usage") or {}
        if usage:
            self._agent._total_tokens += usage.get("total_tokens", 0)

    # ── 工具结果入栈截断 ────────────────────────────────────

    def truncate_tool_result(self, result: str) -> str:
        """工具结果入栈前按上限截断：超长保留头尾并标注，避免单条结果撑爆上下文。

        自适应截断：随着对话变长（messages 数量增多），自动降低单条 tool result
        的保留上限，避免后期 token 消耗过快。
        保留头部 70%、尾部 30%（尾部常含结论/汇总行），中间省略并注明省略字符数。
        """
        if not isinstance(result, str):
            return result
        base_limit = getattr(self._agent.config, "tool_result_max_chars", 0)
        if base_limit <= 0:
            return result
        # 自适应：消息越多，截断越激进（最低 2000 字符）
        msg_count = len(self._agent.messages)
        adaptive_limit = max(2000, base_limit - (msg_count // 10) * 500)
        if len(result) <= adaptive_limit:
            return result
        head = int(adaptive_limit * 0.7)
        tail = adaptive_limit - head
        omitted = len(result) - adaptive_limit
        return (
            result[:head]
            + f"\n\n... [工具结果过长，已省略中间 {omitted} 字符，如需完整内容请缩小查询范围重试] ...\n\n"
            + result[-tail:]
        )

    # ── 历史工具轮折叠（滑动窗口保鲜）──────────────────────

    def fold_old_tool_results(self) -> None:
        """仅最近 N 轮保留完整 tool 结果，更早的记录为"待折叠"。

        Prefix Cache 优化：不再原地修改 tool 消息 content，而是将需要折叠的索引
        记录到 _folded_indices 中。在 build_llm_messages() 组装时才做替换，
        保持 self.messages 的前缀不变，最大化 LLM prefix cache 命中率。
        """
        a = self._agent
        window = getattr(a.config, "tool_fold_window", 0)
        if window <= 0:
            return
        msgs = a.messages
        # 每个带 tool_calls 的 assistant 消息代表一"轮"工具调用
        turn_indices = [
            i for i, m in enumerate(msgs)
            if m.get("role") == "assistant" and m.get("tool_calls")
        ]
        if len(turn_indices) <= window:
            return
        keep_from = turn_indices[-window]  # 此索引及之后的 tool 结果保留完整
        for i in range(keep_from):
            if i in self._folded_indices:
                continue  # 已记录过
            m = msgs[i]
            if m.get("role") != "tool":
                continue
            content = m.get("content")
            if not isinstance(content, str) or content.startswith(_FOLD_MARKER):
                continue
            if len(content) <= _FOLD_KEEP_CHARS:
                continue
            name = m.get("name", "")
            self._folded_indices[i] = f"{_FOLD_MARKER}[{name} 早期结果已折叠] {content[:_FOLD_KEEP_CHARS]}..."

    # ── system 注入去重 ─────────────────────────────────────

    def inject_system_once(self, marker: str, content: str, priority: int = PRIORITY_NORMAL) -> None:
        """注入带标记的 system 消息。

        Prefix Cache 优化：guardrails/skills/board_failures 三类标记不再插入 messages
        数组，而是维护在独立字段中，在 build_llm_messages() 时追加到末尾。
        其他标记仍按原逻辑处理（删旧追新）。
        """
        # 独立字段化的标记：不修改 messages 数组，保持前缀稳定
        if marker == "guardrails":
            self._current_guardrails = content
            return
        if marker == "skills":
            self._current_skills = content
            return
        if marker == "board_failures":
            self._current_board_failures = content
            return
        # 其他标记：仍按原逻辑（删旧追新）
        a = self._agent
        a.messages = [
            m for m in a.messages
            if not (m.get("role") == "system" and m.get("_sysmark") == marker)
        ]
        a.messages.append({"role": "system", "content": content, "_sysmark": marker, "_priority": priority})

    def mark_user_critical(self, user_message: str) -> None:
        """检测用户消息是否包含约束声明关键词，是则标记为 CRITICAL。

        在 Agent.run() 添加用户消息后调用，确保重要约束不被压缩丢弃。
        """
        msg_lower = user_message.lower()
        if any(kw in msg_lower for kw in _CRITICAL_KEYWORDS):
            # 标记最后一条用户消息为 CRITICAL
            a = self._agent
            for i in range(len(a.messages) - 1, -1, -1):
                if a.messages[i].get('role') == 'user':
                    a.messages[i]['_priority'] = PRIORITY_CRITICAL
                    break

    # ── build_llm_messages：前缀稳定的消息组装 ──────────────

    def build_llm_messages(self) -> list[dict[str, Any]]:
        """组装发送给 LLM 的最终 messages 列表（不修改 self._agent.messages）。

        Prefix Cache 优化策略：
        1. 原样复制 messages（frozen prefix 不变）
        2. 对 _folded_indices 中的 tool 消息做 content 替换（仅在副本上）
        3. 在末尾追加 guardrails/skills/board_failures（如有）

        这样 messages[0..N] 的前缀在多次 iteration 之间保持一致，
        LLM 提供商的 prefix cache 可以命中，显著降低 prompt token 成本。
        """
        a = self._agent
        result: list[dict[str, Any]] = []

        for i, msg in enumerate(a.messages):
            if i in self._folded_indices:
                # 对折叠的 tool 消息创建浅拷贝，替换 content
                folded_msg = {**msg, "content": self._folded_indices[i]}
                result.append(folded_msg)
            else:
                result.append(msg)

        # 追加独立维护的动态内容（始终在末尾，不影响前缀）
        if self._current_skills:
            result.append({"role": "system", "content": self._current_skills, "_sysmark": "skills"})
        if self._current_guardrails:
            result.append({"role": "system", "content": self._current_guardrails, "_sysmark": "guardrails"})
        if self._current_board_failures:
            result.append({"role": "system", "content": self._current_board_failures, "_sysmark": "board_failures"})

        return result

    # ── 循环检测（成本感知 + 渐进干预）────────────────────

    def is_looping(self, current: list[tuple[str, str]], turn_tokens: int = 0) -> int:
        """滑动窗口循环检测，返回循环级别 0-3。

        成本感知：当本轮累计 token 消耗超过阈值的 30% 时，降低检测阈值。
        渐进干预：
          Level 0: 正常执行
          Level 1: 注入提示（match_count >= threshold - 1 且 > 0）
            → 不跳过执行，但追加 system 消息提醒模型尝试不同策略
          Level 2: 跳过 + 恢复 schema（match_count >= threshold）
            → 当前行为，但不恢复全量 schema，仅追加核心工具
          Level 3: 强制终止（match_count >= threshold + 1）
            → 直接走 _force_final_summary 路径

        宽松检测（只比较工具名、忽略参数）适用于：
        1. 浏览器操作；
        2. 单一工具名的重复调用（如 db_query 反复换 SQL 写法重试）。
        其他多工具组合仍使用严格检测（比较工具名+参数）。
        """
        history = self._agent._call_history
        if not current or not history:
            return 0

        current_tools = [name for name, _ in current]
        is_browser_op = any(name.startswith("browser_") for name in current_tools)
        is_single_tool_repeat = len(set(current_tools)) == 1

        # 计算匹配数
        if is_browser_op:
            # 浏览器操作：宽松检测（只比较工具名）
            current_sig = tuple(sorted(current_tools))
            match_count = 0
            for h in history:
                h_tools = tuple(sorted(name for name, _ in h))
                if h_tools == current_sig:
                    match_count += 1
        elif is_single_tool_repeat:
            # 单一工具名重复：参数感知检测
            # 只比较工具名时，若参数差异较大则不视为重复
            # 避免如 run_shell 不同命令被误判为循环
            current_sig = tuple(sorted(current_tools))
            match_count = 0
            current_args = current[0][1] if current else ""
            for h in history:
                h_tools = tuple(sorted(name for name, _ in h))
                if h_tools != current_sig:
                    continue
                h_args = h[0][1] if h else ""
                if _args_similarity(current_args, h_args) >= 0.6:
                    match_count += 1
        else:
            match_count = sum(1 for h in history if h == current)

        # 基础阈值
        base_threshold = max(2, len(history) // 3 + 1)

        # 成本感知：token 消耗超过阈值 30% 时降低阈值
        token_threshold = self._agent.config.context_token_threshold
        if turn_tokens > token_threshold * 0.3:
            threshold = max(1, base_threshold - 1)
        else:
            threshold = base_threshold

        # 返回级别 0-3
        if match_count >= threshold + 1:
            return 3  # 强制终止
        elif match_count >= threshold:
            return 2  # 跳过执行
        elif match_count >= max(1, threshold - 1) and match_count > 0:
            return 1  # 注入提示
        return 0

    # ── 上下文压缩 ──────────────────────────────────────────

    _WARNING_RATIO = 0.70

    def maybe_warn_token_usage(self) -> None:
        """Token 用量达到预警阈值时发射警告事件，提醒用户可手动压缩。"""
        a = self._agent
        threshold = a.config.context_token_threshold
        if threshold <= 0:
            return
        ratio = a._total_tokens / threshold
        if ratio >= self._WARNING_RATIO and not getattr(a, '_token_warned', False):
            a._token_warned = True
            pct = int(ratio * 100)
            a._emit({
                "type": "token_warning",
                "total_tokens": a._total_tokens,
                "threshold": threshold,
                "usage_pct": pct,
                "message": f"上下文已使用约 {pct}%，可点击顶栏压缩按钮主动释放空间",
            })
        elif ratio < self._WARNING_RATIO:
            a._token_warned = False

    # ── 结构化提取（零 LLM 调用摘要）────────────────────────

    _SUMMARY_MAX_CHARS = 2000  # 结构化摘要总输出上限

    def _build_structured_summary(self, old_messages: list[dict]) -> str:
        """确定性结构化提取：从可压缩消息中提取关键事实骨架。

        零 LLM 调用，纯规则提取，保留因果链骨架：
        - user 消息：保留前 200 字符（用户意图不可丢）
        - assistant（纯文本）：保留前 100 字符，标记为 [决策]
        - assistant（tool_calls）：提取工具名 + 参数摘要
        - tool 消息：tool_name + success/fail + 关键输出前 80 字符

        总输出限制在 _SUMMARY_MAX_CHARS 以内，超限从最早条目删除。
        """
        entries: list[str] = []

        for m in old_messages:
            role = m.get('role', '')
            content = m.get('content') or ''

            if role == 'user':
                text = content[:200].replace('\n', ' ').strip()
                if text:
                    entries.append(f'- [用户] {text}')

            elif role == 'assistant':
                tool_calls = m.get('tool_calls')
                if tool_calls:
                    # 提取调用的工具名列表
                    names = []
                    for tc in tool_calls:
                        fn = tc.get('function', {})
                        name = fn.get('name', '?')
                        args_str = fn.get('arguments', '')
                        # 提取参数中的关键值（文件路径等）
                        arg_hint = self._extract_arg_hint(args_str)
                        names.append(f'{name}({arg_hint})' if arg_hint else name)
                    call_summary = ', '.join(names)[:150]
                    entries.append(f'- [调用] {call_summary}')
                elif content:
                    text = content[:100].replace('\n', ' ').strip()
                    if text:
                        entries.append(f'- [决策] {text}')

            elif role == 'tool':
                name = m.get('name', '?')
                success, hint = self._judge_tool_result(content)
                status = '成功' if success else '失败'
                if hint:
                    entries.append(f'- [操作] {name} → {status} | {hint[:80]}')
                else:
                    entries.append(f'- [操作] {name} → {status}')

        if not entries:
            return ''

        # 总输出上限控制：超限从最早的条目开始删除
        result = '\n'.join(entries)
        while len(result) > self._SUMMARY_MAX_CHARS and len(entries) > 3:
            entries.pop(0)
            result = '\n'.join(entries)

        return f'## 历史操作摘要（结构化提取）\n\n{result}'

    @staticmethod
    def _extract_arg_hint(args_str: str) -> str:
        """从 tool_calls 的 arguments JSON 中提取关键提示（如文件路径）。"""
        if not args_str:
            return ''
        try:
            import json
            args = json.loads(args_str)
            # 优先提取常见的路径/文件参数
            for key in ('path', 'file_path', 'filename', 'file', 'url', 'pattern', 'command'):
                val = args.get(key)
                if val and isinstance(val, str):
                    return val[:60]
            # 取第一个字符串值
            for val in args.values():
                if isinstance(val, str) and len(val) > 2:
                    return val[:40]
        except (ValueError, TypeError):
            pass
        return ''

    @staticmethod
    def _judge_tool_result(content: str) -> tuple[bool, str]:
        """判断 tool 消息的执行结果：(success, hint_text)。"""
        if not content:
            return True, ''
        # 尝试解析 JSON 格式的 tool result
        try:
            import json
            data = json.loads(content)
            if isinstance(data, dict):
                success = data.get('success', True)
                # 提取有意义的摘要
                detail = data.get('detail', '') or data.get('error', '') or data.get('output', '')
                if isinstance(detail, str):
                    hint = detail[:80].replace('\n', ' ').strip()
                else:
                    hint = str(detail)[:80]
                return bool(success), hint
        except (ValueError, TypeError):
            pass
        # 非 JSON：通过关键词判断
        content_lower = content[:500].lower()
        is_fail = any(kw in content_lower for kw in ('error', 'fail', 'traceback', 'exception', '失败'))
        # 取首行作为 hint
        first_line = content.split('\n', 1)[0][:80].strip()
        return not is_fail, first_line

    # ── (deprecated) LLM 摘要 ─────────────────────────────────

    def _summarize_old_messages(self, old_messages: list[dict]) -> str:
        """[DEPRECATED] 对旧消息调用 LLM 生成摘要。

        已被 _build_structured_summary() 替代。保留此方法仅为向后兼容。
        新代码请勿调用此方法。
        """
        a = self._agent
        parts = []
        for m in old_messages:
            role = m.get('role', '')
            content = m.get('content') or ''
            if content and role in ('user', 'assistant'):
                parts.append(f'[{role}] {content[:400]}')
            elif content and role == 'tool':
                name = m.get('name', '')
                parts.append(f'[tool:{name}] {content[:200]}')
        if not parts:
            return ''
        conversation_text = '\n'.join(parts)
        if len(conversation_text) < 200:
            return conversation_text

        try:
            summary_resp = a.llm.chat(
                [{"role": "system", "content": build_summarize_prompt(conversation_text)}],
                tools=[],
                stream=False,
            )
            a._track_usage(summary_resp)
            return (summary_resp['choices'][0]['message'].get('content') or '').strip()
        except Exception as e:
            import logging
            logging.getLogger(__name__).debug(f'压缩摘要 LLM 调用失败，fallback 到截断策略: {e}')
            return ContextManager._truncate_messages_summary(old_messages)

    @staticmethod
    def _truncate_messages_summary(old_messages: list[dict]) -> str:
        """LLM 摘要失败时的 fallback：截断保留每条消息的关键部分。"""
        parts = []
        for m in old_messages:
            role = m.get('role', '')
            content = m.get('content') or ''
            if not content:
                continue
            if role in ('user', 'assistant'):
                parts.append(f'[{role}] {content[:200]}')
            elif role == 'tool':
                name = m.get('name', '')
                parts.append(f'[tool:{name}] {content[:100]}')
        return '\n'.join(parts) if parts else ''

    @staticmethod
    def _fix_orphaned_tool_calls(messages: list[dict]) -> None:
        """原地修复消息列表中的孤立 tool_calls 和错误消息顺序。

        规则：
        1. assistant(tool_calls) 后必须紧跟对应的 tool 消息
        2. 没有对应 tool 结果 → 删除 tool_calls 字段或整条消息
        3. 孤立的 tool 消息（前面没有对应 assistant）→ 删除
        4. 非 tool 消息夹在 assistant(tool_calls) 和 tool 之间 → 移到 tool 之后
        """
        if not messages:
            return

        # 第一步：修复消息顺序
        i = 0
        while i < len(messages):
            msg = messages[i]
            if msg.get('role') == 'assistant' and msg.get('tool_calls'):
                expected_ids = {tc.get('id') for tc in msg['tool_calls'] if tc.get('id')}
                j = i + 1
                displaced = []
                tool_msgs = []
                while j < len(messages):
                    if messages[j].get('role') == 'tool' and messages[j].get('tool_call_id') in expected_ids:
                        tool_msgs.append(messages[j])
                        j += 1
                    elif messages[j].get('role') == 'tool':
                        break
                    elif not tool_msgs:
                        displaced.append(messages[j])
                        j += 1
                    else:
                        break
                if displaced and tool_msgs:
                    new_segment = [msg] + tool_msgs + displaced
                    messages[i:j] = new_segment
                i = j if tool_msgs else i + 1
            else:
                i += 1

        # 第二步：清理孤立的 tool_calls 和 tool 消息
        available_tool_ids = set()
        for msg in messages:
            if msg.get('role') == 'tool' and msg.get('tool_call_id'):
                available_tool_ids.add(msg['tool_call_id'])

        parent_tool_call_ids = set()
        for msg in messages:
            if msg.get('role') == 'assistant' and msg.get('tool_calls'):
                for tc in msg['tool_calls']:
                    if tc.get('id'):
                        parent_tool_call_ids.add(tc['id'])

        to_remove_indices = []
        for i, msg in enumerate(messages):
            if msg.get('role') == 'assistant' and msg.get('tool_calls'):
                tool_calls = msg['tool_calls']
                valid_calls = [
                    tc for tc in tool_calls
                    if tc.get('id') in available_tool_ids
                ]
                if not valid_calls:
                    if msg.get('content'):
                        del msg['tool_calls']
                    else:
                        to_remove_indices.append(i)
                elif len(valid_calls) < len(tool_calls):
                    msg['tool_calls'] = valid_calls
            elif msg.get('role') == 'tool':
                tool_call_id = msg.get('tool_call_id')
                if tool_call_id and tool_call_id not in parent_tool_call_ids:
                    to_remove_indices.append(i)

        for i in reversed(to_remove_indices):
            messages.pop(i)

    def compress_context(self, force: bool = False) -> dict:
        """主动压缩上下文（可由前端手动触发）。

        分层压缩策略（Tiered Context）：
        1. CRITICAL 永不压缩（用户约束/TurnBoard 快照）
        2. DISPOSABLE 优先丢弃（早期 guardrails/skills 注入）
        3. NORMAL 通过 LLM 摘要压缩
        4. HIGH 和 CRITICAL 保留不动
        5. 压缩后注入 TurnBoard.snapshot() 作为抗压缩锚点
        """
        a = self._agent
        keep = a.config.keep_recent
        if len(a.messages) <= keep + 1 and not force:
            return {'compressed': False, 'reason': '消息数不足，无需压缩'}

        system = a.messages[0]
        before_count = len(a.messages)
        before_tokens = a._total_tokens

        # 分层：从中间消息中分离 critical 和 disposable
        middle = a.messages[1:-keep] if len(a.messages) > keep + 1 else a.messages[1:]
        recent = a.messages[-keep:] if len(a.messages) > keep else []

        while recent and recent[0].get('role') == 'tool':
            recent.pop(0)
        self._fix_orphaned_tool_calls(recent)

        # 保留 CRITICAL 消息（不参与压缩）
        critical_msgs = [
            m for m in middle
            if m.get('_priority', PRIORITY_NORMAL) <= PRIORITY_CRITICAL
        ]
        # CRITICAL 数量上限保护：超过阈值时将最早的降为 HIGH（避免永久堆积）
        max_critical = getattr(a.config, 'max_critical_messages', 8)
        if len(critical_msgs) > max_critical:
            demoted = critical_msgs[:-max_critical]
            for m in demoted:
                m['_priority'] = PRIORITY_HIGH
            critical_msgs = critical_msgs[-max_critical:]
        # DISPOSABLE 直接丢弃
        compressible = [
            m for m in middle
            if m.get('_priority', PRIORITY_NORMAL) >= PRIORITY_NORMAL
            and m.get('_priority', PRIORITY_NORMAL) != PRIORITY_CRITICAL
        ]

        summary = ''
        if compressible and len(compressible) > 2:
            summary = self._build_structured_summary(compressible)

        a.messages = [system]
        # 保留 critical 消息
        a.messages.extend(critical_msgs)
        if summary:
            a.messages.append({
                'role': 'system',
                'content': history_summary_msg(summary),
            })
        # TurnBoard 快照注入（抗压缩锚点）
        if hasattr(a, 'board') and not a.board.is_empty():
            snapshot = a.board.snapshot(max_chars=1500)
            if snapshot:
                a.messages.append({
                    'role': 'system',
                    'content': snapshot,
                    '_sysmark': 'board_snapshot',
                    '_priority': PRIORITY_CRITICAL,
                })
        a.messages.extend(recent)

        # P11: 利用消息级 token 缓存重算，避免重复解析长文本
        a._total_tokens = sum(_estimate_msg_tokens(m) for m in a.messages)

        after_count = len(a.messages)
        saved_tokens = before_tokens - a._total_tokens
        a._token_warned = False
        a._call_history.clear()
        # 压缩后重置动态工具组，工具集回归核心（避免长对话膨胀）
        if hasattr(a, '_active_groups'):
            a._active_groups.clear()
        # 压缩后重置折叠索引（消息列表已重建，旧索引失效）
        self._folded_indices.clear()

        result = {
            'compressed': True,
            'before_messages': before_count,
            'after_messages': after_count,
            'before_tokens': before_tokens,
            'after_tokens': a._total_tokens,
            'saved_tokens': max(0, saved_tokens),
            'has_summary': bool(summary),
        }
        a._emit({'type': 'context_compressed', **result})
        return result

    def emergency_compress(self) -> dict:
        """紧急压缩：当 LLM 返回 400 上下文超长时调用。"""
        import logging
        _log = logging.getLogger(__name__)
        a = self._agent

        self.compress_context(force=True)

        total_chars = sum(
            len(self._extract_message_text(m)) for m in a.messages
        )
        estimated_tokens = total_chars // 2
        safe_limit = int(a.config.context_token_threshold * 0.7)

        if estimated_tokens <= safe_limit:
            _log.info(f'Emergency compress: {estimated_tokens} tokens, OK')
            return {'emergency': True, 'tokens_after': estimated_tokens}

        _MAX_MSG_LEN = 500
        truncated = 0
        for msg in a.messages:
            content = msg.get('content') or ''
            if isinstance(content, str) and len(content) > _MAX_MSG_LEN:
                role = msg.get('role', '')
                if role in ('tool', 'assistant'):
                    msg['content'] = content[:_MAX_MSG_LEN] + '... [紧急截断]'
                    truncated += 1
        if truncated:
            _log.info(f'Emergency compress: 截断 {truncated} 条长消息')

        total_chars = sum(len(self._extract_message_text(m)) for m in a.messages)
        estimated_tokens = total_chars // 2

        if estimated_tokens <= safe_limit:
            a._total_tokens = estimated_tokens
            a._emit({'type': 'context_compressed', 'compressed': True, 'emergency': True, 'tokens_after': estimated_tokens})
            return {'emergency': True, 'tokens_after': estimated_tokens}

        # P14: 末级降级也按优先级保留 —— 先取 CRITICAL 消息（用户约束/board_snapshot 等），
        # 再补最近 3 条，确保约束声明不会因激进裁剪而丢失。
        system = a.messages[0]
        middle_and_tail = a.messages[1:]
        critical_kept = [
            m for m in middle_and_tail
            if m.get('_priority', PRIORITY_NORMAL) <= PRIORITY_CRITICAL
        ]
        # CRITICAL 消息也设上限，避免堆积导致仍然超长
        max_critical = min(getattr(a.config, 'max_critical_messages', 8), 6)
        if len(critical_kept) > max_critical:
            critical_kept = critical_kept[-max_critical:]
        recent_n = a.messages[-3:]
        while recent_n and recent_n[0].get('role') == 'tool':
            recent_n.pop(0)
        # 合并去重（按 id 保序），critical 在前，recent 在后
        seen_ids: set[int] = set()
        merged: list[dict] = []
        for m in critical_kept + recent_n:
            mid = id(m)
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            merged.append(m)
        self._fix_orphaned_tool_calls(merged)
        a.messages = [system]
        a.messages.append({'role': 'system', 'content': EMERGENCY_COMPRESS_MSG})
        a.messages.extend(merged)
        # P11: 用缓存函数重算 token
        a._total_tokens = sum(_estimate_msg_tokens(m) for m in a.messages)
        # 重置增量 orphan 状态
        self._last_orphan_check_len = len(a.messages)
        a._emit({'type': 'context_compressed', 'compressed': True, 'emergency': True, 'tokens_after': a._total_tokens})
        _log.warning(f'Emergency compress: 只保留 {len(a.messages)} 条消息, ~{a._total_tokens} tokens')
        return {'emergency': True, 'tokens_after': a._total_tokens}

    def preflight_check(self) -> None:
        """LLM 调用前的 token 预检和消息合规性检查。

        P10 优化：orphan 扫描是 O(n^2) 级别，长对话每 turn 都跑一次开销大。
        改为增量：仅当 messages 数量发生变化时才做扫描；长度不变说明消息集合稳定，
        且上一轮已被扫过一次，无需重复。压缩后由压缩逻辑显式重置计数器。
        """
        a = self._agent
        if not a.messages:
            return
        # P11: 利用消息级 token 缓存，避免每次全量重算
        estimated = sum(_estimate_msg_tokens(m) for m in a.messages)
        safe_limit = a.config.context_token_threshold
        if estimated >= safe_limit and len(a.messages) > a.config.keep_recent + 1:
            import logging
            logging.getLogger(__name__).info(
                f'Preflight: 估算 {estimated} tokens >= 安全阈值 {safe_limit}，强制压缩'
            )
            self.compress_context(force=True)

        # P10: 增量 orphan 修复
        cur_len = len(a.messages)
        if cur_len != self._last_orphan_check_len:
            self._fix_orphaned_tool_calls(a.messages)
            self._last_orphan_check_len = len(a.messages)

    @staticmethod
    def _extract_message_text(msg: dict) -> str:
        """从消息中提取纯文本内容（处理多模态 content 格式 + tool_calls）。"""
        parts = []
        content = msg.get('content') or ''
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    if part.get('type') == 'text':
                        parts.append(part.get('text', ''))
                    elif part.get('type') == 'image_url':
                        parts.append('x' * 2000)
        else:
            parts.append(str(content))

        for tc in (msg.get('tool_calls') or []):
            fn = tc.get('function') or {}
            parts.append(fn.get('name', ''))
            parts.append(fn.get('arguments', ''))

        return '\n'.join(parts)

    def maybe_compress(self) -> None:
        """P8: 收敛压缩链路 —— 保留兼容 API 但改为委托 preflight_check。

        原实现基于 `_total_tokens` 计数决策，与 preflight_check 基于消息文本估算
        的路径存在双通道分裂（可能一路已压缩、另一路仍旧继续触发）。现在统一走
        preflight_check：它使用带缓存的 `_estimate_msg_tokens` 汇总，并且在超限时
        触发同一份 compress_context(force=True)。
        agent.py 的调用点保留即可，不再会产生重复压缩。
        """
        self.preflight_check()

    # ── guardrails 注入 ─────────────────────────────────────

    def inject_guardrails(self, iteration: int) -> None:
        """每隔 N 轮迭代更新 guardrails 内容，确保约束持续生效。

        Prefix Cache 优化：Guardrails 内容维护在独立字段 _current_guardrails 中，
        不插入 messages 数组，不会破坏前缀稳定性。
        首次调用时设定一次，之后仅在到期时刷新内容。
        """
        a = self._agent
        # 首次 iteration 或到期时更新 guardrails
        if iteration == 0 or (iteration > 0 and iteration % a.config.guardrails_interval == 0):
            guardrails = build_multi_turn_guardrails()
            self._current_guardrails = guardrails

    # ── skills 注入 ─────────────────────────────────────────

    def inject_skills(self, user_input: str | None = None) -> None:
        """注入已启用技能的指令到对话中。

        Prefix Cache 优化：技能内容维护在独立字段 _current_skills 中，
        不插入 messages 数组。每次调用重新加载技能文件，支持热更新。

        懒加载优化：传入 user_input 时，仅注入 trigger 匹配的技能完整指令，
        未匹配的技能仅注入一行摘要，大幅减少 token 消耗（~85K → ~2-5K）。
        """
        a = self._agent
        a.skills.reload()
        instructions = a.skills.get_active_instructions(user_input=user_input)
        if instructions:
            self._current_skills = instructions
        else:
            self._current_skills = ""
