"""REST API & WebSocket 路由模块。

将 app.py 中的端点按职责拆分为独立的 APIRouter：
- general_router: 元信息、配置、工具类端点
- files_router: 文件读写、上传下载
- database_router: 数据库连接与查询
- skills_router: 技能管理 CRUD
- ws_router: WebSocket 通道（聊天、SSH、浏览器）
"""
from .general_router import create_general_router
from .files_router import create_files_router
from .database_router import create_database_router
from .calendar_router import create_calendar_router
from .ssh_router import create_ssh_router
from .skills_router import create_skills_router
from .ws_router import create_ws_router
from .api_router import create_api_router
from .sandbox_router import create_sandbox_router
from .task_router import create_task_router

__all__ = [
    "create_general_router",
    "create_files_router",
    "create_database_router",
    "create_calendar_router",
    "create_ssh_router",
    "create_skills_router",
    "create_ws_router",
    "create_api_router",
    "create_sandbox_router",
    "create_task_router",
]
