# SSH 工具使用指南

SSH 工具支持远程服务器的连接、命令执行和管理，支持同时连接多台服务器。

## ssh_connect
- 连接远程 SSH 服务器。支持密码和密钥认证。
- 连接成功后可使用 ssh_exec 执行命令。
- 支持同时连接多台服务器，每个连接有独立的 session_id。
- 参数：host（必填）、port（默认22）、username（默认root）、password 或 key_path（二选一）。

## ssh_exec
- 在已连接的 SSH 会话中执行命令，返回 stdout、stderr 和 exit_code。
- 每条命令独立执行（非交互式），适合运行部署脚本、查看日志、管理服务等。
- 可通过 session_id 指定在哪个会话中执行（可选，默认用活跃会话）。
- 输出过长会被截断（stdout/stderr 各 8000 字符）。

## ssh_list_connections
- 查询已保存的 SSH 连接历史列表。
- 返回所有曾经连接过并保存的 SSH 服务器信息。
- 可用于查看有哪些可用的 SSH 服务器，然后选择目标调用 ssh_connect。

## ssh_disconnect
- 断开指定或全部 SSH 连接并释放资源。
- 可传 session_id 指定断开特定会话，不传则断开当前活跃会话。
