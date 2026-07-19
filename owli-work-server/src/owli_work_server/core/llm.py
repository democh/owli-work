"""LLM 客户端：基于 OpenAI 官方 SDK 调用 DeepSeek 兼容接口。

为保持上层 Agent 主循环不受协议细节影响，本模块对外仍返回 dict 形态
（与 OpenAI 非流式响应结构一致）；流式模式下边收边触发 on_delta 回调，
最终聚合为同一形态返回。

思考模式（enable_thinking）默认关闭，通过 extra_body 透传，避免 reasoner 类
模型不支持时报错。

Opt-2: 添加指数退避重试机制，应对网络瞬时故障、限流、服务器过载。
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from openai import (
    OpenAI,
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    RateLimitError,
)

OnDelta = Callable[[str, str], None]
"""on_delta(kind, text)：kind ∈ {"content", "reasoning"}, text 为该次 delta 文本。"""

OnToolDetected = Callable[[int, str, str], None]
"""on_tool_detected(index, tool_name, partial_args)：
streaming 中工具名称完成或 arguments 更新时回调。
用于推测性预执行。"""


def _sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """剔除仅供内部使用的字段（以 _ 开头，如 _sysmark），避免透传给 API 触发 400。"""
    cleaned: list[dict[str, Any]] = []
    for m in messages:
        if any(k.startswith("_") for k in m):
            cleaned.append({k: v for k, v in m.items() if not k.startswith("_")})
        else:
            cleaned.append(m)
    return cleaned


class LLMClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        temperature: float = 0.2,
        top_p: float | None = None,
        max_tokens: int | None = None,
        enable_thinking: bool = False,
        timeout: float = 120.0,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.top_p = top_p
        self.max_tokens = max_tokens
        self.enable_thinking = enable_thinking
        self._client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)

    def _build_kwargs(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        response_format: dict[str, Any] | None,
        stop: str | list[str] | None,
        frequency_penalty: float | None,
        presence_penalty: float | None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": _sanitize_messages(messages),
            "temperature": self.temperature,
        }
        if self.top_p is not None:
            kwargs["top_p"] = self.top_p
        if self.max_tokens is not None:
            kwargs["max_tokens"] = self.max_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format
        if stop is not None:
            kwargs["stop"] = stop
        if frequency_penalty is not None:
            kwargs["frequency_penalty"] = frequency_penalty
        if presence_penalty is not None:
            kwargs["presence_penalty"] = presence_penalty
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        # 思考模式开关：DeepSeek v4 识别 extra_body.thinking.type 字段。
        # 默认 disabled；启用时不传该字段，遵从服务端默认。
        if not self.enable_thinking:
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        return kwargs

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        stream: bool = False,
        on_delta: OnDelta | None = None,
        on_tool_detected: OnToolDetected | None = None,
        response_format: dict[str, Any] | None = None,
        stop: str | list[str] | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
    ) -> dict[str, Any]:
        kwargs = self._build_kwargs(
            messages, tools, response_format, stop, frequency_penalty, presence_penalty
        )

        # Opt-2 / P23: 指数退避重试。重试条件：
        #   • 连接错误 / 限流 / 请求超时 (APITimeoutError)
        #   • 任意 5xx APIStatusError（而非仅 502/503/504）
        # 4xx 、鉴权、参数错误直接抛出，不浪费重试。
        max_retries = 3
        retry_transient: tuple[type[Exception], ...] = (
            APIConnectionError,
            RateLimitError,
            APITimeoutError,
        )
        for attempt in range(max_retries + 1):
            try:
                if not stream:
                    resp = self._client.chat.completions.create(**kwargs)
                    return resp.model_dump()

                # 流式：开启 SSE 并请求末尾返回 usage
                kwargs["stream"] = True
                kwargs["stream_options"] = {"include_usage": True}
                return self._chat_stream(kwargs, on_delta, on_tool_detected)
            except retry_transient as e:
                if attempt >= max_retries:
                    raise
                delay = min(2 ** attempt, 8)  # 1s, 2s, 4s
                logging.getLogger(__name__).warning(
                    f"LLM 调用失败 ({type(e).__name__})，{delay}s 后重试 ({attempt+1}/{max_retries})"
                )
                time.sleep(delay)
            except APIStatusError as e:
                # P23: 所有 5xx 都认为可重试的服务器端瞬时故障
                status = getattr(e, "status_code", 0) or 0
                if 500 <= status < 600 and attempt < max_retries:
                    delay = min(2 ** attempt, 8)
                    logging.getLogger(__name__).warning(
                        f"LLM 服务异常 ({status})，{delay}s 后重试 ({attempt+1}/{max_retries})"
                    )
                    time.sleep(delay)
                else:
                    raise

    def _chat_stream(
        self,
        kwargs: dict[str, Any],
        on_delta: OnDelta | None,
        on_tool_detected: OnToolDetected | None = None,
    ) -> dict[str, Any]:
        accumulated_content: list[str] = []
        accumulated_reasoning: list[str] = []
        tool_calls_by_index: dict[int, dict[str, Any]] = {}
        # Sprint 3: 跟踪哪些 tool_call index 已触发过 on_tool_detected
        _tool_name_notified: set[int] = set()
        finish_reason: str | None = None
        usage: dict[str, Any] | None = None

        stream = self._client.chat.completions.create(**kwargs)
        for chunk in stream:
            chunk_dict = chunk.model_dump()

            # usage 通常在最后一个 chunk 出现，且 choices 可能为空
            if chunk_dict.get("usage"):
                usage = chunk_dict["usage"]

            choices = chunk_dict.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            delta = choice.get("delta") or {}

            content_piece = delta.get("content")
            if content_piece:
                accumulated_content.append(content_piece)
                if on_delta:
                    on_delta("content", content_piece)

            reasoning_piece = delta.get("reasoning_content")
            if reasoning_piece:
                accumulated_reasoning.append(reasoning_piece)
                if on_delta:
                    on_delta("reasoning", reasoning_piece)

            # tool_calls 按 index 累积合并
            for tc_delta in delta.get("tool_calls") or []:
                idx = tc_delta.get("index", 0)
                tc = tool_calls_by_index.setdefault(
                    idx,
                    {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if tc_delta.get("id"):
                    tc["id"] = tc_delta["id"]
                if tc_delta.get("type"):
                    tc["type"] = tc_delta["type"]
                fn = tc_delta.get("function") or {}
                if fn.get("name"):
                    tc["function"]["name"] += fn["name"]
                if fn.get("arguments"):
                    tc["function"]["arguments"] += fn["arguments"]

                # Sprint 3: 推测性预执行 hook
                # 工具名完整后通知（名称不再增长时触发），之后每次 args 更新也通知
                if on_tool_detected and tc["function"]["name"]:
                    if idx not in _tool_name_notified:
                        # 名称首次完整出现
                        _tool_name_notified.add(idx)
                        on_tool_detected(
                            idx,
                            tc["function"]["name"],
                            tc["function"]["arguments"],
                        )
                    elif fn.get("arguments"):
                        # arguments 更新，可能可以提取关键参数了
                        on_tool_detected(
                            idx,
                            tc["function"]["name"],
                            tc["function"]["arguments"],
                        )

            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]

        # 装配为与非流式一致的响应结构
        message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(accumulated_content) or None,
        }
        if accumulated_reasoning:
            message["reasoning_content"] = "".join(accumulated_reasoning)
        if tool_calls_by_index:
            message["tool_calls"] = [
                tool_calls_by_index[i] for i in sorted(tool_calls_by_index)
            ]

        return {
            "choices": [{"message": message, "finish_reason": finish_reason}],
            "usage": usage,
        }

    def close(self) -> None:
        self._client.close()