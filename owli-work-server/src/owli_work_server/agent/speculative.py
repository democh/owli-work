"""推测性预执行：Streaming 中检测到只读工具名后立即预热执行。

在 LLM streaming 生成 tool_call 过程中，当 function.name 完整出现
且属于安全只读工具集时，立即异步提交预执行。后续 _execute_tool 先查
预执行结果，命中则跳过真实执行，减少整体响应延迟。

设计约束：
- 仅 streaming 模式生效
- 仅在 arguments 达到 balanced JSON（大括号闭合）时触发，避免解析到半成品参数
- 字符增量阈值节流，避免每 delta chunk 重复解析
- 预执行超时 3s，超时静默放弃
- 预执行结果通过 ToolCache 统一管理
- miss 时无副作用（只读工具），zero-cost fallback
- Agent 应在 turn 结束时调用 cancel_all()，避免线程池泄漏
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, Future
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from ..tool.cache import ToolCache

logger = logging.getLogger(__name__)

# 可安全预执行的只读工具（幂等、参数结构简单）
SAFE_PREFETCH_TOOLS: set[str] = {
    "read_file",
    "list_dir",
    "glob",
    "grep",
}

# 各工具的关键参数名（必须在 partial_args 中可解析才启动预执行）
_KEY_ARGS: dict[str, str] = {
    "read_file": "path",
    "list_dir": "path",
    "glob": "pattern",
    "grep": "pattern",
}

# 预执行超时（秒）
_PREFETCH_TIMEOUT: float = 3.0
# 节流阈值：args 长度增量 ≥ 该值才再次尝试解析
_MIN_ARG_DELTA: int = 8


class SpeculativeExecutor:
    """推测性预执行：streaming 中检测到工具名后立即预读。

    生命周期与单次 LLM streaming 调用绑定：
    - 在 Agent.run 每轮 iteration 创建
    - streaming 结束后在 _execute_tool 中消费
    - iteration/turn 结束时必须调用 cancel_all() 释放线程池

    P12: 支持外部传入共享线程池 (turn 级生命周期)。当使用外部 pool 时，
    cancel_all() 仅取消本实例提交的 futures，不会 shutdown 外部池。
    """

    def __init__(
        self,
        cache: "ToolCache",
        executor_fn: Callable[[str, dict], str],
        pool: ThreadPoolExecutor | None = None,
    ) -> None:
        self._cache = cache
        self._executor_fn = executor_fn
        if pool is not None:
            # P12: 使用外部共享 pool（本实例不拥有其生命周期）
            self._pool = pool
            self._owns_pool = False
        else:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="speculative")
            self._owns_pool = True
        self._futures: dict[str, Future] = {}
        self._submitted_keys: set[str] = set()
        # 每个 tool_call index 上次尝试解析时 partial_args 的长度
        self._last_parsed_len: dict[int, int] = {}
        self._closed: bool = False

    def on_tool_name_detected(self, index: int, tool_name: str, partial_args: str) -> None:
        """Streaming 中检测到完整工具名或 arguments 更新时调用。

        触发条件：
        1. tool_name 在 SAFE_PREFETCH_TOOLS 中
        2. partial_args 长度增长 ≥ _MIN_ARG_DELTA（节流）
        3. partial_args 大括号 balanced 或键值对已闭合（避免解析半成品）
        """
        if self._closed or tool_name not in SAFE_PREFETCH_TOOLS:
            return

        # 节流：字符增量不足直接跳过
        last_len = self._last_parsed_len.get(index, 0)
        if len(partial_args) - last_len < _MIN_ARG_DELTA and last_len > 0:
            return

        key_arg = _KEY_ARGS.get(tool_name)

        # 无参数工具（如 get_project_structure）：直接提交
        if key_arg == "":
            args: dict = {}
        else:
            if not key_arg:
                return
            args_parsed = self._try_parse_key_arg(partial_args, key_arg)
            if args_parsed is None:
                # 记录长度避免同一 partial_args 反复尝试
                self._last_parsed_len[index] = len(partial_args)
                return
            args = args_parsed

        # 构造缓存 key 去重
        cache_key = f"{tool_name}:{json.dumps(args, sort_keys=True)}"
        if cache_key in self._submitted_keys:
            self._last_parsed_len[index] = len(partial_args)
            return
        # 已有缓存则无需预执行
        if self._cache.get(tool_name, args) is not None:
            self._submitted_keys.add(cache_key)
            self._last_parsed_len[index] = len(partial_args)
            return

        self._submitted_keys.add(cache_key)
        self._last_parsed_len[index] = len(partial_args)
        logger.debug(f"Speculative prefetch: {tool_name}({args})")

        try:
            future = self._pool.submit(self._safe_execute, tool_name, args)
            self._futures[cache_key] = future
        except RuntimeError:
            # pool 已关闭
            pass

    def get_prefetched(self, tool_name: str, args: dict) -> str | None:
        """获取预执行结果（如果有）。

        优先从 ToolCache 查询（预执行成功会写入 cache），
        其次等待尚未完成的 future（最多等 _PREFETCH_TIMEOUT）。
        """
        cached = self._cache.get(tool_name, args)
        if cached is not None:
            return cached

        cache_key = f"{tool_name}:{json.dumps(args, sort_keys=True)}"
        future = self._futures.get(cache_key)
        if future is None:
            return None

        try:
            return future.result(timeout=_PREFETCH_TIMEOUT)
        except Exception:
            return None

    def cancel_all(self) -> None:
        """取消所有未完成的预执行任务并关闭线程池（生命周期结束时调用）。

        P12: 若使用外部共享 pool，仅取消本实例的 futures，不关闭 pool。
        """
        if self._closed:
            return
        self._closed = True
        for future in self._futures.values():
            future.cancel()
        if self._owns_pool:
            self._pool.shutdown(wait=False)
        self._futures.clear()
        self._submitted_keys.clear()
        self._last_parsed_len.clear()

    def _safe_execute(self, tool_name: str, args: dict) -> str | None:
        """安全执行工具并写入缓存。异常时返回 None。"""
        try:
            result = self._executor_fn(tool_name, args)
            # 仅缓存成功结果
            if result and not result.startswith("Error"):
                self._cache.put(tool_name, args, result)
            return result
        except Exception as e:
            logger.debug(f"Speculative execution failed for {tool_name}: {e}")
            return None

    @staticmethod
    def _is_balanced_json(s: str) -> bool:
        """检测字符串是否为 balanced JSON（考虑字符串内的括号和转义）。"""
        depth = 0
        in_str = False
        escape = False
        for ch in s:
            if escape:
                escape = False
                continue
            if ch == "\\" and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    return False
        return depth == 0

    @classmethod
    def _try_parse_key_arg(cls, partial_args: str, key: str) -> dict | None:
        """尝试从可能不完整的 JSON 中提取关键参数。

        策略（仅当能高置信提取 key 值时才返回）：
        1. 完整 balanced JSON：直接 json.loads
        2. 字符串值已闭合的正则匹配（"key": "value" 后跟 , 或 }）
        3. 其他情况一律返回 None（保守，宁可 miss）
        """
        if not partial_args or not partial_args.strip():
            return None

        # 策略 1：balanced JSON 直接解析
        if cls._is_balanced_json(partial_args):
            try:
                data = json.loads(partial_args)
                if isinstance(data, dict) and key in data:
                    val = data[key]
                    if isinstance(val, (str, int, float, bool)):
                        return {key: val}
            except (json.JSONDecodeError, TypeError):
                pass

        # 策略 2：正则匹配已闭合的 key-value（值后跟 , 或 } 才算闭合）
        import re
        pattern = rf'"{re.escape(key)}"\s*:\s*"((?:[^"\\]|\\.)*)"\s*[,}}]'
        match = re.search(pattern, partial_args)
        if match:
            val = match.group(1).encode().decode("unicode_escape", errors="ignore")
            return {key: val}

        return None
