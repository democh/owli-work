"""浏览器生命周期管理器：负责启动、CDP 连接与全局实例管理。

使用 patchright（Playwright 隐身分支）作为底层引擎，内置完整的反指纹检测：
- navigator.webdriver / plugins / languages 自动伪装
- window.chrome.runtime 自动注入
- CDP 自动化痕迹自动隐藏
- --enable-automation 标志自动移除
无需手动 stealth 脚本。
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading

from patchright.async_api import async_playwright, Browser, BrowserContext, Playwright

from .session import BrowserSession

logger = logging.getLogger(__name__)

# B4: 全局单例 BrowserManager，供 tools.py 与 ws_handler.py 共享同一浏览器实例，
# 避免实例分裂导致会话/生命周期管理冲突。
_global_manager: "BrowserManager | None" = None
_global_manager_lock = threading.Lock()


def get_browser_manager() -> "BrowserManager":
    """获取全局单例 BrowserManager。

    tools.py（LLM 驱动）与 ws_handler.py（前端面板）共享同一实例，
    确保双方操作的是同一浏览器会话，避免各自 launch/close 相互干扰。
    """
    global _global_manager
    if _global_manager is None:
        with _global_manager_lock:
            if _global_manager is None:
                _global_manager = BrowserManager()
    return _global_manager


class BrowserManager:
    """全局浏览器实例管理器。

    支持两种模式：
    - launch: 启动本地 Chromium 实例
    - connect_cdp: 通过 CDP endpoint 连接远程浏览器

    支持三种用户数据模式：
    - 有 BROWSER_USER_DATA_DIR: 使用 launch_persistent_context，Cookie/登录信息持久化
    - 无 BROWSER_USER_DATA_DIR: 使用普通 launch，每次启动为全新会话
    - 有 BROWSER_CDP_ENDPOINT: 直接连接已打开的 Chrome
    """

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._persistent_context: BrowserContext | None = None  # 持久化上下文
        self._sessions: list[BrowserSession] = []
        self._lock: asyncio.Lock | None = None

    def _get_lock(self) -> asyncio.Lock:
        """延迟创建 asyncio.Lock，避免在非异步上下文中报错。"""
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def is_active(self) -> bool:
        """浏览器是否处于活动状态。"""
        return self._browser is not None and self._browser.is_connected()

    def _cleanup_dead_sessions(self) -> None:
        """清理已关闭/失效的会话，避免 sessions 列表无限增长。"""
        before = len(self._sessions)
        self._sessions = [s for s in self._sessions if s.is_alive()]
        removed = before - len(self._sessions)
        if removed > 0:
            logger.debug(f"清理了 {removed} 个已失效的会话")

    async def _ensure_playwright(self) -> Playwright:
        """确保 Playwright 实例已启动。"""
        if self._playwright is None:
            self._playwright = await async_playwright().start()
        return self._playwright

    async def launch(
        self,
        headless: bool | None = None,
        viewport_width: int | None = None,
        viewport_height: int | None = None,
    ) -> BrowserSession:
        """启动浏览器并创建新会话。

        如果设置了 BROWSER_CDP_ENDPOINT，则通过 CDP 连接已打开的 Chrome；
        如果设置了 BROWSER_USER_DATA_DIR，则使用 launch_persistent_context 实现
        Cookie/登录信息持久化（跨会话保持登录状态）；
        否则启动新实例。

        无头模式采用“有头 + 窗口移到屏幕外”策略，避免 headless 指纹检测。
        """
        # 优先使用 CDP 连接已打开的 Chrome
        cdp_endpoint = os.getenv("BROWSER_CDP_ENDPOINT")
        if cdp_endpoint:
            logger.info(f"检测到 BROWSER_CDP_ENDPOINT，使用 CDP 连接: {cdp_endpoint}")
            return await self.connect_cdp(cdp_endpoint)

        async with self._get_lock():
            # 每次启动前清理已失效的会话
            self._cleanup_dead_sessions()
            if headless is None:
                headless = os.getenv("BROWSER_HEADLESS", "true").lower() in ("1", "true", "yes")
            if viewport_width is None:
                viewport_width = int(os.getenv("BROWSER_VIEWPORT_WIDTH", "1280"))
            if viewport_height is None:
                viewport_height = int(os.getenv("BROWSER_VIEWPORT_HEIGHT", "720"))

            pw = await self._ensure_playwright()

            executable_path = os.getenv("BROWSER_EXECUTABLE_PATH") or None
            user_data_dir = os.getenv("BROWSER_USER_DATA_DIR") or None

            # patchright 已内置反检测，仅需基础启动参数
            launch_args = [
                "--no-sandbox",
                "--disable-infobars",
                "--disable-dev-shm-usage",
                "--no-first-run",
                f"--window-size={viewport_width},{viewport_height}",
            ]

            # 无头模式策略：使用有头 Chrome + 窗口移到屏幕外
            if headless:
                launch_args.append("--window-position=-32000,-32000")
                logger.info("无头模式: 有头 Chrome + 窗口移到屏幕外")

            if user_data_dir:
                # ── 持久化上下文模式：Cookie/登录信息跨会话保持 ──
                if self._persistent_context and self._persistent_context.browser and self._persistent_context.browser.is_connected():
                    logger.info("复用已有持久化上下文")
                    context = self._persistent_context
                else:
                    logger.info(f"使用 launch_persistent_context, user_data_dir={user_data_dir}")
                    context = await pw.chromium.launch_persistent_context(
                        user_data_dir=user_data_dir,
                        headless=False,  # 始终有头，避免 headless 指纹
                        executable_path=executable_path,
                        args=launch_args,
                        viewport={"width": viewport_width, "height": viewport_height},
                        # B1: 强制 device_scale_factor=1，确保截图为 CSS 逻辑像素，
                        # 与 getBoundingClientRect() / mouse.click(x,y) 坐标系一致（避免 Retina 偏移）
                        device_scale_factor=1,
                        locale="zh-CN",
                        timezone_id="Asia/Shanghai",
                    )
                    self._persistent_context = context
                    self._browser = context.browser

                # 持久化上下文复用已有页面或创建新页面
                pages = context.pages
                page = pages[0] if pages else await context.new_page()

                session = BrowserSession(
                    page=page,
                    context=context,
                    viewport_width=viewport_width,
                    viewport_height=viewport_height,
                    persistent=True,
                )
                self._sessions.append(session)
                logger.info(f"持久化会话创建完毕, 当前会话数: {len(self._sessions)}")
                return session
            else:
                # ── 普通模式：无持久化，每次启动为全新会话 ──
                if self._browser and self._browser.is_connected():
                    logger.info("复用已有浏览器实例")
                else:
                    logger.info(f"启动 Chrome via patchright (headless={headless}, executable={executable_path or 'built-in'})")
                    self._browser = await pw.chromium.launch(
                        headless=False,
                        executable_path=executable_path,
                        args=launch_args,
                    )

                context = await self._browser.new_context(
                    viewport={"width": viewport_width, "height": viewport_height},
                    # B1: 强制 device_scale_factor=1，截图为 CSS 逻辑像素，坐标系统一
                    device_scale_factor=1,
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                page = await context.new_page()

                session = BrowserSession(
                    page=page,
                    context=context,
                    viewport_width=viewport_width,
                    viewport_height=viewport_height,
                )
                self._sessions.append(session)
                logger.info(f"新会话创建完毕, 当前会话数: {len(self._sessions)}")
                return session

    async def connect_cdp(self, endpoint_url: str) -> BrowserSession:
        """通过 CDP endpoint 连接远程浏览器。"""
        async with self._get_lock():
            pw = await self._ensure_playwright()
            logger.info(f"通过 CDP 连接: {endpoint_url}")
            self._browser = await pw.chromium.connect_over_cdp(endpoint_url)

            contexts = self._browser.contexts
            if contexts:
                context = contexts[0]
                pages = context.pages
                page = pages[0] if pages else await context.new_page()
            else:
                context = await self._browser.new_context()
                page = await context.new_page()

            viewport = page.viewport_size or {"width": 1280, "height": 720}
            session = BrowserSession(
                page=page,
                context=context,
                viewport_width=viewport["width"],
                viewport_height=viewport["height"],
            )
            self._sessions.append(session)
            return session

    async def close_session(self, session: BrowserSession) -> None:
        """关闭指定会话。"""
        if session in self._sessions:
            self._sessions.remove(session)
        await session.close()

    async def close_all(self) -> None:
        """关闭所有会话和浏览器实例。"""
        async with self._get_lock():
            for session in self._sessions[:]:
                try:
                    await session.close()
                except Exception:
                    pass
            self._sessions.clear()

            # 关闭持久化上下文
            if self._persistent_context:
                try:
                    await self._persistent_context.close()
                except Exception:
                    pass
                self._persistent_context = None

            if self._browser:
                try:
                    await self._browser.close()
                except Exception:
                    pass
                self._browser = None

            if self._playwright:
                try:
                    await self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None

            logger.info("浏览器管理器已完全关闭")
