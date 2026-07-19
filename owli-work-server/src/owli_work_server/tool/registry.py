"""工具注册表：集中管理工具，提供 schema 列表与统一调用入口。"""
from __future__ import annotations

from typing import Any

from .base import Tool
from .errors import ToolError, argument_error


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        # Opt-3: 动态禁用工具集合
        self._disabled: set[str] = set()

    def register(self, tool: Tool) -> None:
        if not tool.name:
            raise ValueError("Tool.name 不能为空")
        self._tools[tool.name] = tool

    def disable(self, name: str) -> bool:
        """动态禁用工具（不删除实例，仅从 schema/execute 中排除）。"""
        if name in self._tools:
            self._disabled.add(name)
            return True
        return False

    def enable(self, name: str) -> bool:
        """重新启用已禁用的工具。"""
        if name in self._disabled:
            self._disabled.discard(name)
            return True
        return False

    def is_disabled(self, name: str) -> bool:
        return name in self._disabled

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_schemas(self) -> list[dict[str, Any]]:
        return [t.to_openai_schema() for name, t in self._tools.items()
                if name not in self._disabled]

    def list_schemas_subset(self, tool_names: set[str]) -> list[dict[str, Any]]:
        """返回指定工具子集的 schema（用于 Agent 工具过滤）。

        Prefix Cache 优化：按工具名字母序排序，确保相同工具集的 schema
        顺序始终一致，最大化 tools 参数的 prefix cache 命中率。
        工具实例本身不创建副本，只过滤 schema 列表。
        连接状态（Browser/SSH/DB）随 ToolRegistry 实例共享。
        """
        return sorted(
            [t.to_openai_schema() for name, t in self._tools.items()
             if name in tool_names and name not in self._disabled],
            key=lambda s: s.get("function", {}).get("name", "")
        )

    def execute(self, name: str, args: dict[str, Any]) -> str:
        """执行工具并返回字符串结果（向后兼容）。"""
        result, _err = self.execute_ex(name, args)
        return result

    def execute_ex(self, name: str, args: dict[str, Any]) -> tuple[str, ToolError | None]:
        """执行工具，返回 (结果字符串, ToolError或None)。

        优先使用此方法，以获得结构化错误信息（用于 TurnBoard
        洞察分类、重试策略判断等）；同时返回以字符串形式的 result
        保持与 LLM 消费协议共同一致。
        """
        if name in self._disabled:
            err = ToolError(
                error_type="disabled",
                message=f"工具 '{name}' 已被禁用",
                retryable=False,
            )
            return err.to_result_str(), err
        tool = self.get(name)
        if tool is None:
            if name == "chart":
                text = (
                    "Error: 'chart' 不是工具，不要通过工具调用它。\n"
                    "正确用法：在你的文本回复中直接输出 ```chart 代码块（Markdown 语法），"
                    "前端会自动渲染为交互式图表。不要调用任何名为 chart 的工具。"
                )
                return text, None  # 引导性说明，非结构化错误
            err = ToolError(
                error_type="not_found",
                message=f"未找到工具 '{name}'",
                retryable=False,
            )
            return err.to_result_str(), err
        try:
            # 防御：LLM 可能发送 schema 之外的额外参数（如 description），
            # 按 tool.parameters schema 过滤，只保留已声明的参数
            schema_props = tool.parameters.get('properties', {}) if hasattr(tool, 'parameters') else {}
            if schema_props:
                allowed_keys = set(schema_props.keys())
                args = {k: v for k, v in args.items() if k in allowed_keys}
            result = tool.run(**args)
            # 工具内部返回 ToolError 对象时，直接传递结构化信息
            if isinstance(result, ToolError):
                return result.to_result_str(), result
            return result, None
        except TypeError as e:
            err = argument_error(name, str(e))
            return err.to_result_str(), err
        except (KeyboardInterrupt, SystemExit, MemoryError):
            raise  # 不可恢复异常：重新抛出
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).warning(
                f"工具 '{name}' 执行失败: {type(e).__name__}: {e}",
                exc_info=True,
            )
            err = ToolError(
                error_type="execution_failed",
                message=f"执行 '{name}' 失败: {e}",
                retryable=True,
            )
            return err.to_result_str(), err