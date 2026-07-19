"""通用元信息与配置路由。

包含：信息查看、工具列表、运行时、事件 Schema、
图表渲染、代码执行、配置读写、文件下载等端点。
"""
from __future__ import annotations

import asyncio
import logging
import os
import urllib.error
import urllib.request
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ...config import Config
from ...tool import ToolRegistry, register_builtin, register_web_tools
from ...tool.filesystem import ShareFileTool
from ...tool.code_runner import get_available_runtimes, run_code
from ...memory import MemoryStore
from ...memory.tools import register_memory_tools
from ...database import register_db_tools

logger = logging.getLogger("owli_work")


def create_general_router(cfg: Config, workspace: str) -> APIRouter:
    """创建通用元信息路由。"""
    router = APIRouter()

    # 缓存工具名称列表（避免每次 /api/tools 请求都重建 ToolRegistry）
    _cached_tool_names: list[str] | None = None
    # Bug-52: 缓存时间戳，配置更新后失效
    _cached_tool_names_ts: float = 0.0
    _CACHE_TTL = 300  # 5 分钟 TTL

    def _get_tool_names() -> list[str]:
        nonlocal _cached_tool_names, _cached_tool_names_ts
        import time as _time
        now = _time.time()
        if _cached_tool_names is not None and (now - _cached_tool_names_ts) < _CACHE_TTL:
            return _cached_tool_names
        registry = ToolRegistry()
        register_builtin(registry, workspace=workspace, config=cfg)
        registry.register(ShareFileTool(workspace))
        register_web_tools(registry)
        memories_dir = os.path.join(workspace, "memories")
        mem = MemoryStore(memories_dir)
        register_memory_tools(registry, mem)
        register_db_tools(registry)
        _cached_tool_names = list(registry._tools.keys())
        import time as _time
        _cached_tool_names_ts = _time.time()
        return _cached_tool_names

    @router.get("/.well-known/appspecific/com.chrome.devtools.json")
    async def chrome_devtools_config():
        """Chrome DevTools 探测请求，返回空 JSON 避免日志噪报。"""
        return {"name": "Owli Work"}

    @router.get("/api/download")
    async def download_file(path: str):
        """下载工作空间内的文件。

        Args:
            path: 相对于工作空间的文件路径
        """
        full_path = os.path.normpath(os.path.join(workspace, path))
        # 防止路径穿越
        if not full_path.startswith(workspace + os.sep) and full_path != workspace:
            raise HTTPException(status_code=403, detail="路径越界")
        if not os.path.isfile(full_path):
            raise HTTPException(status_code=404, detail="文件不存在")
        return FileResponse(
            full_path,
            filename=os.path.basename(full_path),
            media_type="application/octet-stream",
        )

    @router.get("/api/info")
    async def api_info() -> dict[str, Any]:
        """返回当前配置信息（不含 API key）。"""
        return {
            "model": cfg.model,
            "base_url": cfg.base_url,
            "stream": cfg.stream,
            "enable_thinking": cfg.enable_thinking,
            "max_iterations": cfg.max_iterations,
        }

    @router.get("/api/tools")
    async def list_tools() -> dict[str, Any]:
        """返回所有可用工具名称列表（供 Settings 多选使用）。"""
        return {"tools": _get_tool_names()}

    @router.get("/api/runtimes")
    async def list_runtimes() -> dict[str, Any]:
        """返回本地已安装的语言运行时列表。"""
        return {"runtimes": get_available_runtimes()}

    @router.get("/api/schema/events")
    async def get_event_schema() -> dict[str, Any]:
        """返回所有 WebSocket 事件的 JSON Schema（供前端类型生成与校验）。"""
        from owli_work_server.web.event_schema import get_event_schemas
        return get_event_schemas()

    @router.post("/api/diagram/render")
    async def render_diagram(body: dict[str, Any]) -> dict[str, Any]:
        """渲染图表（PlantUML/D2/GraphViz/Mermaid 等）为 SVG。

        代理转发到 kroki.io，使前端在受限网络环境下也能渲染图表。
        可通过环境变量 KROKI_URL 配置本地 kroki 实例。
        """
        diagram_type = body.get("type", "")
        code = body.get("code", "")
        if not diagram_type or not code:
            raise HTTPException(status_code=400, detail="缺少 type 或 code 参数")

        kroki_base = os.getenv("KROKI_URL", "https://kroki.io")
        kroki_url = f"{kroki_base}/{diagram_type}/svg"

        def _do_request() -> str:
            req = urllib.request.Request(
                kroki_url,
                data=code.encode("utf-8"),
                headers={"Content-Type": "text/plain"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8")

        try:
            svg = await asyncio.to_thread(_do_request)
            return {"svg": svg}
        except urllib.error.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"Kroki 返回错误: HTTP {e.code}")
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"图表渲染失败: {e}")

    @router.post("/api/run-code")
    async def api_run_code(body: dict[str, Any]) -> dict[str, Any]:
        """执行代码片段并返回结果。"""
        language = body.get("language", "")
        code = body.get("code", "")
        if not language or not code:
            return {"success": False, "error": "缺少 language 或 code 参数"}
        result = await asyncio.to_thread(run_code, language, code)
        return result

    @router.get("/api/browser/detect")
    async def detect_browsers() -> dict[str, Any]:
        """探测系统已安装的浏览器，返回可执行文件路径列表。

        扫描 macOS / Windows / Linux 上的常见浏览器安装路径，
        供前端设置面板的下拉选择使用。
        """
        import sys
        import shutil
        from pathlib import Path

        # (label, path) 候选列表
        candidates: list[tuple[str, str]] = []

        if sys.platform == "darwin":
            # macOS
            mac_apps = [
                ("Google Chrome", "Google Chrome.app/Contents/MacOS/Google Chrome"),
                ("Google Chrome Beta", "Google Chrome Beta.app/Contents/MacOS/Google Chrome Beta"),
                ("Google Chrome Dev", "Google Chrome Dev.app/Contents/MacOS/Google Chrome Dev"),
                ("Chromium", "Chromium.app/Contents/MacOS/Chromium"),
                ("Microsoft Edge", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                ("Brave Browser", "Brave Browser.app/Contents/MacOS/Brave Browser"),
                ("Arc", "Arc.app/Contents/MacOS/Arc"),
            ]
            for app_label, app_rel in mac_apps:
                candidates.append((app_label, f"/Applications/{app_rel}"))
                candidates.append((app_label, f"{Path.home()}/Applications/{app_rel}"))
        elif sys.platform == "win32":
            # Windows
            candidates = [
                ("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                ("Google Chrome", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
                ("Google Chrome Beta", r"C:\Program Files\Google\Chrome Beta\Application\chrome.exe"),
                ("Chromium", r"C:\Program Files\Chromium\Application\chrome.exe"),
                ("Microsoft Edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
                ("Microsoft Edge", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
                ("Brave Browser", r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
            ]
            local_app = os.getenv("LOCALAPPDATA", "")
            if local_app:
                candidates.append(("Google Chrome", f"{local_app}\\Google\\Chrome\\Application\\chrome.exe"))
        else:
            # Linux
            candidates = [
                ("Google Chrome", "/usr/bin/google-chrome"),
                ("Google Chrome", "/usr/bin/google-chrome-stable"),
                ("Chromium", "/usr/bin/chromium"),
                ("Chromium", "/usr/bin/chromium-browser"),
                ("Microsoft Edge", "/usr/bin/microsoft-edge"),
                ("Brave Browser", "/usr/bin/brave-browser"),
            ]
            # 通过 which 查找
            for name in ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge"]:
                path = shutil.which(name)
                if path:
                    candidates.append((name, path))

        # 去重并检查文件是否存在
        seen_paths: set[str] = set()
        found: list[dict[str, str]] = []
        for label, path in candidates:
            if path in seen_paths:
                continue
            if os.path.isfile(path):
                seen_paths.add(path)
                found.append({"label": f"{label} — {path}", "value": path})

        return {"browsers": found}

    @router.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        """返回当前所有可配置项（分组）。"""
        return cfg.to_settings()

    @router.post("/api/settings")
    async def update_settings(body: dict[str, Any]) -> dict[str, Any]:
        """更新配置并持久化到 .env。body 为环境变量名 -> 值的扁平字典。"""
        changes = body.get("changes", {})
        if not changes:
            return {"updated": [], "message": "无变更"}
        updated = cfg.update(changes)
        logger.info(f"配置已更新: {updated}")
        # Bug-28: 返回是否需要重连
        return {"updated": updated, "settings": cfg.to_settings(), "needs_reconnect": cfg.needs_reconnect}

    return router
