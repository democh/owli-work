#!/usr/bin/env python3
"""从后端 Pydantic 事件模型生成前端 TypeScript 类型定义。

使用方法：
    cd owli-work-server
    python -m owli_work_server.scripts.gen_ts_types > ../owli-work-frontend/src/lib/generated-events.ts

或者通过 API 端点获取 JSON Schema 后用 json-schema-to-typescript 转换：
    curl http://localhost:8000/api/schema/events | npx json-schema-to-typescript
"""
from __future__ import annotations

import sys
from typing import Any, get_args, get_origin, Union
from pydantic import BaseModel

from owli_work_server.web.event_schema import ALL_EVENT_MODELS


def _py_type_to_ts(annotation: Any, optional: bool = False) -> str:
    """将 Python 类型注解转换为 TS 类型字符串。"""
    if annotation is type(None):
        return "null"
    if annotation is str:
        return "string"
    if annotation is int or annotation is float:
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation is Any:
        return "unknown"

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin is list:
        if args:
            return f"{_py_type_to_ts(args[0])}[]"
        return "unknown[]"

    if origin is dict:
        return "Record<string, unknown>"

    # Union (包括 | None 即 Optional)
    if origin is Union:
        # 过滤掉 NoneType
        non_none = [a for a in args if a is not type(None)]
        ts_parts = [_py_type_to_ts(a) for a in non_none]
        if len(args) > len(non_none):
            # 有 Optional
            if len(ts_parts) == 1:
                return f"{ts_parts[0]} | null"
            return f"({' | '.join(ts_parts)}) | null"
        return " | ".join(ts_parts)

    # Literal
    if hasattr(annotation, "__origin__") and annotation.__origin__ is type:
        pass

    # 尝试处理 Literal
    import typing
    if origin is typing.Literal:
        literals = [f"'{a}'" for a in args]
        return " | ".join(literals)

    # 嵌套 BaseModel
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation.__name__

    return "unknown"


def _model_to_ts_interface(model: type[BaseModel]) -> str:
    """将 Pydantic 模型转换为 TS interface。"""
    lines = []
    name = model.__name__
    lines.append(f"export interface {name} {{")

    schema = model.model_json_schema()
    properties = schema.get("properties", {})
    required_fields = set(schema.get("required", []))

    for field_name, field_info in model.model_fields.items():
        # 使用 alias（如 from -> from_）
        json_name = field_info.alias or field_name
        is_required = field_name in required_fields or field_info.is_required()
        ts_type = _py_type_to_ts(field_info.annotation)

        if is_required:
            lines.append(f"  {json_name}: {ts_type}")
        else:
            lines.append(f"  {json_name}?: {ts_type}")

    lines.append("}")
    return "\n".join(lines)


def generate_ts_types() -> str:
    """生成完整的 TS 类型文件内容。"""
    sections = []
    sections.append("/* AUTO-GENERATED from owli_work_server/web/event_schema.py")
    sections.append(" * Do not edit manually. Run: python -m owli_work_server.scripts.gen_ts_types")
    sections.append(" */")
    sections.append("")

    # 生成所有 interface
    for model in ALL_EVENT_MODELS:
        sections.append(_model_to_ts_interface(model))
        sections.append("")

    # 生成联合类型
    event_names = [m.__name__ for m in ALL_EVENT_MODELS]
    sections.append(f"export type ServerEvent = {' | '.join(event_names)}")
    sections.append("")

    return "\n".join(sections)


if __name__ == "__main__":
    ts_content = generate_ts_types()
    sys.stdout.write(ts_content)
    sys.stdout.write("\n")
