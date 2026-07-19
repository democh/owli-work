"""AutoVerifier - 文件修改后自动验证：语法检查 / 类型检查 / lint。

在 Code Agent 修改文件后自动执行验证，确保修改不破坏项目。
验证结果为建议性质（warning），不阻止 Agent 继续操作。
"""
from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# 验证命令超时（秒）
_VERIFY_TIMEOUT = 15


@dataclass
class VerifyResult:
    """验证结果。"""
    passed: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tool_used: str = ""  # 使用的验证工具描述

    @property
    def summary(self) -> str:
        """生成简短摘要。"""
        if self.passed:
            return f"✓ {self.tool_used}" if self.tool_used else "✓ 验证通过"
        err_count = len(self.errors)
        return f"✗ {self.tool_used}: {err_count} 个错误" if self.tool_used else f"✗ {err_count} 个错误"


class AutoVerifier:
    """修改后自动验证：语法检查 / 类型检查 / lint。

    根据文件类型和项目配置选择合适的验证命令：
    - .py -> python -m py_compile / ruff check (如有 ruff)
    - .ts/.tsx -> npx tsc --noEmit (如有 tsconfig)
    - .js/.jsx -> node --check (语法) / eslint (如有)
    - .rs -> cargo check (如有 Cargo.toml)
    - .go -> go vet (如有 go.mod)
    """

    def __init__(self, workspace: str) -> None:
        self._workspace = workspace
        # 缓存项目配置检测结果
        self._has_tsconfig: bool | None = None
        self._has_cargo: bool | None = None
        self._has_gomod: bool | None = None
        self._has_ruff: bool | None = None

    def verify_after_edit(self, file_path: str) -> VerifyResult:
        """根据文件类型执行验证。

        Args:
            file_path: 修改的文件路径（绝对路径）

        Returns:
            VerifyResult 对象
        """
        if not os.path.exists(file_path):
            return VerifyResult(passed=False, errors=[f"文件不存在: {file_path}"])

        ext = os.path.splitext(file_path)[1].lower()

        if ext == '.py':
            return self._verify_python(file_path)
        elif ext in ('.ts', '.tsx'):
            return self._verify_typescript(file_path)
        elif ext in ('.js', '.jsx'):
            return self._verify_javascript(file_path)
        elif ext == '.rs':
            return self._verify_rust(file_path)
        elif ext == '.go':
            return self._verify_go(file_path)
        else:
            return VerifyResult(passed=True, tool_used="(跳过)")

    def _verify_python(self, file_path: str) -> VerifyResult:
        """Python 文件验证：py_compile 语法检查 + ruff lint（可选）。"""
        # 语法检查（始终执行）
        result = self._run_command(
            ["python3", "-m", "py_compile", file_path],
            tool_name="py_compile",
        )
        if not result.passed:
            return result

        # ruff lint（可选，如项目有 ruff）
        if self._check_has_ruff():
            ruff_result = self._run_command(
                ["ruff", "check", "--select=E,F", "--no-fix", file_path],
                tool_name="ruff check",
            )
            if not ruff_result.passed:
                ruff_result.warnings = ruff_result.errors
                ruff_result.errors = []
                ruff_result.passed = True  # ruff 结果降为 warning
                return ruff_result

        result.tool_used = "py_compile"
        return result

    def _verify_typescript(self, file_path: str) -> VerifyResult:
        """TypeScript 文件验证：tsc --noEmit（如有 tsconfig）。"""
        if not self._check_has_tsconfig():
            return VerifyResult(passed=True, tool_used="(无 tsconfig)")

        return self._run_command(
            ["npx", "tsc", "--noEmit", "--pretty", "false"],
            tool_name="tsc --noEmit",
            cwd=self._workspace,
        )

    def _verify_javascript(self, file_path: str) -> VerifyResult:
        """JavaScript 文件验证：node --check 语法验证。"""
        return self._run_command(
            ["node", "--check", file_path],
            tool_name="node --check",
        )

    def _verify_rust(self, file_path: str) -> VerifyResult:
        """Rust 文件验证：cargo check。"""
        if not self._check_has_cargo():
            return VerifyResult(passed=True, tool_used="(无 Cargo.toml)")

        return self._run_command(
            ["cargo", "check", "--message-format=short"],
            tool_name="cargo check",
            cwd=self._workspace,
        )

    def _verify_go(self, file_path: str) -> VerifyResult:
        """Go 文件验证：go vet。"""
        if not self._check_has_gomod():
            return VerifyResult(passed=True, tool_used="(无 go.mod)")

        pkg_dir = os.path.dirname(file_path)
        return self._run_command(
            ["go", "vet", "./..."],
            tool_name="go vet",
            cwd=pkg_dir,
        )

    def _run_command(
        self,
        cmd: list[str],
        tool_name: str,
        cwd: str | None = None,
    ) -> VerifyResult:
        """执行验证命令并解析结果。"""
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=_VERIFY_TIMEOUT,
                cwd=cwd or self._workspace,
            )
            if proc.returncode == 0:
                return VerifyResult(passed=True, tool_used=tool_name)

            # 解析错误输出
            output = (proc.stderr or proc.stdout or "").strip()
            errors = [line for line in output.split('\n') if line.strip()][:10]
            return VerifyResult(passed=False, errors=errors, tool_used=tool_name)

        except subprocess.TimeoutExpired:
            return VerifyResult(
                passed=True,
                warnings=[f"{tool_name} 超时（>{_VERIFY_TIMEOUT}s），跳过"],
                tool_used=tool_name,
            )
        except FileNotFoundError:
            # 工具不可用，静默跳过
            return VerifyResult(passed=True, tool_used=f"({tool_name} 不可用)")
        except Exception as e:
            logger.debug(f"验证命令执行失败: {cmd} -> {e}")
            return VerifyResult(passed=True, tool_used=f"({tool_name} 异常)")

    # ── 项目配置检测（带缓存）──

    def _check_has_tsconfig(self) -> bool:
        if self._has_tsconfig is None:
            self._has_tsconfig = os.path.exists(
                os.path.join(self._workspace, "tsconfig.json")
            )
        return self._has_tsconfig

    def _check_has_cargo(self) -> bool:
        if self._has_cargo is None:
            self._has_cargo = os.path.exists(
                os.path.join(self._workspace, "Cargo.toml")
            )
        return self._has_cargo

    def _check_has_gomod(self) -> bool:
        if self._has_gomod is None:
            self._has_gomod = os.path.exists(
                os.path.join(self._workspace, "go.mod")
            )
        return self._has_gomod

    def _check_has_ruff(self) -> bool:
        if self._has_ruff is None:
            try:
                subprocess.run(
                    ["ruff", "--version"],
                    capture_output=True,
                    timeout=5,
                )
                self._has_ruff = True
            except (FileNotFoundError, subprocess.TimeoutExpired):
                self._has_ruff = False
        return self._has_ruff


# ── 全局单例 ──

_verifier: AutoVerifier | None = None


def get_verifier(workspace: str | None = None) -> AutoVerifier:
    """获取 AutoVerifier 单例。"""
    global _verifier
    if _verifier is None or (workspace and _verifier._workspace != workspace):
        _verifier = AutoVerifier(workspace or os.getcwd())
    return _verifier
