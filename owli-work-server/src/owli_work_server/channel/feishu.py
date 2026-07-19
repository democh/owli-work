"""飞书长连接渠道实现。

通过 lark-oapi SDK 的 ws.Client 建立 WebSocket 长连接，
监听 im.message.receive_v1 事件，无需公网 IP。

依赖：lark-oapi（飞书官方 Python SDK）
安装：uv pip install owli-work[channel]
"""
from __future__ import annotations

import json
import logging
import os
import threading
from typing import Callable

from .base import BaseChannel, IncomingMessage, UserInfo

logger = logging.getLogger("owli_work.channel.feishu")


class FeishuChannel(BaseChannel):
    """飞书长连接渠道。

    使用 lark-oapi SDK 的 ws.Client 模式：
    - 自动维持心跳和重连
    - 事件回调在 SDK 内部线程中同步执行
    - 无需公网 IP 或回调地址
    """

    name = "feishu"

    def __init__(self, app_id: str, app_secret: str) -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._client = None  # lark.ws.Client 实例
        self._lark_api = None  # lark.Client 实例（用于发送 API 请求）
        self._on_message: Callable[[IncomingMessage], None] | None = None
        self._stop_flag = threading.Event()

    def start(self, on_message: Callable[[IncomingMessage], None]) -> None:
        """通过 lark-oapi SDK 建立长连接，监听消息事件。

        阻塞运行，SDK 内部自动处理心跳和重连。
        """
        import lark_oapi as lark

        self._on_message = on_message

        # 创建 API 客户端（用于发送回复消息）
        self._lark_api = lark.Client.builder() \
            .app_id(self._app_id) \
            .app_secret(self._app_secret) \
            .build()

        # 创建事件处理器
        # 注册消息接收事件 + 消息已读事件（空操作，避免 SDK 报 processor not found）
        event_handler = lark.EventDispatcherHandler.builder("", "") \
            .register_p2_im_message_receive_v1(self._handle_message) \
            .register_p2_im_message_message_read_v1(lambda _data: None) \
            .build()

        # 创建 WebSocket 客户端
        self._client = lark.ws.Client(
            self._app_id,
            self._app_secret,
            event_handler=event_handler,
            log_level=lark.LogLevel.INFO,
        )

        logger.info("飞书渠道：正在建立 WebSocket 长连接...")
        # cli.start() 阻塞，直到连接断开或 stop_flag 被设置
        while not self._stop_flag.is_set():
            try:
                self._client.start()
            except Exception as e:
                if self._stop_flag.is_set():
                    break
                logger.warning(f"飞书 WebSocket 连接异常，5 秒后重连: {e}")
                self._stop_flag.wait(timeout=5)

        logger.info("飞书渠道：连接已断开")

    def _handle_message(self, data: "lark_oapi.im.v1.P2ImMessageReceiveV1") -> None:
        """处理飞书消息事件。

        lark-oapi 事件回调在此 SDK 线程中同步执行。
        提取完整的用户身份信息（open_id / union_id / user_id / chat_id 等）。
        """
        import lark_oapi as lark

        try:
            event = data.event
            msg = event.message
            sender = event.sender

            # 仅处理文本消息
            msg_type = getattr(msg, "message_type", None) or getattr(msg, "msg_type", "") or ""
            if msg_type != "text":
                logger.debug(f"飞书渠道：跳过非文本消息 (type={msg_type})")
                return

            # 解析消息内容（飞书 text 消息 content 是 JSON 字符串）
            try:
                content_obj = json.loads(msg.content) if msg.content else {}
                text = content_obj.get("text", "").strip()
            except (json.JSONDecodeError, TypeError):
                text = msg.content or ""

            if not text:
                return

            # 提取发送者完整身份信息
            sender_id_obj = sender.sender_id if sender and sender.sender_id else None
            open_id = getattr(sender_id_obj, "open_id", "") if sender_id_obj else ""
            union_id = getattr(sender_id_obj, "union_id", "") if sender_id_obj else ""
            internal_uid = getattr(sender_id_obj, "user_id", "") if sender_id_obj else ""
            sender_type = getattr(sender, "sender_type", "") if sender else ""

            if not open_id:
                logger.warning("飞书渠道：无法提取发送者 open_id")
                return

            # 提取会话/群聊 ID
            chat_id = getattr(msg, "chat_id", "") or ""

            user_info = UserInfo(
                user_id=open_id,
                open_id=open_id,
                union_id=union_id,
                internal_user_id=internal_uid,
                chat_id=chat_id,
                sender_type=sender_type,
            )

            logger.info(
                f"飞书用户身份: open_id={open_id}, union_id={union_id}, "
                f"user_id={internal_uid}, chat_id={chat_id}, sender_type={sender_type}"
            )

            incoming = IncomingMessage(
                channel=self.name,
                user_id=open_id,
                content=text,
                raw=data.__dict__ if hasattr(data, "__dict__") else {},
                message_id=msg.message_id or "",
                user_info=user_info,
            )

            if self._on_message:
                self._on_message(incoming)

        except Exception as e:
            logger.error(f"飞书渠道：处理消息事件失败: {e}", exc_info=True)

    def send_reply(self, message: IncomingMessage, reply: str) -> None:
        """调用飞书 API 发送文本回复消息。

        超长消息自动分段发送。
        """
        from .base import _MAX_REPLY_CHUNK, _split_text

        chunks = _split_text(reply, _MAX_REPLY_CHUNK) if len(reply) > _MAX_REPLY_CHUNK else [reply]
        total = len(chunks)

        for i, chunk in enumerate(chunks):
            prefix = f"[{i + 1}/{total}] " if total > 1 else ""
            self._send_single(message, prefix + chunk)

    def _send_single(self, message: IncomingMessage, text: str) -> None:
        """通过飞书 API 发送单条文本消息。"""
        try:
            import lark_oapi as lark
            from lark_oapi.api.im.v1 import (
                CreateMessageRequest,
                CreateMessageRequestBody,
            )

            if self._lark_api is None:
                logger.error("飞书渠道：API 客户端未初始化")
                return

            # 构造请求体
            body = CreateMessageRequestBody.builder() \
                .receive_id(message.user_id) \
                .msg_type("text") \
                .content(json.dumps({"text": text})) \
                .build()

            request = CreateMessageRequest.builder() \
                .receive_id_type("open_id") \
                .request_body(body) \
                .build()

            # 发送
            response = self._lark_api.im.v1.message.create(request)

            if not response.success():
                logger.error(
                    f"飞书渠道：发送消息失败 code={response.code} msg={response.msg}"
                )
            else:
                logger.debug(f"飞书渠道：消息已发送给 {message.user_id}")

        except Exception as e:
            logger.error(f"飞书渠道：发送回复异常: {e}", exc_info=True)

    def stop(self) -> None:
        """断开飞书长连接。"""
        self._stop_flag.set()
        # lark.ws.Client 没有显式的 stop 方法，
        # 设置 stop_flag 后下次重连循环会退出
        logger.info("飞书渠道：正在断开连接...")

    # ── 富媒体发送 ──

    def send_markdown(self, message: IncomingMessage, title: str, content: str) -> None:
        """通过飞书交互式卡片发送 Markdown。

        飞书卡片中的 markdown 元素支持完整的 Markdown 渲染。
        超长内容自动分段。
        """
        from .base import _MAX_REPLY_CHUNK, _split_text

        try:
            from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody

            chunks = _split_text(content, _MAX_REPLY_CHUNK) if len(content) > _MAX_REPLY_CHUNK else [content]
            total = len(chunks)

            for i, chunk in enumerate(chunks):
                elements = [{"tag": "markdown", "content": chunk}]
                card: dict = {"elements": elements}
                # 第一段加上标题
                if title and i == 0:
                    card = {
                        "header": {
                            "title": {"content": title, "tag": "plain_text"}
                        },
                        "elements": elements,
                    }
                # 多段时加序号
                if total > 1:
                    elements.insert(0, {
                        "tag": "div",
                        "text": {"content": f"({i + 1}/{total})", "tag": "lark_md"},
                    })

                body = CreateMessageRequestBody.builder() \
                    .receive_id(message.user_id) \
                    .msg_type("interactive") \
                    .content(json.dumps(card)) \
                    .build()

                request = CreateMessageRequest.builder() \
                    .receive_id_type("open_id") \
                    .request_body(body) \
                    .build()

                response = self._lark_api.im.v1.message.create(request)
                if not response.success():
                    logger.error(f"飞书渠道：发送Markdown失败 code={response.code} msg={response.msg}")

        except Exception as e:
            logger.error(f"飞书渠道：发送Markdown异常: {e}", exc_info=True)

    def send_image(self, message: IncomingMessage, image_path: str) -> None:
        """上传图片到飞书并发送图片消息。"""
        try:
            from lark_oapi.api.im.v1 import (
                CreateImageRequest, CreateImageRequestBody,
                CreateMessageRequest, CreateMessageRequestBody,
            )

            full_path = os.path.expanduser(image_path)
            if not os.path.isfile(full_path):
                logger.warning(f"飞书渠道：图片不存在: {full_path}")
                return

            # 1. 上传图片
            with open(full_path, "rb") as f:
                img_body = CreateImageRequestBody.builder() \
                    .image_type("message") \
                    .image(f) \
                    .build()
                img_req = CreateImageRequest.builder() \
                    .request_body(img_body) \
                    .build()
                img_resp = self._lark_api.im.v1.image.create(img_req)

            if not img_resp.success():
                logger.error(f"飞书渠道：上传图片失败 code={img_resp.code} msg={img_resp.msg}")
                return

            image_key = img_resp.data.image_key
            logger.info(f"飞书渠道：图片上传成功 image_key={image_key}")

            # 2. 发送图片消息
            body = CreateMessageRequestBody.builder() \
                .receive_id(message.user_id) \
                .msg_type("image") \
                .content(json.dumps({"image_key": image_key})) \
                .build()

            request = CreateMessageRequest.builder() \
                .receive_id_type("open_id") \
                .request_body(body) \
                .build()

            response = self._lark_api.im.v1.message.create(request)
            if not response.success():
                logger.error(f"飞书渠道：发送图片失败 code={response.code} msg={response.msg}")
            else:
                logger.info(f"飞书渠道：图片已发送: {os.path.basename(image_path)}")

        except Exception as e:
            logger.error(f"飞书渠道：发送图片异常: {e}", exc_info=True)

    def send_file(self, message: IncomingMessage, file_path: str) -> None:
        """上传文件到飞书并发送文件消息。"""
        try:
            from lark_oapi.api.im.v1 import (
                CreateFileRequest, CreateFileRequestBody,
                CreateMessageRequest, CreateMessageRequestBody,
            )

            full_path = os.path.expanduser(file_path)
            if not os.path.isfile(full_path):
                logger.warning(f"飞书渠道：文件不存在: {full_path}")
                return

            file_name = os.path.basename(full_path)
            ext = os.path.splitext(file_name)[1].lower()
            # 飞书文件类型映射
            _file_type_map = {
                ".pdf": "pdf", ".doc": "doc", ".docx": "doc",
                ".xls": "sheet", ".xlsx": "sheet",
                ".ppt": "ppt", ".pptx": "ppt",
                ".mp4": "mp4", ".mov": "stream",
                ".opus": "opus", ".wav": "stream", ".mp3": "stream",
            }
            file_type = _file_type_map.get(ext, "stream")

            # 1. 上传文件
            with open(full_path, "rb") as f:
                file_body = CreateFileRequestBody.builder() \
                    .file_type(file_type) \
                    .file_name(file_name) \
                    .file(f) \
                    .build()
                file_req = CreateFileRequest.builder() \
                    .request_body(file_body) \
                    .build()
                file_resp = self._lark_api.im.v1.file.create(file_req)

            if not file_resp.success():
                logger.error(f"飞书渠道：上传文件失败 code={file_resp.code} msg={file_resp.msg}")
                if str(file_resp.code) == "99991672":
                    logger.error(
                        "飞书渠道：缺少文件上传权限，请在飞书开放平台为应用开通 "
                        "im:resource:upload（或 im:resource）权限后重试"
                    )
                return

            file_key = file_resp.data.file_key
            logger.info(f"飞书渠道：文件上传成功 file_key={file_key}")

            # 2. 发送文件消息
            body = CreateMessageRequestBody.builder() \
                .receive_id(message.user_id) \
                .msg_type("file") \
                .content(json.dumps({"file_key": file_key})) \
                .build()

            request = CreateMessageRequest.builder() \
                .receive_id_type("open_id") \
                .request_body(body) \
                .build()

            response = self._lark_api.im.v1.message.create(request)
            if not response.success():
                logger.error(f"飞书渠道：发送文件失败 code={response.code} msg={response.msg}")
            else:
                logger.info(f"飞书渠道：文件已发送: {file_name}")

        except Exception as e:
            logger.error(f"飞书渠道：发送文件异常: {e}", exc_info=True)
