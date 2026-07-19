"""数据库连接封装：基于 SQLAlchemy 异步引擎，支持 MySQL / PostgreSQL / SQLite。

功能：
- 异步连接管理（create_async_engine + connection pool）
- SQL 查询执行（自动 LIMIT 追加 + 分页 + 总数统计）
- Schema 浏览（表列表 + 列信息）
- 只读模式检查（仅允许 SELECT / WITH）

关键设计：
- 使用 SQLAlchemy 2.0 异步 API（AsyncEngine + AsyncConnection）
- 通过 inspect() 获取跨数据库兼容的 Schema 信息
- LIMIT 检测使用正则，避免 SQL 解析依赖
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from typing import Any
from urllib.parse import quote_plus

from sqlalchemy import text, inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

logger = logging.getLogger(__name__)

# LIMIT 检测正则（匹配 LIMIT N 或 LIMIT N, M）
_LIMIT_RE = re.compile(r'\bLIMIT\s+\d+', re.IGNORECASE)

# 只读模式允许的语句前缀
_READONLY_PREFIXES = ('SELECT', 'WITH', 'SHOW', 'DESCRIBE', 'EXPLAIN', 'PRAGMA')


class DBConnection:
    """单个数据库连接的封装。"""

    def __init__(
        self,
        db_type: str,
        host: str = "",
        port: int = 0,
        username: str = "",
        password: str = "",
        database: str = "",
        **kwargs: Any,
    ) -> None:
        self.id = f"db-{uuid.uuid4().hex[:8]}"
        self.db_type = db_type  # 'mysql' | 'postgresql' | 'sqlite'
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._database = database
        self._extra = kwargs
        self._engine: AsyncEngine | None = None
        # 表字段缓存：避免重复反射（SHOW CREATE TABLE 远程往返开销）
        self._columns_cache: dict[str, list[dict[str, Any]]] = {}

    def _build_url(self) -> str:
        """根据 db_type 构建 SQLAlchemy 连接 URL。"""
        if self.db_type == "mysql":
            return (
                f"mysql+aiomysql://{quote_plus(self._username)}:{quote_plus(self._password)}"
                f"@{self._host}:{self._port}/{self._database}"
            )
        elif self.db_type == "postgresql":
            return (
                f"postgresql+asyncpg://{quote_plus(self._username)}:{quote_plus(self._password)}"
                f"@{self._host}:{self._port}/{self._database}"
            )
        elif self.db_type == "sqlite":
            # SQLite 使用文件路径作为 database
            return f"sqlite+aiosqlite:///{self._database}"
        else:
            raise ValueError(f"不支持的数据库类型: {self.db_type}")

    async def connect(self) -> None:
        """建立数据库连接（创建异步引擎）。"""
        url = self._build_url()
        engine_kwargs: dict[str, Any] = {"pool_pre_ping": True}
        if self.db_type != "sqlite":
            engine_kwargs["pool_size"] = 5
            engine_kwargs["max_overflow"] = 10

        self._engine = create_async_engine(url, **engine_kwargs)

        # 测试连接是否正常
        async with self._engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def disconnect(self) -> None:
        """关闭数据库连接。"""
        if self._engine:
            await self._engine.dispose()
            self._engine = None
        self._columns_cache.clear()

    async def execute_query(
        self,
        sql: str,
        limit: int = 100,
        offset: int = 0,
        read_only: bool = True,
    ) -> dict[str, Any]:
        """执行 SQL 查询，返回结果。

        Args:
            sql: SQL 语句
            limit: 每页行数（默认 100）
            offset: 偏移量
            read_only: 只读模式（仅允许 SELECT/WITH）

        Returns:
            {columns, rows, total, truncated, execution_time}
        """
        if not self._engine:
            raise RuntimeError("数据库未连接")

        import time
        start = time.time()

        sql_stripped = sql.strip().rstrip(";")

        # 只读模式检查
        if read_only:
            first_word = sql_stripped.split()[0].upper() if sql_stripped.split() else ""
            if first_word not in _READONLY_PREFIXES:
                raise ValueError(
                    f"只读模式下仅允许 {'/'.join(_READONLY_PREFIXES)} 语句，"
                    f"当前语句以 '{first_word}' 开头。请在工具栏切换到写模式。"
                )

        # 检测是否已有 LIMIT
        has_limit = bool(_LIMIT_RE.search(sql_stripped))

        # 如果是 SELECT 且没有 LIMIT，自动追加
        is_select = sql_stripped.upper().startswith(("SELECT", "WITH"))
        if is_select and not has_limit:
            sql_with_limit = f"{sql_stripped} LIMIT {limit} OFFSET {offset}"
        elif is_select and has_limit:
            # 已有 LIMIT，不追加（用户可能想看特定数量）
            sql_with_limit = sql_stripped
        else:
            # 非 SELECT 语句（DDL/DML）
            sql_with_limit = sql_stripped

        async with self._engine.connect() as conn:
            # 执行查询
            result = await conn.execute(text(sql_with_limit))

            # 获取列名
            columns = list(result.keys()) if result.returns_rows else []

            # 获取行数据
            rows = []
            if result.returns_rows:
                for row in result.fetchmany(limit):
                    rows.append(list(row))

            # 获取总行数（仅对 SELECT 语句）
            total = len(rows)
            if is_select and not has_limit:
                try:
                    # 检测 CTE/UNION 等复杂查询，使用不同的 count 策略
                    sql_upper = sql_stripped.upper().lstrip()
                    if sql_upper.startswith("WITH") or "UNION" in sql_upper:
                        count_sql = f"SELECT COUNT(*) FROM ({sql_stripped}) AS _count_sub"
                    else:
                        count_sql = f"SELECT COUNT(*) FROM ({sql_stripped}) AS _count_sub"
                    count_result = await conn.execute(text(count_sql))
                    total = count_result.scalar() or 0
                except Exception:
                    # 某些复杂查询可能不支持子查询包装，用已获取的行数
                    total = len(rows)

            # 对有 LIMIT 的查询，total 至少等于行数
            if has_limit:
                total = max(total, len(rows))

            # 仅对非 SELECT 语句执行 commit
            if not is_select:
                await conn.commit()

        execution_time = round((time.time() - start) * 1000, 2)
        truncated = is_select and not has_limit and total > limit

        return {
            "columns": columns,
            "rows": rows,
            "total": total,
            "truncated": truncated,
            "execution_time": execution_time,
        }

    async def get_tables(self) -> list[dict[str, Any]]:
        """获取当前数据库的所有表和视图。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        def _get_tables(sync_conn):
            inspector = sa_inspect(sync_conn)
            tables = []
            for name in inspector.get_table_names():
                tables.append({"name": name, "type": "table", "comment": ""})
            try:
                for name in inspector.get_view_names():
                    tables.append({"name": name, "type": "view", "comment": ""})
            except Exception:
                pass  # SQLite 可能不支持
            return tables

        async with self._engine.connect() as conn:
            return await conn.run_sync(_get_tables)

    async def get_columns(self, table: str, refresh: bool = False) -> list[dict[str, Any]]:
        """获取指定表的列信息（带缓存，避免重复远程反射）。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        if not refresh and table in self._columns_cache:
            return self._columns_cache[table]

        def _get_columns(sync_conn):
            inspector = sa_inspect(sync_conn)
            columns = inspector.get_columns(table)
            try:
                pk_info = inspector.get_pk_constraint(table)
                pk_columns = set(pk_info.get("column_names", []))
            except Exception:
                pk_columns = set()
            result = []
            for col in columns:
                result.append({
                    "name": col["name"],
                    "type": str(col["type"]),
                    "nullable": col.get("nullable", True),
                    "primary_key": col["name"] in pk_columns,
                    "default": str(col.get("default", "")) if col.get("default") else "",
                    "comment": col.get("comment", "") or "",
                })
            return result

        async with self._engine.connect() as conn:
            cols = await conn.run_sync(_get_columns)
        self._columns_cache[table] = cols
        return cols

    async def get_databases(self) -> list[str]:
        """获取可用数据库列表（仅 MySQL/PostgreSQL）。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        if self.db_type == "sqlite":
            return [self._database]

        async with self._engine.connect() as conn:
            if self.db_type == "mysql":
                result = await conn.execute(text("SHOW DATABASES"))
            elif self.db_type == "postgresql":
                result = await conn.execute(
                    text("SELECT datname FROM pg_database WHERE datistemplate = false")
                )
            else:
                return []
            return [row[0] for row in result]

    async def create_table(self, table_name: str, columns: list[dict]) -> dict:
        """根据列定义创建表。

        Args:
            table_name: 表名
            columns: 列定义列表
                [{ name, type, primary_key, autoincrement, nullable, default, unique }]

        Returns:
            { success, table_name, sql }
        """
        if not self._engine:
            raise RuntimeError("数据库未连接")

        # 生成 DDL
        col_defs = []
        for col in columns:
            parts = [col["name"], col.get("type", "TEXT")]

            if col.get("primary_key"):
                parts.append("PRIMARY KEY")
                if col.get("autoincrement"):
                    parts.append("AUTOINCREMENT")

            if not col.get("nullable", True):
                parts.append("NOT NULL")

            if col.get("unique"):
                parts.append("UNIQUE")

            default = col.get("default")
            if default is not None and default != "":
                # 特殊关键字不加引号
                upper_default = str(default).upper()
                if upper_default in (
                    "CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME",
                    "NULL", "TRUE", "FALSE",
                ):
                    parts.append(f"DEFAULT {default}")
                else:
                    parts.append(f"DEFAULT '{default}'")

            col_defs.append(" ".join(parts))

        sql = f"CREATE TABLE {table_name} (\n  " + ",\n  ".join(col_defs) + "\n)"

        async with self._engine.connect() as conn:
            await conn.execute(text(sql))
            await conn.commit()

        # 清除列缓存，使新表可被后续 get_columns 正确获取
        self._columns_cache.pop(table_name, None)

        logger.info(f"表已创建: {table_name} ({len(columns)} columns)")
        return {"success": True, "table_name": table_name, "sql": sql}

    async def get_indexes(self, table: str) -> list[dict]:
        """获取指定表的索引列表。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        def _get_indexes(sync_conn):
            inspector = sa_inspect(sync_conn)
            try:
                indexes = inspector.get_indexes(table)
                return [
                    {
                        "name": idx.get("name", ""),
                        "columns": idx.get("column_names", []),
                        "unique": idx.get("unique", False),
                    }
                    for idx in indexes
                ]
            except Exception:
                return []

        async with self._engine.connect() as conn:
            return await conn.run_sync(_get_indexes)

    async def get_foreign_keys(self, table: str) -> list[dict]:
        """获取指定表的外键列表。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        def _get_fks(sync_conn):
            inspector = sa_inspect(sync_conn)
            try:
                fks = inspector.get_foreign_keys(table)
                return [
                    {
                        "name": fk.get("name", ""),
                        "constrained_columns": fk.get("constrained_columns", []),
                        "referred_table": fk.get("referred_table", ""),
                        "referred_columns": fk.get("referred_columns", []),
                    }
                    for fk in fks
                ]
            except Exception:
                return []

        async with self._engine.connect() as conn:
            return await conn.run_sync(_get_fks)

    async def get_create_table_sql(self, table: str) -> str:
        """获取原始 CREATE TABLE 语句。"""
        if not self._engine:
            raise RuntimeError("数据库未连接")

        if self.db_type == "sqlite":
            async with self._engine.connect() as conn:
                result = await conn.execute(
                    text(f"SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                    {"name": table},
                )
                row = result.fetchone()
                return row[0] if row else ""
        elif self.db_type == "mysql":
            async with self._engine.connect() as conn:
                result = await conn.execute(text(f"SHOW CREATE TABLE `{table}`"))
                row = result.fetchone()
                return row[1] if row else ""
        elif self.db_type == "postgresql":
            async with self._engine.connect() as conn:
                result = await conn.execute(
                    text("SELECT pg_get_tabledef(:name)"),
                    {"name": table},
                )
                row = result.fetchone()
                return row[0] if row else ""
        return ""

    async def get_table_detail(self, table: str) -> dict:
        """获取表完整详情：列、索引、外键、建表 SQL。"""
        columns = await self.get_columns(table, refresh=True)
        indexes = await self.get_indexes(table)
        foreign_keys = await self.get_foreign_keys(table)
        create_sql = await self.get_create_table_sql(table)
        return {
            "table": table,
            "columns": columns,
            "indexes": indexes,
            "foreign_keys": foreign_keys,
            "create_sql": create_sql,
        }

    @property
    def is_alive(self) -> bool:
        """连接是否存活。"""
        return self._engine is not None

    def summary(self) -> dict[str, Any]:
        """返回连接摘要信息。"""
        return {
            "connection_id": self.id,
            "db_type": self.db_type,
            "host": self._host,
            "port": self._port,
            "username": self._username,
            "database": self._database,
            "alive": self.is_alive,
        }
