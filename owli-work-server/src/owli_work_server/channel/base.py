"""渠道抽象基类：定义统一的消息数据结构与渠道接口。

所有渠道（飞书、钉钉等）继承 BaseChannel，实现 start / send_reply / stop 三个方法。
start() 在独立 daemon 线程中运行，阻塞维持 WebSocket 长连接；
send_reply() 通过平台 API 发送文本回复（支持自动分段）。
"""
from __future__ import annotations

import logging
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger("owli_work.channel")

# 单条消息最大字符数（飞书/钉钉均约 4000 字符上限）
_MAX_REPLY_CHUNK = 3500

# 图片扩展名
_IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.svg'}
# 文件扩展名
_FILE_EXTS = {'.pdf', '.docx', '.xlsx', '.pptx', '.csv', '.txt', '.md', '.json', '.html', '.zip'}
# 所有支持的文件扩展名
_ALL_FILE_EXTS = _IMAGE_EXTS | _FILE_EXTS


@dataclass
class UserInfo:
    """渠道用户身份信息。

    记录平台特有的用户标识，便于跨会话追踪和审计。
    """
    user_id: str           # 主标识（用于 session_key）
    name: str = ""          # 用户昵称/名称（如果可获取）
    # 飞书特有
    open_id: str = ""       # 飞书 open_id
    union_id: str = ""      # 飞书 union_id（跨应用唯一）
    internal_user_id: str = ""  # 飞书 user_id（租户内）
    chat_id: str = ""       # 会话/群聊 ID
    sender_type: str = ""  # 发送者类型 (user/bot)
    # 钉钉特有
    staff_id: str = ""      # 钉钉 sender_staff_id
    sender_id: str = ""     # 钉钉 sender_id
    conversation_id: str = ""  # 钉钉 conversation_id
    # 其他平台可扩展
    extra: dict = field(default_factory=dict)  # 额外原始 ID 信息

    def to_dict(self) -> dict:
        """序列化为字典（用于日志/持久化）。"""
        return {
            "user_id": self.user_id,
            "name": self.name,
            "open_id": self.open_id,
            "union_id": self.union_id,
            "internal_user_id": self.internal_user_id,
            "chat_id": self.chat_id,
            "sender_type": self.sender_type,
            "staff_id": self.staff_id,
            "sender_id": self.sender_id,
            "conversation_id": self.conversation_id,
            "extra": self.extra,
        }


@dataclass
class IncomingMessage:
    """统一的入站消息数据结构。"""

    channel: str  # "feishu" | "dingtalk"
    user_id: str  # 平台用户/群聊唯一标识
    content: str  # 用户消息文本
    raw: dict = field(default_factory=dict)  # 原始事件数据
    message_id: str = ""  # 平台消息 ID，用于幂等去重
    user_info: UserInfo | None = None  # 用户身份信息


