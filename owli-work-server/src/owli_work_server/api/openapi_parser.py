"""OpenAPI/Swagger 文档解析器。

支持 OpenAPI 3.x 和 Swagger 2.0，JSON 和 YAML 格式。
将每个 operation 转换为 ApiRequest。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# HTTP 方法列表
_HTTP_METHODS = ("get", "post", "put", "delete", "patch", "head", "options")


def _parse_content(content: str, fmt: str) -> dict:
    """解析 JSON 或 YAML 内容。"""
    if fmt == "yaml":
        try:
            import yaml
            return yaml.safe_load(content)
        except ImportError:
            raise ValueError("pyyaml 未安装，无法解析 YAML 格式")
        except Exception as e:
            raise ValueError(f"YAML 解析失败: {e}")
    else:
        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 解析失败: {e}")


def _detect_format(content: str) -> str:
    """自动检测格式：尝试 JSON，失败则按 YAML 处理。"""
    try:
        json.loads(content)
        return "json"
    except (json.JSONDecodeError, TypeError):
        return "yaml"


def _resolve_ref(spec: dict, ref: str) -> dict | None:
    """解析 $ref 引用。

    支持 '#/components/schemas/xxx' 和 '#/definitions/xxx' 格式。
    """
    if not ref or not ref.startswith("#/"):
        return None
    parts = ref.lstrip("#/").split("/")
    current: Any = spec
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current if isinstance(current, dict) else None


def _resolve_parameters(spec: dict, params: list) -> list[dict]:
    """解析参数列表中的 $ref 引用。"""
    resolved = []
    for param in params:
        if "$ref" in param:
            ref_data = _resolve_ref(spec, param["$ref"])
            if ref_data:
                resolved.append(ref_data)
        else:
            resolved.append(param)
    return resolved


def _merge_parameters(path_params: list, operation_params: list) -> list[dict]:
    """合并 path 级和 operation 级参数。

    同名同位置的参数以 operation 级为准。
    """
    seen = set()
    merged = []
    # operation 级优先
    for p in operation_params + path_params:
        key = (p.get("name", ""), p.get("in", ""))
        if key not in seen:
            seen.add(key)
            merged.append(p)
    return merged


def _build_request_from_operation(
    spec: dict,
    method: str,
    path: str,
    operation: dict,
    path_params: list,
) -> dict:
    """从 OpenAPI operation 构建 ApiRequest。"""
    # 合并参数
    op_params = operation.get("parameters", [])
    all_params = _merge_parameters(path_params, op_params)
    all_params = _resolve_parameters(spec, all_params)

    # 分离 query 参数和 header 参数
    query_params: dict[str, str] = {}
    headers: dict[str, str] = {}
    for param in all_params:
        param_in = param.get("in", "")
        param_name = param.get("name", "")
        if param_in == "query":
            # 如果有 schema default 或 example，使用它
            schema = param.get("schema", {})
            default_val = schema.get("default", "")
            example = param.get("example", schema.get("example", ""))
            query_params[param_name] = str(default_val or example)
        elif param_in == "header":
            schema = param.get("schema", {})
            default_val = schema.get("default", "")
            example = param.get("example", schema.get("example", ""))
            headers[param_name] = str(default_val or example)

    # 请求体
    body_config: dict = {"type": "none", "content": ""}
    request_body = operation.get("requestBody")
    if request_body:
        if "$ref" in request_body:
            request_body = _resolve_ref(spec, request_body["$ref"]) or {}
        content = request_body.get("content", {})
        # 优先 JSON
        if "application/json" in content:
            media_type = content["application/json"]
            schema = media_type.get("schema", {})
            # 生成示例 JSON
            example = media_type.get("example")
            if example:
                body_config = {"type": "json", "content": json.dumps(example, ensure_ascii=False, indent=2)}
            elif schema:
                example_json = _generate_example_from_schema(spec, schema)
                body_config = {"type": "json", "content": json.dumps(example_json, ensure_ascii=False, indent=2)}
        elif "application/x-www-form-urlencoded" in content:
            media_type = content["application/x-www-form-urlencoded"]
            schema = media_type.get("schema", {})
            example_obj = _generate_example_from_schema(spec, schema)
            body_config = {"type": "form", "content": json.dumps(example_obj, ensure_ascii=False)}
        elif "text/plain" in content:
            body_config = {"type": "text", "content": ""}

    # 生成名称
    summary = operation.get("summary", "")
    operation_id = operation.get("operationId", "")
    if summary:
        name = f"{method.upper()} {path} - {summary}"
    elif operation_id:
        name = operation_id
    else:
        name = f"{method.upper()} {path}"

    # URL：保留 path 模板（如 /users/{id}），用户可手动替换
    url = path

    # 提取 tags 用于分组
    tags = operation.get("tags", [])

    return {
        "folder_id": None,
        "name": name,
        "method": method.upper(),
        "url": url,
        "headers": headers,
        "params": query_params,
        "body": body_config,
        "auth": {"type": "none"},
        "extractors": [],
        "assertions": [],
        "tags": tags,
    }


def _generate_example_from_schema(spec: dict, schema: dict, depth: int = 0) -> Any:
    """从 JSON Schema 生成示例数据。"""
    if depth > 5:
        return None

    if "$ref" in schema:
        schema = _resolve_ref(spec, schema["$ref"]) or {}

    # allOf / oneOf / anyOf 处理
    if "allOf" in schema:
        merged: dict = {}
        for sub in schema["allOf"]:
            sub_example = _generate_example_from_schema(spec, sub, depth + 1)
            if isinstance(sub_example, dict):
                merged.update(sub_example)
        return merged

    if "example" in schema:
        return schema["example"]

    schema_type = schema.get("type", "string")
    if schema_type == "object" or "properties" in schema:
        result = {}
        for prop_name, prop_schema in schema.get("properties", {}).items():
            result[prop_name] = _generate_example_from_schema(spec, prop_schema, depth + 1)
        return result
    elif schema_type == "array":
        item_schema = schema.get("items", {})
        return [_generate_example_from_schema(spec, item_schema, depth + 1)]
    elif schema_type == "string":
        enum = schema.get("enum")
        if enum:
            return enum[0]
        fmt = schema.get("format", "")
        if fmt == "date":
            return "2024-01-01"
        elif fmt == "date-time":
            return "2024-01-01T00:00:00Z"
        elif fmt == "email":
            return "user@example.com"
        elif fmt == "uuid":
            return "00000000-0000-0000-0000-000000000000"
        return "string"
    elif schema_type == "integer":
        return schema.get("default", 0)
    elif schema_type == "number":
        return schema.get("default", 0.0)
    elif schema_type == "boolean":
        return schema.get("default", True)
    return None


def parse_openapi(content: str, fmt: str = "auto") -> list[dict]:
    """解析 OpenAPI/Swagger 文档，返回 ApiRequest 列表。

    Args:
        content: OpenAPI 文档内容（JSON 或 YAML 字符串）
        fmt: 格式，'json' / 'yaml' / 'auto'（自动检测）

    Returns:
        ApiRequest 字典列表

    Raises:
        ValueError: 解析失败
    """
    if not content or not content.strip():
        raise ValueError("文档内容为空")

    if fmt == "auto":
        fmt = _detect_format(content)

    spec = _parse_content(content, fmt)

    # 检查是否为有效的 OpenAPI/Swagger 文档
    if "openapi" not in spec and "swagger" not in spec and "paths" not in spec:
        raise ValueError("文档格式不正确：缺少 openapi/swagger 或 paths 字段")

    paths = spec.get("paths", {})
    requests: list[dict] = []

    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue

        # path 级参数
        path_params = _resolve_parameters(spec, path_item.get("parameters", []))

        # 遍历每个 HTTP 方法
        for method in _HTTP_METHODS:
            if method not in path_item:
                continue
            operation = path_item[method]
            if not isinstance(operation, dict):
                continue
            try:
                req = _build_request_from_operation(spec, method, path, operation, path_params)
                requests.append(req)
            except Exception as e:
                logger.warning(f"解析 {method.upper()} {path} 失败: {e}")
                continue

    logger.info(f"OpenAPI 解析完成: {len(requests)} 个请求")
    return requests
