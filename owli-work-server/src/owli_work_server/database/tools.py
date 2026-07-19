"""数据库工具：注册到 Agent ToolRegistry，供 LLM 在对话中调用。

提供四个工具：
- db_connect: 连接数据库（支持 MySQL / PostgreSQL / SQLite）
- db_query: 执行 SQL 查询（自动 LIMIT 100，返回 JSON 结果）
- db_list_tables: 列出当前库所有表和字段信息
- db_disconnect: 断开指定或全部数据库连接

架构要点（同 ssh/tools.py + filesystem.py 模式）：
- 与 REST API 共享所有数据库连接（通过 database/state.py 注册表）
- Agent 工具通过线程池调用，使用 _run_async 提交异步协程到事件循环
- 事件通过 _on_db_event 回调发射，由 chat WebSocket 推送到前端
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Any, Callable

from ..tool.base import Tool
from ..tool.registry import ToolRegistry
from .connection import DBConnection
from . import state as db_state
from .sqlite_manager import get_sqlite_manager
from .connection_store import get_connection_store

logger = logging.getLogger(__name__)

# ── 后台事件循环（fallback：主循环不可用时使用）──
_bg_loop: asyncio.AbstractEventLoop | None = None
_bg_thread: threading.Thread | None = None
_bg_lock = threading.Lock()

# Agent 事件回调（同 filesystem.py 的 _on_file_event 模式）
_on_db_event: Callable[[dict[str, Any]], None] | None = None


def _ensure_bg_loop() -> asyncio.AbstractEventLoop:
    """后台事件循环（仅在 FastAPI 主循环不可用时 fallback）。"""
    global _bg_loop, _bg_thread
    with _bg_lock:
        if _bg_loop is None or _bg_loop.is_closed():
            _bg_loop = asyncio.new_event_loop()
            _bg_thread = threading.Thread(
                target=_bg_loop.run_forever,
                name="db-tools-bg-loop",
                daemon=True,
            )
            _bg_thread.start()
            logger.info("DB 工具后台事件循环已启动（fallback）")
        return _bg_loop


def _get_exec_loop() -> asyncio.AbstractEventLoop:
    """获取执行数据库操作的事件循环。

    优先使用 FastAPI 主事件循环（通过 REST API 端点设置），
    仅在主循环不可用时 fallback 到后台循环。
    """
    main_loop = db_state.get_main_loop() if hasattr(db_state, "get_main_loop") else None
    if main_loop and not main_loop.is_closed():
        return main_loop
    return _ensure_bg_loop()


def _run_async(coro, timeout: float = 60) -> Any:
    """将异步协程提交到正确的事件循环同步执行。"""
    loop = _get_exec_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    return future.result(timeout=timeout)


def set_db_event_callback(cb: Callable[[dict[str, Any]], None] | None) -> None:
    """设置数据库事件回调（由 chat WebSocket handler 注册）。"""
    global _on_db_event
    _on_db_event = cb


def _emit(event: dict[str, Any]) -> None:
    """发射数据库工具事件：优先按当前 session_id 通过事件总线路由（连接级隔离），
    仅在无会话上下文（如 CLI）时回退到已注册的全局回调。
    """
    from ..core import get_event_hub, session_context
    sid = session_context.get_current()
    if sid:
        get_event_hub().emit(sid, event)
        return
    if _on_db_event:
        try:
            _on_db_event(event)
        except Exception:
            pass


# ── 工具类 ──


class DBConnectTool(Tool):
    """连接数据库。"""

    name = "db_connect"
    description = (
        "连接数据库。支持 MySQL、PostgreSQL 和 SQLite。"
        "连接成功后可使用 db_query 执行 SQL 查询，db_list_tables 浏览表结构。"
        "支持同时连接多个数据库，每个连接有独立的 connection_id。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "db_type": {
                "type": "string",
                "description": "数据库类型：mysql / postgresql / sqlite",
            },
            "host": {
                "type": "string",
                "description": "数据库服务器地址（MySQL/PostgreSQL 必须）",
            },
            "port": {
                "type": "integer",
                "description": "端口号（MySQL 默认 3306，PostgreSQL 默认 5432）",
            },
            "username": {
                "type": "string",
                "description": "用户名（MySQL/PostgreSQL）",
            },
            "password": {
                "type": "string",
                "description": (
                    "数据库密码。MySQL/PostgreSQL 必须提供有效密码；"
                    "SQLite 可传空字符串。漏传密码会导致 "
                    "'Access denied (using password: NO)'，表示密码未传入而非密码错误。"
                ),
            },
            "database": {
                "type": "string",
                "description": "数据库名（MySQL/PostgreSQL）或文件路径（SQLite）",
            },
        },
        "required": ["db_type", "database", "password"],
    }

    def run(
        self,
        db_type: str = "",
        host: str = "localhost",
        port: int = 0,
        username: str = "",
        password: str = "",
        database: str = "",
        **kwargs: Any,
    ) -> str:
        db_type = db_type.lower().strip()
        if db_type not in ("mysql", "postgresql", "sqlite"):
            return json.dumps({"success": False, "detail": f"不支持的数据库类型: {db_type}"})

        # MySQL/PostgreSQL 运行时兜底：即使 schema 标记 required，仍防止 LLM 传空串
        # 导致 aiomysql 握手不发送密码 → 'using password: NO'
        if db_type in ("mysql", "postgresql") and not password:
            return json.dumps({
                "success": False,
                "detail": (
                    f"{db_type} 连接需要非空 password 参数。"
                    f"'using password: NO' 表示密码未传入，而非密码错误。"
                ),
            })

        # 设置默认端口
        if not port:
            port = 3306 if db_type == "mysql" else (5432 if db_type == "postgresql" else 0)

        # 检查是否已有相同目标的活跃连接（复用）
        for c_info in db_state.list_connections():
            if (
                c_info["alive"]
                and c_info["db_type"] == db_type
                and c_info["host"] == host
                and c_info["port"] == port
                and c_info["database"] == database
            ):
                conn = db_state.get(c_info["connection_id"])
                if conn:
                    db_state.set_active(conn.id)
                    return json.dumps({
                        "success": True,
                        "detail": f"已复用现有数据库连接: {db_type}:{database}",
                        "connection_id": conn.id,
                    })

        # 建立新连接
        conn = DBConnection(
            db_type=db_type,
            host=host,
            port=port,
            username=username,
            password=password,
            database=database,
        )

        try:
            _run_async(conn.connect(), timeout=15)
        except Exception as e:
            return json.dumps({
                "success": False,
                "detail": f"数据库连接失败: {e}",
            })

        # 注册到多连接注册表
        db_state.register(conn)

        # 连接成功后自动保存连接配置（含密码）
        try:
            get_connection_store().save({
                "db_type": db_type,
                "host": host,
                "port": port,
                "username": username,
                "database": database,
                "password": password,
            })
        except Exception:
            pass  # 保存失败不影响连接

        _emit({
            "type": "db_connected",
            "connection_id": conn.id,
            "db_type": db_type,
            "host": host,
            "database": database,
        })

        return json.dumps({
            "success": True,
            "detail": f"数据库连接成功: {db_type}://{host}:{port}/{database}",
            "connection_id": conn.id,
        })


def _sql_error_hint(err: str) -> str:
    """针对常见 SQL 错误给出明确修正引导，减少 LLM 盲目重试。"""
    low = err.lower()
    if "only_full_group_by" in low or ("group by" in low and "nonaggregated" in low):
        return (
            "命中 MySQL ONLY_FULL_GROUP_BY 限制：SELECT 中所有非聚合列都必须出现在 "
            "GROUP BY 子句里，或用聚合函数（MAX/MIN/SUM/ANY_VALUE 等）包裹。"
            "请据此一次性修正，勿反复用不同写法盲目试探。"
        )
    if "unknown column" in low:
        return "列名不存在：请先用 DESCRIBE/SHOW COLUMNS 确认表结构再查询，勿凭猜测重试。"
    if "doesn't exist" in low or "no such table" in low:
        return "表不存在：请先用 SHOW TABLES 确认表名再查询。"
    if "syntax" in low:
        return "SQL 语法错误：请检查语句结构，勿仅微调后重复提交相同的错误写法。"
    return ""


class DBQueryTool(Tool):
    """执行 SQL 查询。"""

    name = "db_query"
    description = (
        "在已连接的数据库中执行 SQL 查询，返回结果。"
        "SELECT 语句如果未指定 LIMIT，自动追加 LIMIT 100。"
        "默认只读模式，仅允许 SELECT/WITH/SHOW/DESCRIBE/EXPLAIN 语句。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "要执行的 SQL 语句",
            },
            "connection_id": {
                "type": "string",
                "description": "连接 ID（可选，默认使用当前活跃连接）",
            },
            "limit": {
                "type": "integer",
                "description": "返回行数限制，默认 100",
            },
        },
        "required": ["sql"],
    }

    def run(
        self,
        sql: str = "",
        connection_id: str = "",
        limit: int = 100,
        **kwargs: Any,
    ) -> str:
        if not sql.strip():
            return json.dumps({"success": False, "detail": "SQL 语句不能为空"})

        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            return json.dumps({"success": False, "detail": "没有活跃的数据库连接"})

        try:
            # 从配置获取 read_only 设置，允许 LLM 在授权下执行写操作
            read_only = not os.getenv("DB_ALLOW_WRITES", "false").lower() in ("1", "true", "yes")
            result = _run_async(
                conn.execute_query(sql, limit=limit, offset=0, read_only=read_only),
                timeout=30,
            )
        except Exception as e:
            detail = f"查询失败: {e}"
            hint = _sql_error_hint(str(e))
            if hint:
                detail += f"\n\n提示：{hint}"
            return json.dumps({"success": False, "detail": detail})

        _emit({
            "type": "db_query_result",
            "connection_id": conn.id,
            # 发送完整 SQL，供前端回填编辑器并重放执行（页面联动）
            "sql": sql,
        })

        # 返回结果摘要（避免过长）
        rows = result.get("rows", [])
        columns = result.get("columns", [])
        total = result.get("total", 0)

        # 限制返回给 LLM 的行数
        max_rows_for_llm = 20
        display_rows = rows[:max_rows_for_llm]

        return json.dumps({
            "success": True,
            "columns": columns,
            "rows": display_rows,
            "total": total,
            "returned": len(display_rows),
            "truncated_for_llm": len(rows) > max_rows_for_llm,
            "execution_time": result.get("execution_time", 0),
            "connection_id": conn.id,
        }, ensure_ascii=False, default=str)


class DBListTablesTool(Tool):
    """列出当前库的所有表和字段信息。"""

    name = "db_list_tables"
    description = (
        "列出当前数据库中的所有表和视图，以及每个表的字段信息。"
        "可用于了解数据库结构后再编写查询。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "connection_id": {
                "type": "string",
                "description": "连接 ID（可选，默认使用当前活跃连接）",
            },
        },
    }

    def run(self, connection_id: str = "", **kwargs: Any) -> str:
        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            return json.dumps({"success": False, "detail": "没有活跃的数据库连接"})

        try:
            tables = _run_async(conn.get_tables(), timeout=10)
            # 获取每个表的列信息
            result_tables = []
            for t in tables:
                try:
                    columns = _run_async(conn.get_columns(t["name"]), timeout=5)
                    t["columns"] = [
                        {
                            "name": c["name"],
                            "type": c["type"],
                            "nullable": c["nullable"],
                            "primary_key": c["primary_key"],
                        }
                        for c in columns
                    ]
                except Exception:
                    t["columns"] = []
                result_tables.append(t)
        except Exception as e:
            return json.dumps({"success": False, "detail": f"获取表列表失败: {e}"})

        return json.dumps({
            "success": True,
            "database": conn._database,
            "tables": result_tables,
            "connection_id": conn.id,
        }, ensure_ascii=False, default=str)


class DBDisconnectTool(Tool):
    """断开数据库连接。"""

    name = "db_disconnect"
    description = (
        "断开指定的数据库连接。如果不指定 connection_id，则断开当前活跃连接。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "connection_id": {
                "type": "string",
                "description": "要断开的连接 ID（可选，默认断开活跃连接）",
            },
        },
    }

    def run(self, connection_id: str = "", **kwargs: Any) -> str:
        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            return json.dumps({"success": False, "detail": "没有活跃的数据库连接"})

        conn_id = conn.id
        try:
            _run_async(conn.disconnect(), timeout=5)
        except Exception:
            pass

        db_state.unregister(conn_id)

        _emit({
            "type": "db_disconnected",
            "connection_id": conn_id,
        })

        return json.dumps({
            "success": True,
            "detail": f"数据库连接已断开: {conn_id}",
        })


# ── SQLite 管理工具 ──


class DBSQLiteCreateTool(Tool):
    """创建新的 SQLite 数据库文件并自动连接。"""

    name = "db_sqlite_create"
    description = (
        "创建新的 SQLite 数据库文件，创建后自动连接。"
        "文件保存在 workspace/databases/ 目录下。"
        "创建后可直接使用 db_query 建表、插数据、查询分析。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "数据库名称（不含 .db 扩展名），如 mydata、test_db",
            },
        },
        "required": ["name"],
    }

    def run(self, name: str = "", **kwargs: Any) -> str:
        if not name.strip():
            return json.dumps({"success": False, "detail": "数据库名称不能为空"})

        mgr = get_sqlite_manager()
        try:
            result = mgr.create_database(name.strip())
        except FileExistsError as e:
            return json.dumps({"success": False, "detail": str(e)})
        except Exception as e:
            return json.dumps({"success": False, "detail": f"创建失败: {e}"})

        db_path = result["path"]

        # 自动连接
        conn = DBConnection(db_type="sqlite", database=db_path)
        try:
            _run_async(conn.connect(), timeout=10)
        except Exception as e:
            return json.dumps({
                "success": False,
                "detail": f"数据库文件已创建但连接失败: {e}",
                "path": db_path,
            })

        db_state.register(conn)

        _emit({
            "type": "db_connected",
            "connection_id": conn.id,
            "db_type": "sqlite",
            "host": "",
            "database": db_path,
        })

        return json.dumps({
            "success": True,
            "detail": f"SQLite 数据库已创建并连接: {db_path}",
            "path": db_path,
            "connection_id": conn.id,
        })


class DBSQLiteListTool(Tool):
    """列出所有本地 SQLite 数据库文件。"""

    name = "db_sqlite_list"
    description = (
        "列出 workspace/databases/ 目录下所有 SQLite 数据库文件。"
        "返回文件名、大小、表数量、修改时间。"
        "用于查看本地有哪些可用的 SQLite 数据库。"
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    def run(self, **kwargs: Any) -> str:
        mgr = get_sqlite_manager()
        try:
            databases = mgr.list_databases()
        except Exception as e:
            return json.dumps({"success": False, "detail": f"列表失败: {e}"})

        return json.dumps({
            "success": True,
            "databases": databases,
            "count": len(databases),
        }, ensure_ascii=False, default=str)


class DBCreateTableTool(Tool):
    """通过列定义在已连接的数据库中创建表。"""

    name = "db_create_table"
    description = (
        "在已连接的数据库中创建表。支持 MySQL / PostgreSQL / SQLite。"
        "通过结构化列定义生成 CREATE TABLE DDL 并执行，比手写 SQL 更可靠。"
        "创建后可用 db_list_tables 或 db_describe 查看结果。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "table_name": {
                "type": "string",
                "description": "表名",
            },
            "columns": {
                "type": "array",
                "description": (
                    "列定义数组，每项含: "
                    "name(列名), type(类型如 INTEGER/TEXT/REAL/DATE/DATETIME), "
                    "primary_key(是否主键), autoincrement(是否自增,仅整数主键), "
                    "nullable(是否可空,默认true), default(默认值), unique(是否唯一)"
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {"type": "string"},
                        "primary_key": {"type": "boolean"},
                        "autoincrement": {"type": "boolean"},
                        "nullable": {"type": "boolean"},
                        "default": {"type": "string"},
                        "unique": {"type": "boolean"},
                    },
                },
            },
            "connection_id": {
                "type": "string",
                "description": "连接 ID（可选，默认使用当前活跃连接）",
            },
        },
        "required": ["table_name", "columns"],
    }

    def run(
        self,
        table_name: str = "",
        columns: list | None = None,
        connection_id: str = "",
        **kwargs: Any,
    ) -> str:
        if not table_name.strip():
            return json.dumps({"success": False, "detail": "表名不能为空"})
        if not columns:
            return json.dumps({"success": False, "detail": "列定义不能为空"})

        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            return json.dumps({"success": False, "detail": "没有活跃的数据库连接"})

        try:
            result = _run_async(conn.create_table(table_name, columns), timeout=15)
        except Exception as e:
            return json.dumps({"success": False, "detail": f"建表失败: {e}"})

        _emit({
            "type": "db_table_created",
            "connection_id": conn.id,
            "table_name": table_name,
        })

        return json.dumps({
            "success": True,
            "detail": f"表 {table_name} 创建成功",
            "table_name": table_name,
            "sql": result.get("sql", ""),
            "connection_id": conn.id,
        }, ensure_ascii=False)


class DBListConnectionsTool(Tool):
    """查询已保存的数据库连接历史。"""

    name = "db_list_connections"
    description = (
        "查询已保存的数据库连接历史列表。"
        "返回所有曾经连接过并保存的数据库信息（类型、主机、端口、用户名、数据库名等）。"
        "可用于查看有哪些可用的数据库，然后选择目标调用 db_connect 连接。"
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    def run(self, **kwargs: Any) -> str:
        store = get_connection_store()
        connections = store.list()
        return json.dumps({
            "success": True,
            "count": len(connections),
            "connections": connections,
        }, ensure_ascii=False)


class DBDescribeTool(Tool):
    """获取表详细结构：列、索引、外键、建表 SQL。"""

    name = "db_describe"
    description = (
        "获取数据库表详细结构。传 table 参数返回该表的列定义、索引、外键、原始 CREATE TABLE 语句；"
        "不传 table 返回所有表的概览列表。"
        "比 db_list_tables 提供更丰富的结构信息。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "table": {
                "type": "string",
                "description": "表名（可选，不传则返回所有表概览）",
            },
            "connection_id": {
                "type": "string",
                "description": "连接 ID（可选，默认使用当前活跃连接）",
            },
        },
    }

    def run(self, table: str = "", connection_id: str = "", **kwargs: Any) -> str:
        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            return json.dumps({"success": False, "detail": "没有活跃的数据库连接"})

        try:
            if table:
                detail = _run_async(conn.get_table_detail(table), timeout=10)
                return json.dumps({
                    "success": True,
                    "table": table,
                    "columns": detail.get("columns", []),
                    "indexes": detail.get("indexes", []),
                    "foreign_keys": detail.get("foreign_keys", []),
                    "create_sql": detail.get("create_sql", ""),
                    "connection_id": conn.id,
                }, ensure_ascii=False, default=str)
            else:
                tables = _run_async(conn.get_tables(), timeout=10)
                return json.dumps({
                    "success": True,
                    "tables": tables,
                    "connection_id": conn.id,
                }, ensure_ascii=False, default=str)
        except Exception as e:
            return json.dumps({"success": False, "detail": f"获取表结构失败: {e}"})


def register_db_tools(registry: ToolRegistry) -> None:
    """注册所有数据库工具到工具注册表。"""
    registry.register(DBConnectTool())
    registry.register(DBQueryTool())
    registry.register(DBListTablesTool())
    registry.register(DBDisconnectTool())
    registry.register(DBSQLiteCreateTool())
    registry.register(DBSQLiteListTool())
    registry.register(DBCreateTableTool())
    registry.register(DBDescribeTool())
    registry.register(DBListConnectionsTool())
