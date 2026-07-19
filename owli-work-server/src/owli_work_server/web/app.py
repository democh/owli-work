"""Web 界面后端：基于 FastAPI + WebSocket 提供流式聊天服务。

启动方式：
    uv run owli-work --web [--host 0.0.0.0] [--port 8000]

本模块仅负责应用创建与路由注册。
各端点实现已拆分至 routers/ 子模块：
    - general_router: 元信息、配置、工具类
    - files_router: 文件读写、上传下载
    - database_router: 数据库连接与查询
    - skills_router: 技能管理 CRUD
    - ws_router: WebSocket 通道（聊天、SSH、浏览器）

WebSocket 协议：
    客户端 -> 服务端:
        {"type": "message", "content": "用户输入"}
        {"type": "stop"}
        {"type": "reset"}
        {"type": "compress"}
        {"type": "info"}
        {"type": "confirm", "request_id": "...", "decision": "approve"|"reject"}
    服务端 -> 客户端:
        {"type": "reasoning_delta", "content": "..."}
        {"type": "content_delta", "content": "..."}
        {"type": "stream_end"}
        {"type": "reasoning", "content": "..."}
        {"type": "usage", "prompt_tokens": N, ...}
        {"type": "warning", "content": "..."}
        {"type": "token_warning", "total_tokens": N, "threshold": N, "usage_pct": N, "message": "..."}
        {"type": "tool_call", "name": "...", "args": {...}}
        {"type": "tool_result", "name": "...", "result": "...", "preview": "..."}
        {"type": "separator"}
        {"type": "context_compressed", "compressed": true, "before_messages": N, "after_messages": N, ...}
        {"type": "done", "content": "..."}
        {"type": "error", "content": "..."}
        {"type": "file_ready", "path": "...", "filename": "...", "size": N, "description": "..."}
        {"type": "confirmation_request", "tool_name": "...", "args": {...}, "reason": "...", "request_id": "..."}
        {"type": "info", "model": "...", "workspace": "...", "stream": true, ...}
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..config import Config
from ..skill import SkillManager
from .routers import (
    create_general_router,
    create_files_router,
    create_database_router,
    create_calendar_router,
    create_ssh_router,
    create_skills_router,
    create_ws_router,
    create_api_router,
    create_sandbox_router,
    create_task_router,
)

# 结构化日志
logger = logging.getLogger("owli_work")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    ))
    logger.addHandler(handler)


def _migrate_legacy_skills(workspace: str) -> None:
    """一次性迁移：将旧目录 workspace/skills/*.md 移至 workspace/common/skills/。

    仅当 common/skills/ 为空且 skills/ 有 .md 文件时执行。
    迁移后旧目录保留（SkillManager 仍会搜索它作为兼容回退）。
    """
    old_dir = os.path.join(workspace, "skills")
    new_dir = os.path.join(workspace, "common", "skills")
    if not os.path.isdir(old_dir):
        return
    # 检查旧目录是否有 .md 文件
    md_files = [f for f in os.listdir(old_dir) if f.endswith(".md") and os.path.isfile(os.path.join(old_dir, f))]
    if not md_files:
        return
    # 检查新目录是否已有同名文件
    os.makedirs(new_dir, exist_ok=True)
    moved = 0
    for f in md_files:
        src = os.path.join(old_dir, f)
        dst = os.path.join(new_dir, f)
        if os.path.exists(dst):
            continue  # 不覆盖
        try:
            import shutil
            shutil.move(src, dst)
            moved += 1
        except Exception:
            pass
    if moved:
        logger.info(f"工作空间迁移: {moved} 个技能文件从 skills/ 移至 common/skills/")


def _init_workspace(workspace: str) -> None:
    """初始化工作空间目录结构。

    创建：
    - sessions/                会话持久化存储

    技能目录（common/skills/、skills/）采用惰性创建，
    仅在实际写入技能时才生成，启动时不预创建。
    """
    os.makedirs(os.path.join(workspace, "sessions"), exist_ok=True)
    os.makedirs(os.path.join(workspace, "schedules"), exist_ok=True)
    # 一次性迁移旧技能目录（仅在有 .md 文件时才创建 common/skills/）
    _migrate_legacy_skills(workspace)


def create_app(config: Config | None = None) -> FastAPI:
    """创建 FastAPI 应用实例。"""
    cfg = config or Config.from_env()
    if not cfg.api_key:
        raise RuntimeError("未设置 LLM_API_KEY，请复制 .env.example 为 .env 并填写。")

    # 工作空间路径：优先使用环境变量，否则使用 CWD
    workspace = os.path.normpath(os.getenv("WORKSPACE_DIR") or os.getcwd())

    # 工作空间初始化：确保目录结构存在
    _init_workspace(workspace)

    # 共享的技能管理器（多目录：common/skills/ + skills/）
    shared_skills = SkillManager([
        os.path.join(workspace, "common", "skills"),
        os.path.join(workspace, "skills"),  # 兼容旧目录
    ])

    # lifespan：启动/停止 cron 调度器 + 任务管理器
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from ..cron import get_scheduler
        scheduler = get_scheduler(workspace)
        scheduler.start()
        logger.info("Cron 调度器已启动")

        # 初始化任务管理器
        from ..session.task_manager import init_task_manager
        init_task_manager(workspace)

        yield

        scheduler.stop()
        logger.info("Cron 调度器已停止")

    app = FastAPI(title="Owli Work", version="0.1.0", lifespan=lifespan)

    # CORS：允许前端开发服务器和 Tauri 桌面端访问
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "tauri://localhost",       # Tauri macOS
            "https://tauri.localhost",  # Tauri Windows
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── 注册路由 ──
    app.include_router(create_general_router(cfg, workspace))
    app.include_router(create_files_router(workspace))
    app.include_router(create_database_router())
    app.include_router(create_calendar_router(workspace))
    app.include_router(create_ssh_router())
    app.include_router(create_skills_router(shared_skills))
    app.include_router(create_ws_router(cfg, workspace, shared_skills))
    app.include_router(create_api_router())
    app.include_router(create_sandbox_router())
    app.include_router(create_task_router())

    # 初始化变更暂存管理器
    from ..sandbox import init_pending_manager
    init_pending_manager(workspace)

    # 初始化上下文构建器和验证器
    from ..agent.context import init_context_builder
    from ..agent.verifier import init_verifier
    init_context_builder(workspace)
    init_verifier(workspace)

    return app
