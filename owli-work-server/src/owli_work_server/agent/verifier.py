"""变更自动验证器。

Agent 编辑文件后自动运行 lint/类型检查，
诊断结果反馈给 Agent，修复预算 Max Retries = 3。
"""
from __future__ import annotations

import logging
import os
import subprocess
from typing import Any

logger = logging.getLogger(__name__)

# 最大自动修复重试次数
MAX_RETRIES = 3


class ChangeVerifier:
    """变更验证器。

    Agent 编辑文件后，自动运行对应的 lint/类型检查工具，
    将诊断结果反馈给 Agent 进行自动修复。
    """

    def __init__(self, workspace: str) -> None:
        self._workspace = workspace
        self._retry_count: dict[str, int] = {}  # file_path -> retry count

    def set_workspace(self, workspace: str) -> None:
        self._workspace = workspace

    def verify(self, file_path: str) -> dict[str, Any]:
        """验证文件变更。

        Args:
            file_path: 变更的文件路径

        Returns:
            dict with:
            - passed: bool
            - diagnostics: list of {line, col, message, severity}
            - tool: str (lint tool name)
            - retries: int (current retry count)
            - can_retry: bool
        """
        full_path = file_path
        if not os.path.isabs(full_path):
            full_path = os.path.join(self._workspace, file_path)

        if not os.path.exists(full_path):
            return {"passed": False, "error": "文件不存在", "diagnostics": []}

        ext = os.path.splitext(full_path)[1].lower()

        # 根据文件类型选择验证工具
        if ext == ".py":
            result = self._run_python_checks(full_path)
        elif ext in (".ts", ".tsx"):
            result = self._run_tsc_checks(full_path)
        elif ext in (".js", ".jsx"):
            result = self._run_eslint_checks(full_path)
        else:
            # 不支持的文件类型，直接通过
            return {"passed": True, "diagnostics": [], "tool": "none", "retries": 0, "can_retry": False}

        # 更新重试计数
        retries = self._retry_count.get(file_path, 0)
        if not result["passed"]:
            retries += 1
            self._retry_count[file_path] = retries
            result["retries"] = retries
            result["can_retry"] = retries < MAX_RETRIES
        else:
            # 验证通过，重置计数
            self._retry_count.pop(file_path, None)
            result["retries"] = 0
            result["can_retry"] = False

        return result

    def _run_python_checks(self, file_path: str) -> dict[str, Any]:
        """运行 Python lint + 类型检查。"""
        diagnostics: list[dict[str, Any]] = []

        # ruff lint
        try:
            result = subprocess.run(
                ["ruff", "check", "--output-format=json", file_path],
                capture_output=True, text=True, timeout=10,
                cwd=self._workspace,
            )
            if result.returncode != 0 and result.stdout:
                import json
                issues = json.loads(result.stdout)
                for issue in issues:
                    diagnostics.append({
                        "line": issue.get("location", {}).get("row", 0),
                        "col": issue.get("location", {}).get("column", 0),
                        "message": issue.get("message", ""),
                        "severity": "error" if issue.get("code", "").startswith("E") else "warning",
                        "code": issue.get("code", ""),
                    })
        except FileNotFoundError:
            # ruff 未安装，跳过
            pass
        except Exception as e:
            logger.debug(f"ruff 检查失败: {e}")

        # mypy 类型检查（可选）
        try:
            result = subprocess.run(
                ["mypy", "--no-error-summary", "--column-numbers", file_path],
                capture_output=True, text=True, timeout=15,
                cwd=self._workspace,
            )
            if result.returncode != 0 and result.stdout:
                for line in result.stdout.strip().split("\n"):
                    if ":" in line:
                        parts = line.split(":", 3)
                        if len(parts) >= 4:
                            diagnostics.append({
                                "line": int(parts[1]) if parts[1].isdigit() else 0,
                                "col": int(parts[2]) if parts[2].strip().isdigit() else 0,
                                "message": parts[3].strip(),
                                "severity": "error",
                                "code": "mypy",
                            })
        except FileNotFoundError:
            pass
        except Exception:
            pass

        return {
            "passed": len(diagnostics) == 0,
            "diagnostics": diagnostics,
            "tool": "ruff+mypy",
        }

    def _run_tsc_checks(self, file_path: str) -> dict[str, Any]:
        """运行 TypeScript 类型检查。"""
        diagnostics: list[dict[str, Any]] = []

        try:
            result = subprocess.run(
                ["npx", "tsc", "--noEmit", "--pretty", "false", file_path],
                capture_output=True, text=True, timeout=30,
                cwd=self._workspace,
            )
            if result.returncode != 0 and result.stdout:
                for line in result.stdout.strip().split("\n"):
                    if "(" in line and ")" in line:
                        # 格式: file(line,col): error TSxxxx: message
                        import re
                        m = re.match(r".+\((\d+),(\d+)\):\s*(.+)", line)
                        if m:
                            diagnostics.append({
                                "line": int(m.group(1)),
                                "col": int(m.group(2)),
                                "message": m.group(3),
                                "severity": "error" if "error" in line.lower() else "warning",
                                "code": "tsc",
                            })
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.debug(f"tsc 检查失败: {e}")

        return {
            "passed": len(diagnostics) == 0,
            "diagnostics": diagnostics,
            "tool": "tsc",
        }

    def _run_eslint_checks(self, file_path: str) -> dict[str, Any]:
        """运行 ESLint 检查。"""
        diagnostics: list[dict[str, Any]] = []

        try:
            result = subprocess.run(
                ["npx", "eslint", "--format=json", file_path],
                capture_output=True, text=True, timeout=15,
                cwd=self._workspace,
            )
            if result.stdout:
                import json
                data = json.loads(result.stdout)
                for file_data in data:
                    for msg in file_data.get("messages", []):
                        diagnostics.append({
                            "line": msg.get("line", 0),
                            "col": msg.get("column", 0),
                            "message": msg.get("message", ""),
                            "severity": "error" if msg.get("severity", 1) == 2 else "warning",
                            "code": msg.get("ruleId", ""),
                        })
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.debug(f"eslint 检查失败: {e}")

        return {
            "passed": len(diagnostics) == 0,
            "diagnostics": diagnostics,
            "tool": "eslint",
        }

    def reset(self, file_path: str | None = None) -> None:
        """重置重试计数。"""
        if file_path:
            self._retry_count.pop(file_path, None)
        else:
            self._retry_count.clear()

    def format_diagnostics(self, result: dict[str, Any]) -> str:
        """格式化诊断结果为 Agent 可读文本。"""
        if result.get("passed"):
            return "✓ 验证通过"

        diagnostics = result.get("diagnostics", [])
        if not diagnostics:
            return "✓ 验证通过（无诊断信息）"

        lines = [f"✗ 验证失败 ({result.get('tool', '?')}) - {len(diagnostics)} 个问题:"]
        for d in diagnostics[:20]:  # 最多显示 20 条
            lines.append(
                f"  L{d.get('line', 0)}:{d.get('col', 0)} "
                f"[{d.get('severity', '?')}] {d.get('message', '')}"
            )
        if len(diagnostics) > 20:
            lines.append(f"  ... 还有 {len(diagnostics) - 20} 个问题")

        retries = result.get("retries", 0)
        if result.get("can_retry"):
            lines.append(f"\n修复重试: {retries}/{MAX_RETRIES}（可继续修复）")
        else:
            lines.append(f"\n修复重试已达上限 ({MAX_RETRIES})，请手动检查")

        return "\n".join(lines)


# ── 全局单例 ──

_verifier: ChangeVerifier | None = None


def get_verifier() -> ChangeVerifier:
    global _verifier
    if _verifier is None:
        _verifier = ChangeVerifier(os.getcwd())
    return _verifier


def init_verifier(workspace: str) -> ChangeVerifier:
    global _verifier
    _verifier = ChangeVerifier(workspace)
    return _verifier
