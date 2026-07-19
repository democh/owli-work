"""Agent 主循环：理解 -> 工具调用 -> 结果 -> 理解，直至给出最终回复。

Codex 式极简 agentic 循环：信任模型原生能力，单一 while 循环。
- 上下文管理：token 追踪、压缩、循环检测、guardrails/skills 注入
- HITL 确认：高风险操作需用户确认
- ReWOO 并行：无依赖工具并行执行
- 多模态截图：浏览器操作截图自动分析注入
- 停止机制：用户可随时中断
- update_plan 工具：模型自主维护任务计划
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed, wait as futures_wait, FIRST_COMPLETED
from typing import Any, Callable

from ..config import Config, get_model_config
from ..core.llm import LLMClient

logger = logging.getLogger(__name__)
from ..evolution import Evolver, EvolutionScheduler, MetricsCollector, PromptAdapter, UserProfiler
from ..memory import MemoryStore
from ..memory.tools import register_memory_tools
from ..prompts import build_system_prompt, build_tools_overview, build_loop_warning_msg, build_page_navigate_msg
from ..prompts.messages import (
    user_rejected_msg, user_rejected_tool_result, user_stop_tool_result,
    confirmation_timeout_result, browser_page_status_msg, browser_vision_analysis_msg,
)
from ..skill import SkillManager
from ..tool import ToolRegistry, register_builtin, register_web_tools, register_plan_tool
from ..tool.cache import ToolCache
from ..tool.filesystem import ShareFileTool, set_workspace
from ..tool.web_search import set_stop_check
from ..tool.intent_router import route_groups, get_active_tool_names, ALWAYS_ON_TOOLS, TOOL_GROUPS
from .turn_board import TurnBoard
from .speculative import SpeculativeExecutor
from ..prompts import build_group_guides
from ..browser.tools import register_browser_tools, SCREENSHOT_MARKER as _SCREENSHOT_MARKER
from ..ssh.tools import register_ssh_tools
from ..database import register_db_tools
from ..schedule import register_schedule_tools
from ..cron import register_cron_tools
from ..api import register_api_tools
from .context import ContextManager, _estimate_tokens

OnEvent = Callable[[dict[str, Any]], None]


class Agent:
    def __init__(self, config: Config, workspace: str | None = None, on_event: OnEvent | None = None) -> None:
        self.config = config
        self.workspace = workspace or os.getcwd()
        self._on_event = on_event
        self.llm = LLMClient(
            api_key=config.api_key, base_url=config.base_url, model=config.model,
            temperature=config.temperature, top_p=config.top_p,
            max_tokens=config.max_tokens, enable_thinking=config.enable_thinking,
            timeout=config.llm_timeout,
        )
        self._browser_llm: LLMClient | None = None
        if os.getenv("BROWSER_MULTIMODAL", "false").lower() in ("1", "true", "yes"):
            browser_cfg = get_model_config("browser")
            self._browser_llm = LLMClient(
                api_key=browser_cfg.api_key, base_url=browser_cfg.base_url,
                model=browser_cfg.model, temperature=browser_cfg.temperature,
                max_tokens=browser_cfg.max_tokens, timeout=60.0,
            )
            logger.info(f"浏览器多模态 LLM 已启用: {browser_cfg.model} @ {browser_cfg.base_url}")

        # 意图路由 LLM 兜底层（router 用途，未配置时 fallback 到默认模型）
        self._router_llm: LLMClient | None = None
        if config.intent_llm_enabled:
            router_cfg = get_model_config("router")
            self._router_llm = LLMClient(
                api_key=router_cfg.api_key, base_url=router_cfg.base_url,
                model=router_cfg.model, temperature=router_cfg.temperature,
                max_tokens=router_cfg.max_tokens, timeout=config.intent_llm_timeout + 2.0,
            )
            logger.info(f"意图路由 LLM 兜底层已启用: {router_cfg.model}")

        self.registry = ToolRegistry()
        register_builtin(self.registry, workspace=self.workspace, config=config)
        register_plan_tool(self.registry, on_event=self._emit)
        self.registry.register(ShareFileTool(self.workspace, self._emit))
        register_web_tools(self.registry)
        set_stop_check(lambda: self._stop_requested)
        register_browser_tools(self.registry, on_browser_event=self._emit)
        register_ssh_tools(self.registry, on_event=self._emit)
        register_db_tools(self.registry)
        register_api_tools(self.registry)
        register_schedule_tools(self.registry, self.workspace)
        register_cron_tools(self.registry, self.workspace)

        self.memory = MemoryStore(os.path.join(self.workspace, "memories"))
        register_memory_tools(self.registry, self.memory)

        memories_dir = os.path.join(self.workspace, "memories")
        self._metrics = MetricsCollector(memories_dir)
        self._profiler = UserProfiler(memories_dir)
        self._prompt_adapter = PromptAdapter(memories_dir, self._metrics)
        self._evolver = Evolver(
            llm=self.llm, memory=self.memory, metrics=self._metrics,
            profiler=self._profiler, min_tool_calls=config.evolution_reflect_min_tools,
            enabled=config.enable_evolution,
        )
        self._scheduler = EvolutionScheduler(
            metrics=self._metrics, adapter=self._prompt_adapter,
            profiler=self._profiler, base_dir=memories_dir,
            interval_hours=config.evolution_analysis_interval,
        )
        if config.enable_evolution:
            self._scheduler.maybe_run()

        common_skills = os.path.join(self.workspace, "common", "skills")
        legacy_skills = os.path.join(self.workspace, "skills")
        self.skills = SkillManager([common_skills, legacy_skills])

        system_content = build_system_prompt(
            self.workspace,
            tools_overview=build_tools_overview(),
            evolution_adaptations=self._prompt_adapter.get_adaptations() if config.enable_evolution else "",
            # P2: system prompt 不能占满上下文预算，上限取总预算的 20%，但不低于 2000
            token_budget=max(2000, int(config.context_token_threshold * 0.2)),
        )
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]

        self._call_history: list[list[tuple[str, str]]] = []
        self._level2_skip_count: int = 0  # Level 2 连续触发计数，超阈值升级到 Level 3
        self._total_tokens: int = 0
        self._turn_tool_calls: list[dict] = []
        self._stop_requested: bool = False
        # Token 精细化追踪：prompt/completion/cached 分离
        self._usage_breakdown: dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "total_tokens": 0,
        }
        # Sprint 1 优化：TurnBoard 黑板 + ToolCache 缓存
        self.board = TurnBoard()
        self._tool_cache = ToolCache()
        # Sprint 3: 推测性预执行器（streaming 模式生效）
        self._speculative: SpeculativeExecutor | None = None
        self._token_warned: bool = False
        self._last_browser_url: str = ""
        self._pending_confirmation: threading.Event | None = None
        self._confirmation_result: str | None = None
        self._confirmation_request_id: str = ""
        self._user_rejected_last: bool = False
        # 动态工具加载：已激活的领域工具组（累积策略，上下文压缩时重置）
        self._active_groups: set[str] = set()
        self.context = ContextManager(self)

    def __enter__(self) -> "Agent":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def stop(self) -> None:
        self._stop_requested = True
        event = self._pending_confirmation
        if event is not None:
            self._confirmation_result = "stop"
            event.set()

    def close(self) -> None:
        self.llm.close()
        if self._router_llm is not None:
            self._router_llm.close()
        if self._browser_llm is not None:
            self._browser_llm.close()

    def _emit(self, event: dict[str, Any]) -> None:
        if self._on_event:
            self._on_event(event)
        else:
            self._print_event(event)

    def _print_event(self, event: dict[str, Any]) -> None:
        et = event["type"]
        if et == "reasoning_delta":
            if not getattr(self, "_streamed_any", False) or self._cur_kind != "reasoning":
                if getattr(self, "_streamed_any", False):
                    print()
                print("[reasoning] ", end="", flush=True)
                self._cur_kind = "reasoning"
            print(event["content"], end="", flush=True)
            self._streamed_any = True
        elif et == "content_delta":
            if not getattr(self, "_streamed_any", False) or self._cur_kind != "content":
                if getattr(self, "_streamed_any", False):
                    print()
                print("agent> ", end="", flush=True)
                self._cur_kind = "content"
            print(event["content"], end="", flush=True)
            self._streamed_any = True
        elif et == "stream_end":
            if getattr(self, "_streamed_any", False):
                print()
            self._streamed_any = False
        elif et == "reasoning":
            reasoning = event["content"]
            preview = reasoning if len(reasoning) <= 300 else reasoning[:300] + "..."
            print(f"[reasoning] {preview}")
        elif et == "usage":
            print(f"[usage] prompt={event['prompt_tokens']} completion={event['completion_tokens']} total={event['total_tokens']}")
        elif et == "warning":
            print(f"[warn] {event['content']}")
        elif et == "tool_call":
            print(f"[tool] {event['name']}({event['args']})")
        elif et == "tool_result":
            preview = event.get("preview", event["result"])
            print(f"[result] {preview}")
        elif et == "separator":
            print("-" * 40)
        elif et == "context_compressed":
            before = event.get('before_messages', '?')
            after = event.get('after_messages', '?')
            saved = event.get('saved_tokens', 0)
            has_summary = '摘要' if event.get('has_summary') else '截断'
            print(f"[context] 已压缩: {before}→{after}条消息, 节省~{saved}tokens ({has_summary})")
        elif et == "token_warning":
            pct = event.get('usage_pct', 0)
            print(f"[token] ⚠ 上下文已使用约 {pct}%，可手动压缩")
        elif et == "plan_created":
            steps = event.get("steps", [])
            print(f"[plan] 生成执行计划 ({len(steps)} 步)")
            for i, s in enumerate(steps, 1):
                print(f"  STEP {i}: {s}")
        elif et == "plan_update":
            steps = event.get("steps", [])
            completed = sum(1 for s in steps if s.get("status") == "completed")
            print(f"[plan] 更新进度 ({completed}/{len(steps)} 完成)")
        elif et == "done":
            pass
        elif et == "error":
            print(f"[error] {event['content']}")
        elif et == "file_ready":
            size = event.get("size", 0)
            size_str = (
                f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024
                else f"{size / 1024:.1f} KB" if size >= 1024
                else f"{size} B"
            )
            print(f"[file] {event.get('filename', '')} ({size_str}) -> {event.get('path', '')}")

    def run(self, user_input: str) -> str:
        """运行单轮对话：model -> tool_calls -> results -> model 循环。"""
        self._stop_requested = False
        self._turn_start_time = time.perf_counter()
        self.messages.append({"role": "user", "content": user_input})
        self._turn_tool_calls = []
        truncation_buffer = ""
        truncation_continuations = 0
        max_truncation_continuations = 3
        # 每轮重建 TurnBoard 和 ToolCache（Turn 级生命周期）
        self.board = TurnBoard()
        self._tool_cache = ToolCache()
        # P12: Turn 级共享 Speculative 线程池，避免每 iteration 创建/销毁两个线程。
        # 仅在 streaming + speculative 启用时延迟创建，避免无谓开销。
        self._turn_speculative_pool: ThreadPoolExecutor | None = None

        # 分层上下文：检测用户约束声明，标记为 CRITICAL
        self.context.mark_user_critical(user_input)

        # 动态工具加载：两阶段意图路由（关键词快速路径 + LLM 语义兜底）
        hit_groups = route_groups(
            user_input,
            llm=self._router_llm,
            enabled=self.config.intent_llm_enabled,
            high_conf_threshold=self.config.intent_high_conf_threshold,
            timeout=self.config.intent_llm_timeout,
        )
        if hit_groups:
            self._active_groups |= hit_groups
        active_tools = get_active_tool_names(self._active_groups)

        self.context.inject_skills(user_input)
        self._inject_episodic_context(user_input)
        self._inject_group_guides(self._active_groups)

        for iteration in range(self.config.max_iterations):
            if self._stop_requested:
                break
            # P8: 不再在 iteration 头重复调 maybe_compress。
            # preflight_check 已基于带缓存的消息级 token 估算统一汇算，在超限时
            # 自行触发 compress_context(force=True)，避免双通道重复压缩。
            self.context.fold_old_tool_results()
            self.context.maybe_warn_token_usage()
            self.context.inject_guardrails(iteration)

            # TurnBoard: 注入未解决失败提醒（iteration > 0 时）
            if iteration > 0 and self.board.has_unresolved_failures():
                failed = self.board.get_failed_paths()
                hint = "\n".join(f"- {p}" for p in failed[:5])
                self.context.inject_system_once(
                    "board_failures",
                    f"## ⚠️ 以下文件验证失败，请优先修复\n{hint}",
                )

            # Sprint 3: 自适应 Schema 裁剪（减少后期轮次 token 消耗）
            # 修复后的策略：仅保留 ALWAYS_ON + 本轮实际使用过的工具同组工具，
            # 不再累积历史 active_groups，避免裁剪被抵消。
            if (self.config.schema_pruning_enabled
                    and iteration >= self.config.schema_pruning_after_iteration
                    and self._turn_tool_calls):
                used_tools = {tc["name"] for tc in self._turn_tool_calls}
                used_groups = {g for g, info in TOOL_GROUPS.items()
                               if info["tools"] & used_tools}
                pruned_tools = ALWAYS_ON_TOOLS | {
                    t for g in used_groups for t in TOOL_GROUPS[g]["tools"]
                }
                # 也保留本次已使用工具自身（防止奇异情况）
                pruned_tools |= used_tools
                active_tools = pruned_tools

            on_delta = self._make_on_delta() if self.config.stream else None
            # Sprint 3: 推测性预执行（仅 streaming + 开关启用时生效）
            on_tool_detected = None
            if self.config.stream and getattr(self.config, 'speculative_enabled', True):
                # 上一轮的 speculative 如果未释放（异常路径），先回收
                if self._speculative is not None:
                    try:
                        self._speculative.cancel_all()
                    except Exception:
                        pass
                # P12: 惰性创建 turn 级共享 pool
                if self._turn_speculative_pool is None:
                    self._turn_speculative_pool = ThreadPoolExecutor(
                        max_workers=2, thread_name_prefix="speculative-turn"
                    )
                self._speculative = SpeculativeExecutor(
                    cache=self._tool_cache,
                    executor_fn=lambda name, args: self.registry.execute(name, args),
                    pool=self._turn_speculative_pool,
                )
                on_tool_detected = self._on_speculative_tool_detected
            else:
                self._speculative = None
            self._context_retry_used = False
            self.context.preflight_check()

            try:
                resp = self.llm.chat(
                    self.context.build_llm_messages(),
                    tools=self.registry.list_schemas_subset(active_tools),
                    stream=self.config.stream, on_delta=on_delta,
                    on_tool_detected=on_tool_detected,
                )
            except Exception as e:
                err_str = str(e).lower()
                if ("context" in err_str or "token" in err_str or "too long" in err_str
                        or "maximum" in err_str or "length" in err_str) and not getattr(self, '_context_retry_used', False):
                    self._context_retry_used = True
                    self._emit({"type": "warning", "content": "上下文超长，正在紧急压缩后重试..."})
                    logging.getLogger(__name__).warning(f'LLM 上下文超长错误，强制压缩: {e}')
                    self.context.emergency_compress()
                    on_delta = self._make_on_delta() if self.config.stream else None
                    resp = self.llm.chat(
                        self.context.build_llm_messages(),
                        tools=self.registry.list_schemas_subset(active_tools),
                        stream=self.config.stream, on_delta=on_delta,
                        on_tool_detected=on_tool_detected,
                    )
                else:
                    raise
            if self.config.stream:
                self._emit({"type": "stream_end"})

            choice = resp["choices"][0]
            msg = choice["message"]
            finish_reason = choice.get("finish_reason")

            usage = resp.get("usage") or {}
            if usage:
                self._total_tokens += usage.get("total_tokens", 0)
                # 精细化追踪：prompt/completion/cached 分离
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                # DeepSeek 返回 prompt_cache_hit_tokens；OpenAI/Anthropic 可能返回 cache_read_input_tokens
                cached_tokens = (
                    usage.get("prompt_cache_hit_tokens", 0)
                    or usage.get("cache_read_input_tokens", 0)
                    or 0
                )
                self._usage_breakdown["prompt_tokens"] += prompt_tokens
                self._usage_breakdown["completion_tokens"] += completion_tokens
                self._usage_breakdown["cached_tokens"] += cached_tokens
                self._usage_breakdown["total_tokens"] += usage.get("total_tokens", 0)
                # 计算缓存命中率
                cache_hit_ratio = round(cached_tokens / max(1, prompt_tokens), 2)
                self._emit({
                    "type": "usage",
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": usage.get("total_tokens", 0),
                    "cached_tokens": cached_tokens,
                    "cache_hit_ratio": cache_hit_ratio,
                })
                # 缓存命中率连续偏低时日志告警
                if cached_tokens == 0 and prompt_tokens > 1000:
                    self.context._consecutive_cache_misses += 1
                    if self.context._consecutive_cache_misses >= 3:
                        logger.warning(
                            f"连续 {self.context._consecutive_cache_misses} 次 LLM 调用无缓存命中，"
                            f"前缀稳定性可能存在问题"
                        )
                else:
                    self.context._consecutive_cache_misses = 0
            else:
                self._total_tokens += _estimate_tokens(msg.get("content") or "")

            if not self.config.stream:
                reasoning = msg.get("reasoning_content")
                if reasoning:
                    self._emit({"type": "reasoning", "content": reasoning})

            if finish_reason == "length":
                self._emit({"type": "warning", "content": "输出因 max_tokens 被截断，考虑调大 MAX_TOKENS 或拆分任务"})
            elif finish_reason == "content_filter":
                self._emit({"type": "warning", "content": "内容被安全过滤拦截"})

            assistant_msg: dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
            if msg.get("tool_calls"):
                assistant_msg["tool_calls"] = msg["tool_calls"]
            self.messages.append(assistant_msg)

            tool_calls = msg.get("tool_calls") or []

            if finish_reason == "length" and tool_calls:
                for tc in tool_calls:
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc.get("id", ""),
                        "name": tc.get("function", {}).get("name", ""),
                        "content": json.dumps({"success": False, "detail": "工具调用参数因输出超过 max_tokens 被截断而不完整，未执行。请精简参数或拆分为多次调用后重试。"}, ensure_ascii=False),
                    })
                self.messages.append({
                    "role": "system",
                    "content": "## 输出截断提醒\n\n上一次回复因达到 max_tokens 上限被截断。请精简参数或拆分为多次调用后重试。",
                })
                continue

            if not tool_calls:
                reply = msg.get("content") or ""
                if finish_reason == "length" and truncation_continuations < max_truncation_continuations:
                    truncation_continuations += 1
                    truncation_buffer += reply
                    self._emit({"type": "warning", "content": f"回复较长，正在自动续写（{truncation_continuations}/{max_truncation_continuations}）"})
                    self.messages.append({"role": "user", "content": "你上一条回复因长度上限被截断。请紧接着中断处继续输出剩余内容，不要重复已输出的文字，直接续写。"})
                    continue
                reply = truncation_buffer + reply
                self._finish_turn(user_input, reply)
                return reply

            current_calls = [
                (tc.get("function", {}).get("name", ""), tc.get("function", {}).get("arguments", ""))
                for tc in tool_calls
            ]
            # 渐进式循环检测（成本感知，返回级别 0-3）
            # Level 2 连续跳过超过 2 次时，直接升级到 Level 3 强制终止
            loop_level = self.context.is_looping(current_calls, turn_tokens=self._total_tokens)
            if loop_level >= 2 and self._level2_skip_count >= 2:
                loop_level = 3
            if loop_level >= 3:
                # Level 3: 强制终止，直接走总结路径
                self._emit({"type": "warning", "content": "检测到持续循环操作，强制终止并输出总结"})
                for tc in tool_calls:
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc.get("id", ""),
                        "name": tc.get("function", {}).get("name", ""),
                        "content": json.dumps({"success": False, "detail": "循环检测强制终止"}),
                    })
                self._level2_skip_count = 0
                reply = self._force_final_summary(user_input)
                self._finish_turn(user_input, reply)
                return reply
            elif loop_level >= 2:
                # Level 2: 跳过执行 + 恢复 schema
                self._level2_skip_count += 1
                self._emit({
                    "type": "warning",
                    "content": f"检测到重复操作模式，请尝试不同方案"
                               f"（连续第 {self._level2_skip_count} 次跳过，超过 2 次将强制终止）",
                })
                for tc in tool_calls:
                    self.messages.append({
                        "role": "tool", "tool_call_id": tc.get("id", ""),
                        "name": tc.get("function", {}).get("name", ""),
                        "content": json.dumps({"success": False, "detail": "操作已在循环检测中跳过，请获取最新状态后尝试不同方案"}),
                    })
                self.messages.append({"role": "system", "content": f"## 循环检测警告\n\n{build_loop_warning_msg()}"})
                # 恢复全量 schema 给 LLM 额外选项打破循环
                self._active_groups = set(TOOL_GROUPS.keys())
                active_tools = get_active_tool_names(self._active_groups)
                self._turn_tool_calls = []
                # 仍记录调用历史，使 match_count 自然增长以触发 Level 3
                self._call_history.append(current_calls)
                if len(self._call_history) > self.config.loop_window:
                    self._call_history.pop(0)
                continue
            elif loop_level >= 1:
                # Level 1: 注入提示，不跳过执行，给模型自我纠正的机会
                self._emit({"type": "warning", "content": "检测到类似操作模式，建议尝试不同策略"})
                self.messages.append({
                    "role": "system",
                    "content": "## 操作模式提醒\n\n检测到你正在重复类似的操作。"
                              "请先暂停，分析之前的失败原因，然后尝试完全不同的方法或工具。"
                              "如果同一方法已经失败多次，请考虑："
                              "\n1. 使用不同的工具\n2. 修改参数策略\n3. 跳过此步骤直接给出现有结果",
                })
            # Level 0: 模型已改变策略，重置连续跳过计数
            if loop_level == 0:
                self._level2_skip_count = 0
            self._call_history.append(current_calls)
            if len(self._call_history) > self.config.loop_window:
                self._call_history.pop(0)

            hitl_calls, sequential_calls, parallel_calls = [], [], []
            _SEQUENTIAL_TOOLS = {"browser_task"}
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                tc_parsed = {"tc": tc, "name": name, "args": args}
                if self._needs_confirmation(name, args):
                    hitl_calls.append(tc_parsed)
                elif name in _SEQUENTIAL_TOOLS:
                    sequential_calls.append(tc_parsed)
                else:
                    parallel_calls.append(tc_parsed)

            for item in hitl_calls:
                if self._stop_requested:
                    break
                tc, name, args = item["tc"], item["name"], item["args"]
                request_id = str(uuid.uuid4())[:8]
                reason = self._get_risk_reason(name, args)
                self._emit({"type": "confirmation_request", "tool_name": name, "args": args, "reason": reason, "request_id": request_id})
                decision = self._wait_for_confirmation(request_id, timeout=300)
                if decision == "stop" or self._stop_requested:
                    result = user_stop_tool_result(name)
                    self._emit({"type": "tool_result", "name": name, "result": result, "preview": result})
                    self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": result})
                    break
                elif decision == "reject":
                    result = user_rejected_tool_result(name)
                    self._user_rejected_last = True
                    self._emit({"type": "tool_result", "name": name, "result": result, "preview": result})
                    self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": result})
                    self.messages.append({"role": "system", "content": user_rejected_msg(name)})
                    continue
                elif decision == "timeout":
                    result = confirmation_timeout_result(name)
                    self._emit({"type": "tool_result", "name": name, "result": result, "preview": result})
                    self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": result})
                    continue
                self._execute_tool(tc, name, args)

            for item in sequential_calls:
                if self._stop_requested:
                    break
                self._execute_tool(item["tc"], item["name"], item["args"])

            if len(parallel_calls) > 1 and not self._stop_requested:
                self._execute_tools_parallel(parallel_calls)
            else:
                for item in parallel_calls:
                    if self._stop_requested:
                        break
                    self._execute_tool(item["tc"], item["name"], item["args"])

            if self._stop_requested:
                self._fill_missing_tool_results(tool_calls)
                break
            # 本轮 speculative 回收（避免线程池泄漏）
            if self._speculative is not None:
                try:
                    self._speculative.cancel_all()
                except Exception:
                    pass
                self._speculative = None
            self._emit({"type": "separator"})
        else:
            reply = self._force_final_summary(user_input)
            self._finish_turn(user_input, reply)
            return reply

        reply = "[已手动停止]"
        self._finish_turn(user_input, reply)
        return reply

    def _force_final_summary(self, user_input: str) -> str:
        """达到最大迭代次数时，强制无工具调用一次 LLM，基于已有结果输出总结。

        避免因反复重试（如 SQL 绕过 ONLY_FULL_GROUP_BY）耗尽迭代后直接中止，
        导致查到数据却输出不了分析报告。总结调用失败时回退到固定提示。
        """
        self._emit({"type": "warning", "content": f"已达到最大迭代次数（{self.config.max_iterations}），正在强制输出总结..."})
        self.messages.append({
            "role": "user",
            "content": (
                "已达到工具调用次数上限，请勿再调用任何工具。"
                "请立即基于以上已获取的信息，直接输出完整的分析结论/总结报告；"
                "若信息不足，也请说明已得出哪些结论、还缺哪些数据。"
            ),
        })
        try:
            self.context.preflight_check()
            on_delta = self._make_on_delta() if self.config.stream else None
            resp = self.llm.chat(self.context.build_llm_messages(), tools=None, stream=self.config.stream, on_delta=on_delta)
            if self.config.stream:
                self._emit({"type": "stream_end"})
            msg = resp["choices"][0]["message"]
            usage = resp.get("usage") or {}
            if usage:
                self._total_tokens += usage.get("total_tokens", 0)
                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                cached_tokens = (
                    usage.get("prompt_cache_hit_tokens", 0)
                    or usage.get("cache_read_input_tokens", 0)
                    or 0
                )
                self._usage_breakdown["prompt_tokens"] += prompt_tokens
                self._usage_breakdown["completion_tokens"] += completion_tokens
                self._usage_breakdown["cached_tokens"] += cached_tokens
                self._usage_breakdown["total_tokens"] += usage.get("total_tokens", 0)
                cache_hit_ratio = round(cached_tokens / max(1, prompt_tokens), 2)
                self._emit({
                    "type": "usage",
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": usage.get("total_tokens", 0),
                    "cached_tokens": cached_tokens,
                    "cache_hit_ratio": cache_hit_ratio,
                })
            reply = (msg.get("content") or "").strip()
            if reply:
                self.messages.append({"role": "assistant", "content": reply})
                return reply
        except Exception as e:
            logging.getLogger(__name__).warning(f"强制总结调用失败: {e}")
        return "[已达到最大迭代次数，停止运行]"

    def _fill_missing_tool_results(self, tool_calls: list[dict]) -> None:
        responded_ids = set()
        for msg in reversed(self.messages):
            if msg.get("role") == "tool" and msg.get("tool_call_id"):
                responded_ids.add(msg["tool_call_id"])
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                break
        for tc in tool_calls:
            tc_id = tc.get("id", "")
            if tc_id and tc_id not in responded_ids:
                name = tc.get("function", {}).get("name", "unknown")
                self.messages.append({"role": "tool", "tool_call_id": tc_id, "name": name, "content": "[已跳过执行]"})

    def _execute_tool(self, tc: dict, name: str, args: dict) -> None:
        if self._stop_requested:
            self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": "[用户请求停止，跳过执行]"})
            return

        # ToolCache: 幂等工具查缓存（含推测性预执行结果）
        cached_result = self._tool_cache.get(name, args)
        if cached_result is None and self._speculative is not None:
            cached_result = self._speculative.get_prefetched(name, args)
        if cached_result is not None:
            preview = cached_result if len(cached_result) <= 200 else cached_result[:200] + "..."
            self._emit({"type": "tool_result", "name": name, "result": cached_result, "preview": f"[cached] {preview}"})
            self._turn_tool_calls.append({"name": name, "args": args, "result": cached_result})
            stored = self.context.truncate_tool_result(cached_result)
            self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": stored})
            return

        self._emit({"type": "tool_call", "name": name, "args": args})
        set_workspace(self.workspace)
        import time as _time
        _start = _time.perf_counter()
        # 使用 execute_ex 获取结构化错误信息，用于 TurnBoard 洞察分类
        result, tool_error = self.registry.execute_ex(name, args or {})
        _duration_ms = int((_time.perf_counter() - _start) * 1000)
        self._metrics.record_tool_call(tool_name=name, args=args, result=result, duration_ms=_duration_ms, context="")
        preview = result if len(result) <= 200 else result[:200] + "..."
        self._emit({"type": "tool_result", "name": name, "result": result, "preview": preview})
        self._turn_tool_calls.append({"name": name, "args": args, "result": result})
        stored = self.context.truncate_tool_result(result)
        self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": stored})

        # ToolCache: 缓存成功结果 / invalidate 写操作
        self._tool_cache.put(name, args, result)
        self._tool_cache.invalidate(name, args)

        # TurnBoard: 基于结构化错误判断成败（取代脆弱的 startswith("Error:") 检测）
        succeeded = tool_error is None
        if name in self._VERIFY_TOOLS and succeeded:
            path = args.get("path", "")
            if path:
                additions, deletions = self._extract_change_stats(result)
                action = "create" if name == "write_file" else "edit"
                self.board.record_file_change(path, action, additions, deletions)

        # TurnBoard: 记录工具失败洞察（搭载结构化错误类型）
        if tool_error is not None:
            self.board.record_insight(
                name,
                tool_error.error_type,
                lesson=tool_error.message[:200],
                retryable=tool_error.retryable,
            )

        self._inject_browser_screenshot(name, result)
        self._self_verify(name, args, result)

    def _inject_browser_screenshot(self, tool_name: str, result: str) -> None:
        if not tool_name.startswith("browser_") or tool_name == "browser_task":
            return
        try:
            data = json.loads(result)
        except (json.JSONDecodeError, TypeError):
            return
        screenshot_b64 = data.pop(_SCREENSHOT_MARKER, None)
        if not screenshot_b64:
            return
        for i in range(len(self.messages) - 1, -1, -1):
            if self.messages[i].get("role") == "tool":
                self.messages[i] = {**self.messages[i], "content": json.dumps(data, ensure_ascii=False)}
                break
        detail = data.get("detail", "")
        url = data.get("url", "")
        title = data.get("title", "")
        aria = data.get("aria_snapshot", "")
        _MARKERS = ("[浏览器页面状态]", "[浏览器页面视觉分析]")
        self.messages = [m for m in self.messages if not (m.get('role') == 'system' and isinstance(m.get('content'), str) and any(mk in m['content'] for mk in _MARKERS))]
        if url and self._last_browser_url and url != self._last_browser_url:
            self._emit({"type": "warning", "content": f"检测到页面跳转: {self._last_browser_url} → {url}，已截断早期历史"})
            logger.info(f"页面跳转: {self._last_browser_url} → {url}")
            system_msg = self.messages[0]
            # P9: 页面跳转的重建不能丢失 CRITICAL 优先级消息（用户约束/board_snapshot 等）。
            from .context import PRIORITY_CRITICAL as _P_CRIT, PRIORITY_NORMAL as _P_NORM
            critical_msgs = [
                m for m in self.messages[1:]
                if m.get('_priority', _P_NORM) <= _P_CRIT
            ]
            user_msgs = [m for m in self.messages if m.get('role') == 'user']
            last_user = user_msgs[-1] if user_msgs else None
            recent = self.messages[-6:] if len(self.messages) > 6 else []
            recent_tool = [m for m in recent if m.get('role') not in ('system', 'user') or m.get('tool_call_id')]
            # 拼接时以 id 去重，保持顺序：system → critical → last_user → recent_tool → page_navigate
            seen_ids: set[int] = set()
            rebuilt: list[dict] = [system_msg]
            seen_ids.add(id(system_msg))
            for m in critical_msgs:
                if id(m) in seen_ids:
                    continue
                seen_ids.add(id(m))
                rebuilt.append(m)
            if last_user is not None and id(last_user) not in seen_ids:
                seen_ids.add(id(last_user))
                rebuilt.append(last_user)
            for m in recent_tool:
                if id(m) in seen_ids:
                    continue
                seen_ids.add(id(m))
                rebuilt.append(m)
            self.messages = rebuilt
            self.messages.append({"role": "system", "content": build_page_navigate_msg(url=url, detail=detail)})
            ContextManager._fix_orphaned_tool_calls(self.messages)
            # P11: 使用消息级缓存重算，而非让 _estimate_tokens 序列化整个 list
            from .context import _estimate_msg_tokens as _emt
            self._total_tokens = sum(_emt(m) for m in self.messages)
            self._call_history.clear()
            self._token_warned = False
            # 重置 ContextManager 的 orphan 增量状态
            if hasattr(self.context, '_last_orphan_check_len'):
                self.context._last_orphan_check_len = len(self.messages)
        if url:
            self._last_browser_url = url
        if not self._browser_llm:
            self.messages.append({"role": "system", "content": browser_page_status_msg(url=url, title=title, detail=detail, aria=aria)})
            return
        analysis = self._analyze_screenshot(screenshot_b64, url, title, detail, aria)
        if analysis:
            self.messages.append({"role": "system", "content": browser_vision_analysis_msg(analysis)})
            self._emit({"type": "browser_vision", "content": analysis[:300]})

    def _analyze_screenshot(self, screenshot_b64: str, url: str, title: str, detail: str, aria: str) -> str:
        if not self._browser_llm:
            return ""
        parts = ["请分析以下浏览器页面截图，描述：", "1. 当前页面主要内容", "2. 可交互元素", "3. 页面是否加载完成", "4. 操作是否成功"]
        if url:
            parts.append(f"\n当前 URL: {url}")
        if title:
            parts.append(f"页面标题: {title}")
        if detail:
            parts.append(f"操作结果: {detail}")
        if aria:
            parts.append(f"页面无障碍结构（参考）: {aria[:1500]}")
        parts.append("\n请用简洁的中文回答。")
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "\n".join(parts)},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{screenshot_b64}", "detail": "high"}},
        ]}]
        try:
            resp = self._browser_llm.chat(messages)
            return resp.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
        except Exception as e:
            logger.warning(f"浏览器多模态 LLM 分析截图失败: {e}")
            return ""

    def _execute_tools_parallel(self, calls: list[dict]) -> None:
        self._emit({"type": "warning", "content": f"ReWOO: 并行执行 {len(calls)} 个工具调用"})
        workspace = self.workspace
        set_workspace(workspace)
        results: dict[int, str] = {}
        stopped = False

        def _run(idx: int, item: dict) -> tuple[int, str]:
            if self._stop_requested:
                return idx, "[用户请求停止]"
            set_workspace(workspace)
            return idx, self.registry.execute(item["name"], item["args"] or {})

        for item in calls:
            self._emit({"type": "tool_call", "name": item["name"], "args": item["args"]})

        # P15: 并行执行修复
        #   1. 去掉 future.result(timeout=0.1) 该不合理超时——as_completed 已保证 future 完成，
        #      多余的 0.1s 超时每次都有低概率因调度延迟抛 TimeoutError 导致结果丢失。
        #   2. 任何异常都必须回填为 Error 结果，避免下游 tool_calls/tool 配对丢失。
        # P16: 停止信号响应修复
        #   as_completed(futures) 无限阻塞直到至少一个 future 完成，
        #   若所有工具卡在慢 I/O（如网络请求），停止信号无法被检测到。
        #   改用 futures_wait(timeout=0.5) 轮询 + 停止时 cancel_futures 立即退出。
        executor = ThreadPoolExecutor(max_workers=min(4, len(calls)))
        try:
            futures = {executor.submit(_run, i, item): (i, item) for i, item in enumerate(calls)}
            pending = set(futures.keys())

            while pending:
                # 短超时轮询，确保每 0.5s 检查一次停止信号
                done, pending = futures_wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)

                # 停止信号检查：取消所有未完成的 future 并立即退出
                if self._stop_requested and not stopped:
                    stopped = True
                    for f in pending:
                        f.cancel()
                    # 不等待被取消的 future，直接处理已完成的
                    break

                for future in done:
                    idx, item = futures[future]
                    try:
                        _idx, result = future.result()
                        results[_idx] = result
                    except Exception as e:
                        logger.warning(
                            f"并行工具异常 {item.get('name')}: {type(e).__name__}: {e}"
                        )
                        results[idx] = f"Error: 并行执行异常 {type(e).__name__}: {str(e)[:200]}"
        finally:
            # wait=False: 不阻塞等待运行中的线程；cancel_futures=True: 取消排队中未启动的
            executor.shutdown(wait=False, cancel_futures=True)

        for i, item in enumerate(calls):
            tc, name, args = item["tc"], item["name"], item["args"]
            # 典型“未回填”仅在 stopped 时发生；异常情况已在上方 except 回填。
            result = results.get(i)
            if result is None:
                result = "[用户请求停止]" if stopped else f"Error: 并行执行未归位({name})"
            preview = result if len(result) <= 200 else result[:200] + "..."
            self._emit({"type": "tool_result", "name": name, "result": result, "preview": preview})
            self._turn_tool_calls.append({"name": name, "args": args, "result": result})
            # 写入 tool 消息前也执行长度截断，保持与串行路径一致
            stored = self.context.truncate_tool_result(result)
            self.messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "name": name, "content": stored})
            self._inject_browser_screenshot(name, result)
            if not stopped:
                self._self_verify(name, args, result)

    _VERIFY_TOOLS = {"write_file", "edit_file"}

    @staticmethod
    def _extract_change_stats(result: str) -> tuple[int, int]:
        """从工具返回结果中提取增删行统计。

        工具返回格式示例："已写入 120 字符 -> /path/file.py (+10/-3)"
        或："已编辑 path (+5/-2)"
        """
        import re
        m = re.search(r'\+(\d+)/-?(\d+)', result)
        if m:
            return int(m.group(1)), int(m.group(2))
        return 0, 0

    def _self_verify(self, name: str, args: dict, result: str) -> None:
        if name not in self._VERIFY_TOOLS or result.startswith("Error:"):
            return
        path = args.get("path", "")
        if not path:
            return
        try:
            if not os.path.exists(path):
                cwd = self.workspace or os.getcwd()
                hint = ""
                if not os.path.isabs(path):
                    abs_path = os.path.join(cwd, path)
                    if os.path.exists(abs_path):
                        hint = f"（提示：文件可能在工作目录 {cwd} 下，建议使用绝对路径或先 cd 到正确目录）"
                    else:
                        hint = f"（当前工作目录: {cwd}，请检查路径是否正确）"
                self._emit({"type": "warning", "content": f"Self-Verify 失败: {path} 不存在{hint}"})
                return
            if os.path.getsize(path) == 0:
                self._emit({"type": "warning", "content": f"Self-Verify 警告: {path} 为空文件"})
            if name == "edit_file":
                # 校验编辑内容：单处 new_text 或 edits 数组的最后一组
                verify_text = args.get("new_text")
                if not verify_text and isinstance(args.get("edits"), list) and args["edits"]:
                    verify_text = args["edits"][-1].get("new_text")
                if verify_text:
                    with open(path, encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                    if verify_text[:50] not in content:
                        self._emit({"type": "warning", "content": "Self-Verify 失败: 编辑内容未在文件中找到"})

        except OSError:
            pass

    def _inject_episodic_context(self, user_input: str) -> None:
        """任务开始前注入相关经验记忆与自进化建议（轻量，无 LLM 调用）。"""
        try:
            parts = []
            try:
                result = self.memory.search(user_input.strip()[:50])
                if result and "未找到" not in result and "为空" not in result:
                    parts.append(f"## 相关经验记忆\n\n{result[:500]}")
            except Exception:
                pass
            if self.config.enable_evolution:
                tool_suggestions = self._metrics.get_tool_suggestions()
                if tool_suggestions:
                    parts.append(tool_suggestions)
                profile_summary = self._profiler.get_profile_summary()
                if profile_summary:
                    parts.append(profile_summary)
            if parts:
                self.context.inject_system_once("episodic", "\n\n".join(parts))
        except Exception:
            pass

    def _inject_group_guides(self, groups: set[str]) -> None:
        """注入已激活领域工具组的使用指南（按需加载，避免全量加载浪费 token）。"""
        if not groups:
            return
        try:
            guide_text = build_group_guides(groups)
            if guide_text:
                self.context.inject_system_once("group_guides", guide_text)
        except Exception:
            pass

    def _track_usage(self, resp: dict) -> None:
        self.context.track_usage(resp)

    def _needs_confirmation(self, name: str, args: dict) -> bool:
        mode = self.config.hitl_mode
        if mode == "none":
            return False
        if mode == "all":
            return True
        if name in self.config.hitl_tools:
            return True
        if name == "run_shell":
            import re
            cmd = str(args.get("command", ""))
            _DANGEROUS = {"rm", "sudo", "chmod", "chown", "curl", "wget", "dd", "mkfs", "shutdown", "reboot", "kill"}
            for seg in re.split(r'[|;&]', cmd):
                seg = seg.strip()
                if not seg:
                    continue
                first_word = seg.split()[0] if seg.split() else ""
                first_word = first_word.rsplit('/', 1)[-1]
                if first_word in _DANGEROUS:
                    return True
        return False

    def _get_risk_reason(self, name: str, args: dict) -> str:
        if name == "run_shell":
            return f"即将执行 Shell 命令: {str(args.get('command', ''))[:120]}"
        elif name == "write_file":
            return f"即将覆盖写入文件: {args.get('path', '')}"
        elif name == "edit_file":
            return f"即将修改文件: {args.get('path', '')}"
        return f"即将执行工具: {name}"

    def _wait_for_confirmation(self, request_id: str, timeout: int = 300) -> str:
        event = threading.Event()
        self._pending_confirmation = event
        self._confirmation_result = None
        self._confirmation_request_id = request_id
        got_response = event.wait(timeout=timeout)
        self._pending_confirmation = None
        self._confirmation_request_id = ""
        if not got_response:
            return "timeout"
        return self._confirmation_result or "reject"

    def handle_confirmation(self, request_id: str, decision: str) -> None:
        if self._confirmation_request_id == request_id and self._pending_confirmation is not None:
            self._confirmation_result = decision
            self._pending_confirmation.set()

    def _finish_turn(self, user_input: str, reply: str) -> None:
        self._emit({"type": "done", "content": reply})
        # Speculative 线程池最终回收
        if self._speculative is not None:
            try:
                self._speculative.cancel_all()
            except Exception:
                pass
            self._speculative = None
        # P12: turn 级共享 pool 在 turn 结束时统一 shutdown
        pool = getattr(self, '_turn_speculative_pool', None)
        if pool is not None:
            try:
                pool.shutdown(wait=False)
            except Exception:
                pass
            self._turn_speculative_pool = None
        # TurnBoard: 记录缓存统计
        cache_stats = self._tool_cache.stats()
        if cache_stats["hits"] > 0:
            logger.info(f"ToolCache stats: {cache_stats}")
        if self.config.enable_evolution:
            self._profiler.update_from_conversation(user_input, reply, self._turn_tool_calls or [])
            self._evolver.post_conversation_reflect(
                user_input=user_input, tool_calls=self._turn_tool_calls or [], reply=reply,
            )
            tool_failures = sum(1 for tc in (self._turn_tool_calls or []) if tc.get("result", "").startswith("Error:"))
            self._metrics.record_conversation(
                user_input_len=len(user_input), total_turns=len(self._call_history),
                plan_steps=0, success=not reply.startswith("["),
                paradigm_used="codex", total_tokens=self._total_tokens,
                duration_s=time.perf_counter() - getattr(self, '_turn_start_time', time.perf_counter()),
                tool_calls_count=len(self._turn_tool_calls or []),
                tool_failures=tool_failures,
            )

    def compress_context(self) -> dict:
        return self.context.compress_context(force=False)

    def reset(self) -> None:
        if not self.messages or self.messages[0].get('role') != 'system':
            from owli_work_server.prompts import build_system_prompt, build_tools_overview
            system_content = build_system_prompt(
                self.workspace, tools_overview=build_tools_overview(),
                evolution_adaptations=self._prompt_adapter.get_adaptations() if hasattr(self, '_prompt_adapter') else "",
            )
            self.messages = [{"role": "system", "content": system_content}]
        else:
            self.messages = [self.messages[0]]
        self._call_history = []
        self._level2_skip_count = 0
        self._total_tokens = 0
        self._token_warned = False
        self._active_groups = set()

    def _make_on_delta(self):
        def cb(kind: str, text: str) -> None:
            if kind == "reasoning":
                self._emit({"type": "reasoning_delta", "content": text})
            else:
                self._emit({"type": "content_delta", "content": text})
        return cb

    def _on_speculative_tool_detected(self, index: int, tool_name: str, partial_args: str) -> None:
        """Streaming hook：工具名称/参数检测后触发推测性预执行。"""
        if self._speculative is not None:
            try:
                self._speculative.on_tool_name_detected(index, tool_name, partial_args)
            except Exception:
                pass  # 静默失败，不影响主流程
