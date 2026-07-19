# 数据库工具使用指南

数据库工具支持 MySQL / PostgreSQL / SQLite 的连接、查询和管理。

## db_connect
- 连接数据库。支持 MySQL / PostgreSQL / SQLite。
- SQLite 的 database 参数传文件路径（如 /workspace/databases/mydata.db）。

## db_sqlite_create
- 创建新的 SQLite 数据库文件，自动连接。
- 参数 name 为数据库名（不含 .db 扩展名），文件创建在 workspace/databases/ 下。
- 创建后可直接用 db_create_table 建表或 db_query 执行 SQL。

## db_sqlite_list
- 列出 workspace/databases/ 下所有 SQLite 数据库文件。
- 返回文件名、大小、表数量、修改时间。

## db_create_table
- 在已连接的数据库中创建表。支持 MySQL / PostgreSQL / SQLite。
- columns 数组每项含 name/type/primary_key/nullable/default/unique/autoincrement。
- 示例: db_create_table(table_name="users", columns=[{"name":"id","type":"INTEGER","primary_key":true,"autoincrement":true,"nullable":false},{"name":"name","type":"TEXT","nullable":false}])

## db_query
- 执行 SQL 查询。SELECT 自动 LIMIT 100。
- 默认只读模式（仅 SELECT/WITH/SHOW/DESCRIBE/EXPLAIN/PRAGMA）。
- SQLite 建表/插数据等写操作需环境变量 DB_ALLOW_WRITES=true 时可用。

## db_list_tables
- 列出当前数据库所有表和字段信息。

## db_describe
- 获取表详细结构：列定义、索引、外键、原始 CREATE TABLE 语句。
- 传 table 参数返回单表详情，不传返回所有表概览。

## db_list_connections
- 列出当前所有活跃的数据库连接及其信息。

## db_disconnect
- 断开数据库连接。