class BaseChannel(ABC):
    """渠道抽象基类。

    子类需实现：
    - start(): 建立 WebSocket 长连接，注册消息回调（阻塞运行）
    - send_reply(): 通过平台 API 发送文本回复
    - stop(): 断开连接，清理资源
    """

    name: str = ""

    @abstractmethod
    def start(self, on_message: Callable[[IncomingMessage], None]) -> None:
        """建立 WebSocket 长连接，注册消息回调。

        此方法阻塞运行，应在独立线程中调用。
        SDK 内部自动处理心跳和重连。

        Args:
            on_message: 消息回调函数，收到用户消息时调用
        """

    @abstractmethod
    def send_reply(self, message: IncomingMessage, reply: str) -> None:
        """通过平台 API 发送文本回复。

        超长消息自动分段发送。

        Args:
            message: 原始入站消息（用于获取回复目标）
            reply: 回复文本
        """

    @abstractmethod
    def stop(self) -> None:
        """断开连接，清理资源。"""

    # ── 富媒体发送（子类可覆盖，默认回退到纯文本） ──

    def send_markdown(self, message: IncomingMessage, title: str, content: str) -> None:
        """发送 Markdown 格式回复。

        子类应覆盖此方法以使用平台原生 Markdown 渲染。
        默认回退到纯文本发送。
        """
        self.send_reply(message, content)

    def send_image(self, message: IncomingMessage, image_path: str) -> None:
        """发送图片文件。

        子类应覆盖此方法以上传并发送图片。
        默认回退到文本提示。
        """
        self.send_reply(message, f"[图片: {os.path.basename(image_path)}]")

    def send_file(self, message: IncomingMessage, file_path: str) -> None:
        """发送文件。

        子类应覆盖此方法以上传并发送文件。
        默认回退到文本提示。
        """
        self.send_reply(message, f"[文件: {os.path.basename(file_path)}]")

    def send_reply_chunked(self, message: IncomingMessage, reply: str) -> None:
        """发送回复，超长时自动分段。

        子类 send_reply 可调用此方法获得分段能力，
        也可自行实现分段逻辑。
        """
        if len(reply) <= _MAX_REPLY_CHUNK:
            self._send_single(message, reply)
            return

        chunks = _split_text(reply, _MAX_REPLY_CHUNK)
        for i, chunk in enumerate(chunks):
            prefix = f"[{i + 1}/{len(chunks)}] " if len(chunks) > 1 else ""
            self._send_single(message, prefix + chunk)

    def _send_single(self, message: IncomingMessage, text: str) -> None:
        """发送单条消息（子类可覆盖以实现实际发送逻辑）。"""
        # 默认实现调用 send_reply，子类如果重写了 send_reply 则不需要此方法
        self.send_reply(message, text)


def _split_text(text: str, max_len: int) -> list[str]:
    """将长文本按自然段落/换行符切分为不超过 max_len 的段。"""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    # 优先按换行切分
    lines = text.split("\n")
    current = ""
    for line in lines:
        if len(current) + len(line) + 1 > max_len:
            if current:
                chunks.append(current)
            # 单行超长，硬切
            while len(line) > max_len:
                chunks.append(line[:max_len])
                line = line[max_len:]
            current = line
        else:
            current = current + "\n" + line if current else line
    if current:
        chunks.append(current)
    return chunks


# ── 工具函数：文件路径检测、Markdown 检测 ──

# 匹配绝对路径和 ~/ 开头的路径，排除 URL 中的路径
_FILE_PATH_RE = re.compile(
    r'(?<!\w)(/[\w./-]+\.(?:png|jpg|jpeg|gif|webp|bmp|svg|pdf|docx|xlsx|pptx|csv|txt|md|json|html|zip)'
    r'|~/[\w./-]+\.(?:png|jpg|jpeg|gif|webp|bmp|svg|pdf|docx|xlsx|pptx|csv|txt|md|json|html|zip)'
    r'|workspace/[\w./-]+\.(?:png|jpg|jpeg|gif|webp|bmp|svg|pdf|docx|xlsx|pptx|csv|txt|md|json|html|zip))',
    re.IGNORECASE,
)


def _detect_file_paths(text: str) -> list[str]:
    """从文本中检测本地文件路径。

    扫描文本中的绝对路径和 workspace/ 相对路径，
    返回实际存在的文件路径列表（去重保序）。
    """
    paths: list[str] = []
    for m in _FILE_PATH_RE.finditer(text):
        path = m.group(1)
        full_path = os.path.expanduser(path)
        if os.path.isfile(full_path):
            paths.append(path)
    # 去重保序
    return list(dict.fromkeys(paths))


def _is_image_file(path: str) -> bool:
    """判断文件是否为图片。"""
    ext = os.path.splitext(path)[1].lower()
    return ext in _IMAGE_EXTS


def _has_markdown(text: str) -> bool:
    """检测文本是否包含 Markdown 语法。"""
    md_patterns = [
        r'#{1,6}\s',            # Headers
        r'\*\*[^*]+\*\*',      # Bold
        r'`[^`]+`',             # Inline code
        r'```',                  # Code blocks
        r'^\s*[-*+]\s',        # Unordered lists
        r'^\s*\d+\.\s',        # Ordered lists
        r'\[[^]]+\]\([^)]+\)', # Links
        r'(?m)^\|.*\|',         # Tables
        r'(?m)^>\s',            # Blockquotes
    ]
    return any(re.search(p, text, re.MULTILINE) for p in md_patterns)
