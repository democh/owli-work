"""Channel 模块：对接飞书/钉钉机器人。

通过 WebSocket 长连接对接 IM 平台机器人，无需公网 IP。
渠道连接与 FastAPI Web 服务并行运行，由 CLI 统一管理生命周期。

使用方式：
    from .channel import ChannelManager
    ch_mgr = ChannelManager(config)
    names = ch_mgr.init_channels()
    if names:
        ch_mgr.start()
    # ... 运行 Web 服务 ...
    ch_mgr.stop()
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from ..config import Config
from .base import (
    BaseChannel, IncomingMessage, UserInfo,
    _detect_file_paths, _is_image_file, _has_markdown,
)
from .session import SessionManager

logger = logging.getLogger("owli_work.channel")

# 诊断日志：写入独立文件，确保终端输出不可见时也能追踪
_diag_handler = logging.FileHandler("/tmp/owli-work-channel.log", encoding="utf-8")
_diag_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S",
))
logger.addHandler(_diag_handler)

# 去重缓存保留时间（秒）
_DEDUP_TTL = 300
# 清理循环间隔（秒）
_CLEANUP_INTERVAL = 300


class ChannelManager:
    """管理所有渠道的启动、消息路由和清理。

    职责：
    - 根据 Config 初始化已配置的渠道
    - 在后台线程中启动各渠道的 WebSocket 连接
    - 消息回调：路由到对应渠道 → 获取/创建 Agent → 执行 → 回复
    - 消息去重：基于 message_id 幂等处理
    - 定期清理过期会话
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        ttl = getattr(config, "channel_session_ttl", 1800)
        self.session_mgr = SessionManager(config, ttl=ttl)
        self._channels: list[BaseChannel] = []
        self._threads: list[threading.Thread] = []
        self._cleanup_thread: threading.Thread | None = None
        self._stop_flag = threading.Event()

        # 消息去重：message_id → 接收时间戳
        self._seen_messages: dict[str, float] = {}
        self._dedup_lock = threading.Lock()

    def init_channels(self) -> list[str]:
        """根据 Config 初始化已配置的渠道，返回渠道名称列表。"""
        names: list[str] = []

        # 飞书
        feishu_id = getattr(self.config, "feishu_app_id", None)
        feishu_secret = getattr(self.config, "feishu_app_secret", None)
        if feishu_id and feishu_secret:
            try:
                from .feishu import FeishuChannel
                self._channels.append(FeishuChannel(feishu_id, feishu_secret))
                names.append("feishu")
                logger.info("已初始化飞书渠道")
            except ImportError:
                logger.warning("飞书渠道初始化失败：未安装 lark-oapi，请运行: uv pip install owli-work[channel]")
            except Exception as e:
                logger.error(f"飞书渠道初始化失败: {e}")

        # 钉钉
        dingtalk_key = getattr(self.config, "dingtalk_app_key", None)
        dingtalk_secret = getattr(self.config, "dingtalk_app_secret", None)
        if dingtalk_key and dingtalk_secret:
            try:
                from .dingtalk import DingTalkChannel
                self._channels.append(DingTalkChannel(dingtalk_key, dingtalk_secret))
                names.append("dingtalk")
                logger.info("已初始化钉钉渠道")
            except ImportError:
                logger.warning("钉钉渠道初始化失败：未安装 dingtalk-stream，请运行: uv pip install owli-work[channel]")
            except Exception as e:
                logger.error(f"钉钉渠道初始化失败: {e}")

        return names

    def start(self) -> None:
        """在后台线程中启动所有渠道的 WebSocket 连接。"""
        if not self._channels:
            logger.info("无渠道需要启动")
            return

        for ch in self._channels:
            t = threading.Thread(
                target=self._run_channel,
                args=(ch,),
                name=f"channel-{ch.name}",
                daemon=True,
            )
            t.start()
            self._threads.append(t)

        # 启动定期清理线程
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop,
            name="channel-cleanup",
            daemon=True,
        )
        self._cleanup_thread.start()

        logger.info(f"已启动 {len(self._channels)} 个渠道: {[ch.name for ch in self._channels]}")

    def _run_channel(self, ch: BaseChannel) -> None:
        """运行单个渠道的 start()，捕获异常防止线程静默退出。"""
        try:
            ch.start(self._on_message)
        except Exception as e:
            logger.error(f"渠道 {ch.name} 运行异常退出: {e}", exc_info=True)

    def _on_message(self, msg: IncomingMessage) -> None:
        """消息回调：执行 Agent → 发送最终结果。

        不发送过程信息（工具调用、推理等），
        仅发送最终回复。Agent 实例按 channel:user_id 缓存，保持对话上下文。
        """
        # 消息去重
        if msg.message_id and self._is_duplicate(msg.message_id):
            logger.debug(f"跳过重复消息: {msg.channel}:{msg.message_id}")
            return

        session_key = f"{msg.channel}:{msg.user_id}"
        agent = None

        # 记录用户身份信息
        if msg.user_info:
            ui = msg.user_info
            logger.info(
                f"渠道用户身份 [{msg.channel}]: {ui.to_dict()}"
            )
        else:
            logger.info(f"渠道消息到达: {session_key} (内容: {msg.content[:50]}...)")

        ch = self._find_channel(msg.channel)

        # 执行 Agent（在新事件循环中运行，避免 asyncio 线程上下文问题）
        try:
            logger.info(f"[{session_key}] 准备执行 Agent...")
            channel_user = ""
            if msg.user_info:
                channel_user = msg.user_info.name or msg.user_info.user_id or ""
            # 统一会话映射：渠道对话落盘到与 Web 共享的 SessionStore，前端可见
            sid = self.session_mgr.get_or_create_session_id(
                session_key, source=msg.channel, channel_user=channel_user
            )
            agent = self.session_mgr.get_or_create(session_key, msg.user_info)
            reply = self._run_agent(agent, msg.content, session_key, sid)
            logger.info(f"[{session_key}] Agent 执行完成，回复长度={len(reply) if reply else 0}")
        except Exception as e:
            logger.error(f"Agent 执行失败 ({session_key}): {e}", exc_info=True)
            reply = f"抱歉，处理消息时出错: {e}"

        if not reply:
            reply = "(处理完成，无输出内容)"

        # 智能发送：检测文件路径 + Markdown 格式
        if ch:
            try:
                logger.info(f"[{msg.channel}] 准备发送回复...")
                self._smart_send(ch, msg, reply, agent)
                logger.info(f"[{msg.channel}] 回复已发送")
            except Exception as e:
                logger.error(f"发送回复失败 ({ch.name}): {e}", exc_info=True)
        else:
            logger.warning(f"未找到渠道 {msg.channel} 的实例，无法发送回复")

    def _run_agent(self, agent: Any, user_input: str, session_key: str, sid: str) -> str:
        """在新的事件循环中执行 agent.run()，并把该轮对话落盘到统一 SessionStore。

        asyncio.to_thread() 创建的线程没有事件循环，而 Agent 内部可能使用 asyncio
        （如 httpx 异步请求），因此需要显式创建事件循环。

        - 执行前：落盘 user turn + 开启组装器 + set_current(sid)（使工具事件按 sid 路由）
        - 执行后：assistant turns 落盘 + 保存 LLM 上下文 + 回传 turn_complete
        """
        import asyncio

        from ..core import session_context

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.session_mgr.begin_turn(session_key, sid, user_input)
        token = session_context.set_current(sid)
        reply = ""
        try:
            reply = agent.run(user_input)
            return reply
        finally:
            session_context.reset_current(token)
            self.session_mgr.finalize_turn(session_key, sid, reply, agent)
            loop.close()

    def _smart_send(
        self, ch: BaseChannel, msg: IncomingMessage, reply: str, agent: Any = None
    ) -> None:
        """智能发送：先发文件/图片，再发文本（自动检测 Markdown）。

        文件来源按优先级去重合并：
        1. 本轮 share_file 工具调用（Agent 显式分享意图，最可靠）
        2. 回复文本中出现的本地文件路径（兜底）
        """
        # 1. 收集并发送文件/图片
        file_paths = self._collect_send_files(reply, agent)
        if file_paths:
            logger.info(f"检测到待发送文件: {file_paths}")
        for fp in file_paths:
            try:
                if _is_image_file(fp):
                    ch.send_image(msg, fp)
                else:
                    ch.send_file(msg, fp)
            except Exception as e:
                logger.warning(f"发送文件失败 ({fp}): {e}")

        # 2. 发送文本（Markdown 或纯文本）
        is_md = _has_markdown(reply)
        logger.info(f"_smart_send: is_markdown={is_md}, reply_preview={reply[:100]!r}")
        if is_md:
            ch.send_markdown(msg, "", reply)
        else:
            ch.send_reply(msg, reply)

    def _collect_send_files(self, reply: str, agent: Any = None) -> list[str]:
        """汇总本轮需主动推送给渠道用户的文件（绝对路径，去重保序，仅含真实存在的文件）。

        share_file 工具调用是 Agent 的显式分享意图（最可靠来源）；
        Agent 仅在回复中提到文件名而不带路径时，文本路径检测会失效，
        因此以 share_file 工具调用为主、回复文本路径为辅。
        """
        workspace = os.path.normpath(os.getenv("WORKSPACE_DIR") or os.getcwd())
        ordered: list[str] = []
        seen: set[str] = set()

        def _add(raw: str | None) -> None:
            if not raw:
                return
            cand = os.path.expanduser(raw)
            if not os.path.isabs(cand):
                cand = os.path.join(workspace, cand)
            cand = os.path.abspath(cand)
            if cand not in seen and os.path.isfile(cand):
                seen.add(cand)
                ordered.append(cand)

        # 1. 本轮 share_file 工具调用（显式分享意图）
        for tc in (getattr(agent, "_turn_tool_calls", None) or []):
            if tc.get("name") == "share_file":
                _add((tc.get("args") or {}).get("path"))

        # 2. 回复文本中出现的本地文件路径（兜底）
        for p in _detect_file_paths(reply):
            _add(p)

        return ordered

    def _find_channel(self, name: str) -> BaseChannel | None:
        """按名称查找渠道实例。"""
        for ch in self._channels:
            if ch.name == name:
                return ch
        return None

    def _is_duplicate(self, message_id: str) -> bool:
        """检查消息是否已处理过，并清理过期记录。"""
        now = time.time()
        with self._dedup_lock:
            # 清理过期记录
            expired = [k for k, t in self._seen_messages.items() if now - t > _DEDUP_TTL]
            for k in expired:
                del self._seen_messages[k]

            if message_id in self._seen_messages:
                return True
            self._seen_messages[message_id] = now
            return False

    def _cleanup_loop(self) -> None:
        """定期清理过期会话的守护线程。"""
        while not self._stop_flag.wait(timeout=_CLEANUP_INTERVAL):
            try:
                cleaned = self.session_mgr.cleanup()
                if cleaned:
                    logger.info(f"渠道会话清理: 回收 {cleaned} 个过期会话")
            except Exception as e:
                logger.error(f"渠道会话清理失败: {e}", exc_info=True)

    def stop(self) -> None:
        """停止所有渠道连接，关闭所有 Agent。"""
        self._stop_flag.set()

        for ch in self._channels:
            try:
                ch.stop()
            except Exception as e:
                logger.warning(f"停止渠道 {ch.name} 时出错: {e}")

        self.session_mgr.close_all()
        logger.info("所有渠道已停止")

    @property
    def channel_names(self) -> list[str]:
        """已配置的渠道名称列表。"""
        return [ch.name for ch in self._channels]


__all__ = [
    "ChannelManager",
    "BaseChannel",
    "IncomingMessage",
    "UserInfo",
    "SessionManager",
]
