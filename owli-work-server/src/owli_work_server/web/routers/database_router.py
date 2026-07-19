"""数据库操作路由。

包含：数据库连接、断开、查询、表/列/数据库列表等端点。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ...database.connection import DBConnection
from ...database import state as db_state
from ...database.sqlite_manager import get_sqlite_manager
from ...database.connection_store import get_connection_store


def create_database_router() -> APIRouter:
    """创建数据库操作路由。"""
    router = APIRouter()

    @router.post("/api/db/connect")
    async def db_connect(body: dict[str, Any]) -> dict[str, Any]:
        """连接数据库。"""
        db_type = body.get("db_type", "mysql")
        host = body.get("host", "localhost")
        port = body.get("port", 0)
        username = body.get("username", "")
        password = body.get("password", "")
        database = body.get("database", "")

        # MySQL/PostgreSQL 必须提供非空密码，否则 aiomysql/asyncpg 握手时不发送密码字段，
        # MySQL 会报 "Access denied ... (using password: NO)"，误导用户以为是密码错误。
        # 提前拦截给出清晰提示，避免下游模糊报错。
        if db_type in ("mysql", "postgresql") and not password:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{db_type} 连接需要密码，但请求未提供 password 字段。"
                    f"'using password: NO' 表示密码未传入，而非密码错误，"
                    f"请检查连接配置中的 password 参数。"
                ),
            )

        if not port:
            port = 3306 if db_type == "mysql" else (5432 if db_type == "postgresql" else 0)

        conn = DBConnection(
            db_type=db_type, host=host, port=port,
            username=username, password=password, database=database,
        )
        try:
            await conn.connect()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"连接失败: {e}")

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

        # 连接成功后立即返回表列表
        try:
            tables = await conn.get_tables()
        except Exception:
            tables = []

        return {
            "connection_id": conn.id,
            "db_type": db_type,
            "host": host,
            "database": database,
            "tables": tables,
        }

    @router.post("/api/db/disconnect")
    async def db_disconnect(body: dict[str, Any]) -> dict[str, Any]:
        """断开数据库连接。"""
        conn_id = body.get("connection_id", "")
        conn = db_state.get(conn_id)
        if not conn:
            raise HTTPException(status_code=404, detail="连接不存在")
        await conn.disconnect()
        db_state.unregister(conn_id)
        return {"success": True, "connection_id": conn_id}

    @router.post("/api/db/query")
    async def db_query(body: dict[str, Any]) -> dict[str, Any]:
        """执行 SQL 查询。"""
        conn_id = body.get("connection_id", "")
        sql = body.get("sql", "")
        page = body.get("page", 1)
        page_size = body.get("page_size", 100)
        read_only = body.get("read_only", True)

        if not sql.strip():
            raise HTTPException(status_code=400, detail="SQL 语句不能为空")

        conn = db_state.get(conn_id) if conn_id else db_state.get_active()
        if not conn:
            raise HTTPException(status_code=400, detail="没有活跃的数据库连接")

        offset = (page - 1) * page_size
        try:
            result = await conn.execute_query(
                sql, limit=page_size, offset=offset, read_only=read_only,
            )
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"查询失败: {e}")

        result["page"] = page
        result["page_size"] = page_size
        result["total_pages"] = (result["total"] + page_size - 1) // page_size if page_size > 0 else 1
        return result

    @router.get("/api/db/tables")
    async def db_tables(connection_id: str) -> dict[str, Any]:
        """获取表列表。"""
        conn = db_state.get(connection_id)
        if not conn:
            raise HTTPException(status_code=404, detail="连接不存在")
        tables = await conn.get_tables()
        return {"connection_id": connection_id, "tables": tables}

    @router.get("/api/db/columns")
    async def db_columns(connection_id: str, table: str) -> dict[str, Any]:
        """获取表字段信息。"""
        conn = db_state.get(connection_id)
        if not conn:
            raise HTTPException(status_code=404, detail="连接不存在")
        columns = await conn.get_columns(table)
        return {"connection_id": connection_id, "table": table, "columns": columns}

    @router.get("/api/db/databases")
    async def db_list_databases(connection_id: str) -> dict[str, Any]:
        """获取可用数据库列表（仅 MySQL/PostgreSQL）。"""
        conn = db_state.get(connection_id)
        if not conn:
            raise HTTPException(status_code=404, detail="连接不存在")
        databases = await conn.get_databases()
        return {"connection_id": connection_id, "databases": databases}

    @router.get("/api/db/connections")
    async def db_list_connections() -> dict[str, Any]:
        """列出所有活跃的数据库连接。"""
        return {"connections": db_state.list_connections()}

    # ── SQLite 文件管理 ──

    @router.post("/api/db/sqlite/create")
    async def sqlite_create(body: dict[str, Any]) -> dict[str, Any]:
        """创建新的 SQLite 数据库文件。"""
        name = body.get("name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="数据库名称不能为空")

        mgr = get_sqlite_manager()
        try:
            result = mgr.create_database(name)
        except FileExistsError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"创建失败: {e}")

        return result

    @router.get("/api/db/sqlite/list")
    async def sqlite_list() -> dict[str, Any]:
        """列出所有 SQLite 数据库文件。"""
        mgr = get_sqlite_manager()
        return {"databases": mgr.list_databases()}

    @router.post("/api/db/sqlite/delete")
    async def sqlite_delete(body: dict[str, Any]) -> dict[str, Any]:
        """删除 SQLite 数据库文件。"""
        name = body.get("name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="数据库名称不能为空")

        mgr = get_sqlite_manager()
        try:
            return mgr.delete_database(name)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"删除失败: {e}")

    # ── 建表 ──

    @router.post("/api/db/table/create")
    async def db_create_table(body: dict[str, Any]) -> dict[str, Any]:
        """通过列定义创建表。"""
        conn_id = body.get("connection_id", "")
        table_name = body.get("table_name", "").strip()
        columns = body.get("columns", [])

        if not table_name:
            raise HTTPException(status_code=400, detail="表名不能为空")
        if not columns or not isinstance(columns, list):
            raise HTTPException(status_code=400, detail="列定义不能为空")

        conn = db_state.get(conn_id) if conn_id else db_state.get_active()
        if not conn:
            raise HTTPException(status_code=400, detail="没有活跃的数据库连接")

        try:
            result = await conn.create_table(table_name, columns)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"建表失败: {e}")

        return result

    # ── 表详情 ──

    @router.get("/api/db/describe")
    async def db_describe(connection_id: str, table: str = "") -> dict[str, Any]:
        """获取表详细结构：列、索引、外键、建表 SQL。"""
        conn = db_state.get(connection_id) if connection_id else db_state.get_active()
        if not conn:
            raise HTTPException(status_code=400, detail="没有活跃的数据库连接")

        if table:
            detail = await conn.get_table_detail(table)
            return {"success": True, **detail}
        else:
            tables = await conn.get_tables()
            return {"success": True, "tables": tables}

    # ── 连接历史管理 ──

    @router.post("/api/db/connections/save")
    async def connections_save(body: dict[str, Any]) -> dict[str, Any]:
        """保存连接配置（不含密码）。"""
        store = get_connection_store()
        try:
            return store.save(body)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"保存失败: {e}")

    @router.get("/api/db/connections/list")
    async def connections_list() -> dict[str, Any]:
        """列出所有保存的连接配置。"""
        store = get_connection_store()
        return {"connections": store.list()}

    @router.post("/api/db/connections/delete")
    async def connections_delete(body: dict[str, Any]) -> dict[str, Any]:
        """删除保存的连接配置。"""
        conn_id = body.get("id", "").strip()
        if not conn_id:
            raise HTTPException(status_code=400, detail="连接 ID 不能为空")

        store = get_connection_store()
        try:
            return store.delete(conn_id)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    return router
