# API 测试工具使用指南

API 工具支持接口测试项目的管理和请求执行，类似 Postman 的功能。

## api_list_projects
- 列出所有 API 测试项目。
- 返回项目 ID、名称、描述等基本信息。

## api_get_project
- 获取指定项目的详细信息，包括其中定义的所有请求。
- 参数：project_id 或 project_name。

## api_list_requests
- 列出指定项目下的所有 API 请求定义。
- 返回请求的名称、方法、URL、请求头、请求体等信息。

## api_list_environments
- 列出指定项目的环境配置（如 dev/staging/prod）。
- 每个环境包含变量键值对，用于请求中的变量替换。

## api_execute_request
- 执行单个 API 请求。
- 参数：request_name 或 request_id，可选 environment 指定环境。
- 返回响应状态码、响应头、响应体等信息。

## api_run_sequence
- 按顺序执行多个 API 请求（请求序列）。
- 适合需要链式调用的场景（如先登录再获取数据）。
- 前一个请求的响应可作为后一个请求的变量输入。
