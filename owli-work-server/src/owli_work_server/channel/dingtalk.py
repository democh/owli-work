"""钉钉 Stream 渠道实现。

通过 dingtalk-stream SDK 建立 WebSocket 连接，接收机器人消息推送。
无需公网 IP，SDK 内部自动维持心跳和重连。

核心难点：钉钉 SDK 基于 asyncio，事件回调 process() 是 async 方法。
- start() 在 daemon 线程中调用 start_forever()，SDK 创建自己的事件循环
- process() 内用 asyncio.to_thread() 包装 agent.run()，避免阻塞事件循环
- send_reply() 从其他线程调用，用 run_coroutine_threadsafe() 调度 async reply

依赖：dingtalk-stream（钉钉官方 Stream SDK）
安装：uv pip install owli-work[channel]
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Any, Callable

from .base import BaseChannel, IncomingMessage, UserInfo, _MAX_REPLY_CHUNK, _split_text

logger = logging.getLogger("owli_work.channel.dingtalk")


class _DingTalkHandler:
    """钉钉消息处理器。

    使用鸭子类型而非继承，避免在 SDK 未安装时导入失败。
    提供 pre_start() 以满足 SDK CallbackHandler 协议。
    """

    TOPIC = "/v1.0/im/bot/messages/get"

    def __init__(self, channel: "DingTalkChannel") -> None:
        self._channel = channel
        self.dingtalk_client = None  # SDK 注入
        self.logger = logger  # SDK 可能期望此属性

    def pre_start(self) -> None:
        """SDK 调用的生命周期钩子，无需实现。"""
        return

    async def raw_process(self, callback_message: Any) -> Any:
        """SDK 调用的入口：将 CallbackMessage 转为 ChatbotMessage 后处理。

        SDK 的 DingTalkStreamClient 调用 handler.raw_process(msg)，
        传入的是 CallbackMessage（数据在 .data 字典里）。
        需要用 ChatbotMessage.from_dict() 转换后才能访问 .text、.sender_staff_id 等属性。
        """
        try:
            from dingtalk_stream import AckMessage, ChatbotMessage
            from dingtalk_stream.frames import Headers
        except ImportError:
            return await self.process(callback_message)

        # CallbackMessage → ChatbotMessage 转换
        msg_data = getattr(callback_message, "data", None) or {}
        chatbot_msg = ChatbotMessage.from_dict(msg_data)

        # 保留 callback headers 中的 message_id
        cb_headers = getattr(callback_message, "headers", None)
        if cb_headers:
            chatbot_msg._callback_message_id = getattr(cb_headers, "message_id", "")

        code, message = await self.process(chatbot_msg)

        ack_message = AckMessage()
        ack_message.code = code
        ack_message.headers.message_id = getattr(cb_headers, "message_id", "")
        ack_message.headers.content_type = Headers.CONTENT_TYPE_APPLICATION_JSON
        ack_message.data = {"response": message}
        return ack_message

    async def process(self, msg: Any) -> tuple:
        """处理钉钉机器人消息（async 回调）。

        接收 ChatbotMessage 对象，包含 .text.content、.sender_staff_id、
        .session_webhook 等属性。
        使用 asyncio.to_thread() 将同步的 on_message 调用推到线程池，
        避免阻塞 asyncio 事件循环导致 WebSocket 心跳超时。
        """
        try:
            # 捕获当前运行的事件循环，供 send_reply 跨线程使用
            self._channel._loop = asyncio.get_running_loop()

            # 提取消息文本
            text = ""
            if hasattr(msg, "text") and msg.text:
                raw_content = getattr(msg.text, "content", "")
                text = raw_content.strip() if raw_content else ""

            if not text:
                logger.debug("钉钉渠道：消息内容为空，跳过")
                return self._ack_ok()

            # 提取发送者完整身份信息（ChatbotMessage 属性）
            staff_id = getattr(msg, "sender_staff_id", "") or ""
            sender_id = getattr(msg, "sender_id", "") or ""
            conversation_id = getattr(msg, "conversation_id", "") or ""
            sender_nick = getattr(msg, "sender_nick", "") or ""
            chatbot_user_id = getattr(msg, "chatbot_user_id", "") or ""
            msg_id = getattr(msg, "message_id", "") or ""
            session_webhook = getattr(msg, "session_webhook", "") or ""
            conversation_type = getattr(msg, "conversation_type", "") or ""

            # 主标识：优先 staff_id，回退 sender_id
            user_id = staff_id or sender_id
            if not user_id:
                logger.warning("钉钉渠道：无法提取发送者 ID")
                return self._ack_ok()

            user_info = UserInfo(
                user_id=user_id,
                name=sender_nick,
                staff_id=staff_id,
                sender_id=sender_id,
                conversation_id=conversation_id,
            )
            if chatbot_user_id:
                user_info.extra["chatbot_user_id"] = chatbot_user_id
            if conversation_type:
                user_info.extra["conversation_type"] = conversation_type

            logger.info(
                f"钉钉用户身份: staff_id={staff_id}, sender_id={sender_id}, "
                f"nick={sender_nick}, conversation_id={conversation_id}, "
                f"session_webhook={'有' if session_webhook else '无'}"
            )

            incoming = IncomingMessage(
                channel="dingtalk",
                user_id=user_id,
                content=text,
                raw={"chatbot_message": msg},
                message_id=msg_id,
                user_info=user_info,
            )

            if self._channel._on_message:
                # 关键：用 to_thread 包装，不阻塞事件循环
                await asyncio.to_thread(self._channel._on_message, incoming)

        except Exception as e:
            logger.error(f"钉钉渠道：处理消息失败: {e}", exc_info=True)

        return self._ack_ok()

    @staticmethod
    def _ack_ok() -> tuple:
        """返回 ACK OK 响应。"""
        try:
            from dingtalk_stream import AckMessage
            return AckMessage.STATUS_OK, "OK"
        except ImportError:
            return "OK", "OK"


class DingTalkChannel(BaseChannel):
    """钉钉 Stream 渠道。

    使用 dingtalk-stream SDK 的 Stream 模式：
    - 自动维持心跳和重连
    - 事件回调在 asyncio 事件循环中执行
    - agent.run() 通过 to_thread 推到线程池，不阻塞 WS 心跳
    """

    name = "dingtalk"

    def __init__(self, app_key: str, app_secret: str) -> None:
        self._app_key = app_key
        self._app_secret = app_secret
        self._client = None  # DingTalkStreamClient 实例
        self._handler = None  # 消息处理器实例
        self._on_message: Callable[[IncomingMessage], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_flag = threading.Event()

    def start(self, on_message: Callable[[IncomingMessage], None]) -> None:
        """通过 dingtalk-stream SDK 建立 Stream 连接。

        阻塞运行。SDK 的 start_forever() 内部创建 asyncio 事件循环，
        事件循环引用在 handler.process() 中捕获。
        """
        import dingtalk_stream

        self._on_message = on_message

        credential = dingtalk_stream.Credential(self._app_key, self._app_secret)
        self._client = dingtalk_stream.DingTalkStreamClient(credential)

        # 创建并注册消息处理器
        self._handler = _DingTalkHandler(self)
        self._client.register_callback_handler(
            _DingTalkHandler.TOPIC,
            self._handler,
        )

        logger.info("钉钉渠道：正在建立 Stream 连接...")

        # start_forever() 阻塞运行，SDK 内部管理事件循环和重连
        while not self._stop_flag.is_set():
            try:
                self._client.start_forever()
            except Exception as e:
                if self._stop_flag.is_set():
                    break
                logger.warning(f"钉钉 Stream 连接异常，5 秒后重连: {e}")
                self._stop_flag.wait(timeout=5)

        logger.info("钉钉渠道：连接已断开")

    def _get_msg(self, message: IncomingMessage) -> Any | None:
        """从 IncomingMessage 提取 ChatbotMessage。"""
        msg = message.raw.get("chatbot_message") if message.raw else None
        if msg is None:
            logger.error("钉钉渠道：缺少 ChatbotMessage 对象")
        return msg

    def send_reply(self, message: IncomingMessage, reply: str) -> None:
        """通过 session_webhook 同步发送文本回复。

        ChatbotMessage.session_webhook 是钉钉提供的临时回复端点，
        用 requests.post() 直接发送，无需 asyncio 事件循环。
        """
        msg = self._get_msg(message)
        if msg is None:
            logger.error("钉钉渠道：send_reply 失败 - 缺少 ChatbotMessage")
            return

        webhook = getattr(msg, "session_webhook", "") or ""
        staff_id = getattr(msg, "sender_staff_id", "") or ""
        if not webhook:
            logger.error("钉钉渠道：send_reply 失败 - 缺少 session_webhook")
            return

        logger.info(f"钉钉渠道：send_reply 开始, webhook={webhook[:40]}..., 回复长度={len(reply)}")
        chunks = _split_text(reply, _MAX_REPLY_CHUNK) if len(reply) > _MAX_REPLY_CHUNK else [reply]
        total = len(chunks)

        for i, chunk in enumerate(chunks):
            prefix = f"[{i + 1}/{total}] " if total > 1 else ""
            text = prefix + chunk
            payload = {
                "msgtype": "text",
                "text": {"content": text},
            }
            if staff_id:
                payload["at"] = {"atUserIds": [staff_id]}
            try:
                import requests
                resp = requests.post(
                    webhook,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(payload),
                    timeout=10,
                )
                resp.raise_for_status()
                resp_data = resp.json()
                if resp_data.get("errcode", 0) != 0:
                    logger.error(f"钉钉渠道：send_reply API错误: errcode={resp_data.get('errcode')}, errmsg={resp_data.get('errmsg')}")
                else:
                    logger.info(f"钉钉渠道：send_reply 第{i+1}/{total}段发送成功")
            except Exception as e:
                logger.error(f"钉钉渠道：send_reply 失败: {e}", exc_info=True)
                break

    def stop(self) -> None:
        """断开钉钉 Stream 连接。"""
        self._stop_flag.set()
        # dingtalk-stream SDK 没有显式的 stop 方法，
        # 设置 stop_flag 后下次重连循环会退出
        logger.info("钉钉渠道：正在断开连接...")

    # ── 富媒体发送 ──

    def send_markdown(self, message: IncomingMessage, title: str, content: str) -> None:
        """通过钉钉 session_webhook 发送 Markdown 消息。"""
        msg = self._get_msg(message)
        if msg is None:
            logger.error("钉钉渠道：send_markdown 失败 - 缺少 ChatbotMessage")
            return

        webhook = getattr(msg, "session_webhook", "") or ""
        staff_id = getattr(msg, "sender_staff_id", "") or ""
        if not webhook:
            logger.error("钉钉渠道：send_markdown 失败 - 缺少 session_webhook")
            return

        logger.info(f"钉钉渠道：send_markdown 开始, webhook={webhook[:40]}..., 内容长度={len(content)}")
        chunks = _split_text(content, _MAX_REPLY_CHUNK) if len(content) > _MAX_REPLY_CHUNK else [content]
        total = len(chunks)

        # 钉钉 markdown 消息的 title 是必填字段，不能为空
        effective_title = title if title else "Agent 回复"

        for i, chunk in enumerate(chunks):
            prefix = f"[{i + 1}/{total}] " if total > 1 else ""
            payload = {
                "msgtype": "markdown",
                "markdown": {"title": f"{prefix}{effective_title}", "text": chunk},
            }
            if staff_id:
                payload["at"] = {"atUserIds": [staff_id]}
            try:
                import requests
                resp = requests.post(
                    webhook,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(payload),
                    timeout=10,
                )
                resp.raise_for_status()
                resp_data = resp.json()
                if resp_data.get("errcode", 0) != 0:
                    logger.error(f"钉钉渠道：send_markdown API错误: errcode={resp_data.get('errcode')}, errmsg={resp_data.get('errmsg')}")
                else:
                    logger.info(f"钉钉渠道：send_markdown 第{i+1}/{total}段发送成功")
            except Exception as e:
                logger.error(f"钉钉渠道：发送Markdown失败: {e}", exc_info=True)
                break

    def send_image(self, message: IncomingMessage, image_path: str) -> None:
        """上传图片到钉钉并发送。"""
        full_path = os.path.expanduser(image_path)
        if not os.path.isfile(full_path):
            logger.warning(f"钉钉渠道：图片不存在: {full_path}")
            return

        msg = self._get_msg(message)
        if msg is None:
            return
        webhook = getattr(msg, "session_webhook", "") or ""
        staff_id = getattr(msg, "sender_staff_id", "") or ""
        if not webhook:
            logger.error("钉钉渠道：缺少 session_webhook")
            return

        try:
            access_token = self._get_access_token()
            if not access_token:
                logger.error("钉钉渠道：发送图片失败 - 无法获取 access_token")
                return

            import requests
            url = f"https://api.dingtalk.com/v1.0/robot/messageFiles/upload?access_token={access_token}"
            with open(full_path, "rb") as f:
                resp = requests.post(url, data={"robotCode": self._app_key}, files={"file": f}, timeout=30)
            upload_result = resp.json()
            download_code = upload_result.get("downloadCode", "")
            if not download_code:
                logger.error(f"钉钉渠道：上传图片失败 status={resp.status_code} resp={upload_result}")
                return
            logger.info(f"钉钉渠道：图片上传成功 downloadCode={download_code}")

            payload = {"msgtype": "image", "image": {"downloadCode": download_code}}
            if staff_id:
                payload["at"] = {"atUserIds": [staff_id]}
            resp = requests.post(
                webhook,
                headers={"Content-Type": "application/json"},
                data=json.dumps(payload),
                timeout=10,
            )
            resp.raise_for_status()
            resp_data = resp.json()
            if resp_data.get("errcode", 0) != 0:
                logger.error(
                    f"钉钉渠道：发送图片消息 API错误: errcode={resp_data.get('errcode')}, "
                    f"errmsg={resp_data.get('errmsg')}"
                )
            else:
                logger.info(f"钉钉渠道：图片已发送: {os.path.basename(image_path)}")
        except Exception as e:
            logger.error(f"钉钉渠道：发送图片异常: {e}", exc_info=True)

    def send_file(self, message: IncomingMessage, file_path: str) -> None:
        """上传文件到钉钉并发送。"""
        full_path = os.path.expanduser(file_path)
        if not os.path.isfile(full_path):
            logger.warning(f"钉钉渠道：文件不存在: {full_path}")
            return

        msg = self._get_msg(message)
        if msg is None:
            return
        webhook = getattr(msg, "session_webhook", "") or ""
        staff_id = getattr(msg, "sender_staff_id", "") or ""
        if not webhook:
            logger.error("钉钉渠道：缺少 session_webhook")
            return

        try:
            access_token = self._get_access_token()
            if not access_token:
                logger.error("钉钉渠道：发送文件失败 - 无法获取 access_token")
                return

            import requests
            url = f"https://api.dingtalk.com/v1.0/robot/messageFiles/upload?access_token={access_token}"
            file_name = os.path.basename(full_path)
            with open(full_path, "rb") as f:
                resp = requests.post(url, data={"robotCode": self._app_key, "fileName": file_name}, files={"file": f}, timeout=30)
            upload_result = resp.json()
            download_code = upload_result.get("downloadCode", "")
            if not download_code:
                logger.error(f"钉钉渠道：上传文件失败 status={resp.status_code} resp={upload_result}")
                return
            logger.info(f"钉钉渠道：文件上传成功 downloadCode={download_code}")

            payload = {"msgtype": "file", "file": {"downloadCode": download_code, "fileName": file_name}}
            if staff_id:
                payload["at"] = {"atUserIds": [staff_id]}
            resp = requests.post(
                webhook,
                headers={"Content-Type": "application/json"},
                data=json.dumps(payload),
                timeout=10,
            )
            resp.raise_for_status()
            resp_data = resp.json()
            if resp_data.get("errcode", 0) != 0:
                logger.error(
                    f"钉钉渠道：发送文件消息 API错误: errcode={resp_data.get('errcode')}, "
                    f"errmsg={resp_data.get('errmsg')}"
                )
            else:
                logger.info(f"钉钉渠道：文件已发送: {file_name}")
        except Exception as e:
            logger.error(f"钉钉渠道：发送文件异常: {e}", exc_info=True)

    def _get_access_token(self) -> str:
        """获取钉钉 access_token。"""
        try:
            import requests
            resp = requests.post(
                "https://api.dingtalk.com/v1.0/oauth2/accessToken",
                json={"appKey": self._app_key, "appSecret": self._app_secret},
                timeout=10,
            )
            return resp.json().get("accessToken", "")
        except Exception as e:
            logger.error(f"钉钉渠道：获取access_token失败: {e}")
            return ""


