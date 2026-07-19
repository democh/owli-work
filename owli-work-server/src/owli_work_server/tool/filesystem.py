"""文件系统工具：读取、写入、编辑文件，以及路径安全检测。"""
from __future__ import annotations

import contextvars
import difflib
import os
from pathlib import Path
from typing import Any, Callable

from .base import Tool
from .errors import file_not_found_error


# ── Diff 统计 ──────────────────────────────────────

def _compute_diff_stats(old_text: str, new_text: str) -> tuple[int, int]:
    """计算两个文本间的行级增删统计（added, deleted）。

    使用 difflib.unified_diff 遍历差异行，统计以 '+'/'-' 开头的行数
    （排除 '+++'/'---' 文件头）。
    """
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    added = 0
    deleted = 0
    for line in difflib.unified_diff(old_lines, new_lines, lineterm=""):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            deleted += 1
    return added, deleted


def _generate_unified_diff(old_text: str, new_text: str, path: str) -> str:
    """生成 unified diff 格式的文本（与 git diff 输出格式一致）。

    用于前端渲染 diff 视图，以及 Code Agent 中给模型反馈实际变更。
    最大返回 50 行 diff，超过截断，避免撑爆上下文。
    """
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff_lines = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
    ))
    if not diff_lines:
        return ""
    max_lines = 50
    if len(diff_lines) > max_lines:
        diff_lines = diff_lines[:max_lines]
        diff_lines.append(f"\n... [差异过长，已截断，完整变更请用 git_diff 查看]")
    return "\n".join(line.rstrip() for line in diff_lines)


# ── 文件事件回调（供 Web 层注册，将工具操作事件推送到前端）──

_on_file_event: Callable[[dict[str, Any]], None] | None = None


def set_file_event_callback(cb: Callable[[dict[str, Any]], None] | None) -> None:
    """注册文件事件回调（由 web/app.py 在 WebSocket 建立时调用）。"""
    global _on_file_event
    _on_file_event = cb


def _emit_file_event(event: dict[str, Any]) -> None:
    """发射文件事件：优先按当前 session_id 通过事件总线路由（连接级隔离），
    仅在无会话上下文（如 CLI）时回退到已注册的全局回调。
    """
    from ..core import get_event_hub, session_context
    sid = session_context.get_current()
    if sid:
        get_event_hub().emit(sid, event)
        return
    if _on_file_event:
        try:
            _on_file_event(event)
        except Exception:
            pass  # 回调失败不影响工具执行


# ── 语言检测（基于扩展名）──

_EXT_TO_LANG: dict[str, str] = {
    # Python
    ".py": "python", ".pyw": "python", ".pyi": "python",
    # JavaScript / TypeScript
    ".ts": "typescript", ".tsx": "typescript",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    # 配置 / 数据格式
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".ini": "ini", ".cfg": "ini", ".conf": "ini",
    ".md": "markdown", ".markdown": "markdown",
    ".sql": "sql", ".graphql": "graphql", ".gql": "graphql",
    # Web 前端
    ".html": "html", ".htm": "html", ".xhtml": "html",
    ".css": "css", ".scss": "scss", ".sass": "scss", ".less": "less",
    ".vue": "html", ".svelte": "html", ".astro": "html",
    ".xml": "xml", ".svg": "xml",
    # Go
    ".go": "go",
    # Rust
    ".rs": "rust",
    # Java
    ".java": "java",
    # C / C++
    ".c": "c", ".h": "c",
    ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp",
    # C#
    ".cs": "csharp", ".csx": "csharp",
    # Shell
    ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".fish": "shell",
    # Ruby
    ".rb": "ruby", ".rake": "ruby", ".gemspec": "ruby",
    # PHP
    ".php": "php", ".phtml": "php", ".php5": "php",
    # Swift / Kotlin
    ".swift": "swift", ".kt": "kotlin", ".kts": "kotlin",
    # Dart
    ".dart": "dart",
    # Lua
    ".lua": "lua",
    # Scala
    ".scala": "scala", ".sbt": "scala",
    # Groovy
    ".groovy": "groovy", ".gradle": "groovy",
    # PowerShell
    ".ps1": "powershell", ".psm1": "powershell",
    # Docker / CI
    "Dockerfile": "dockerfile",
    ".dockerfile": "dockerfile",
    ".makefile": "makefile", ".mk": "makefile",
    ".cmake": "cmake",
    # Nginx
    ".nginx": "nginx",
    # 纯文本
    ".txt": "plaintext", ".log": "plaintext",
    ".properties": "properties", ".env": "properties",
}


def detect_language(path: str) -> str:
    """根据文件扩展名检测语言标识（供 Monaco Editor 使用）。"""
    p = Path(path)
    name = p.name.lower()
    ext = p.suffix.lower()
    # 先检查完整文件名（如 Dockerfile）
    if name in _EXT_TO_LANG:
        return _EXT_TO_LANG[name]
    return _EXT_TO_LANG.get(ext, "plaintext")


def is_markdown_file(path: str) -> bool:
    """判断是否为 Markdown 文件。"""
    return Path(path).suffix.lower() in (".md", ".markdown")


# ── 共享常量与工具函数 ────────────────────────────────────────────

# 常见二进制扩展名，操作前做快速过滤
_BINARY_EXTENSIONS = frozenset({
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp",
    ".zip", ".tar", ".gz", ".bz2", ".7z", ".rar",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx",
    ".woff", ".woff2", ".ttf", ".eot",
    ".mp3", ".mp4", ".avi", ".mov", ".wav",
})

# 工作空间引用（由 set_workspace 设置）
# 使用 contextvars 实现线程/协程隔离：并行任务各自拥有独立工作目录，
# 避免全局可变状态在并发执行时互相覆盖。
_workspace_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "workspace_root", default=None,
)
# 外层共享工作空间根（读操作的安全边界）：
# 允许读取 shared/ 共享区与上游产出；写操作仍限制在当前工作空间。
_workspace_bound_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "workspace_bound", default=None,
)


def set_workspace(workspace: str, root: str | None = None) -> None:
    """设置当前上下文的工作空间根路径，供路径遍历防护使用。

    Args:
        workspace: 当前任务的工作空间（写操作基准与相对路径解析基准）
        root: 外层共享根（读操作安全边界）；为 None 时与 workspace 相同

    基于 contextvars 隔离：仅影响当前线程/协程上下文，不污染其他并行任务。
    """
    real_ws = os.path.realpath(workspace)
    _workspace_ctx.set(real_ws)
    _workspace_bound_ctx.set(os.path.realpath(root) if root else real_ws)


def get_workspace_root() -> str | None:
    """读取当前上下文的工作空间根路径（未设置时返回 None）。"""
    return _workspace_ctx.get()


def get_workspace_bound() -> str | None:
    """读取当前上下文读操作的安全边界（外层共享根，回退到工作空间）。"""
    return _workspace_bound_ctx.get() or _workspace_ctx.get()


def check_path_safety(path: str, allow_root: bool = False) -> str | None:
    """路径遍历防护：确保路径在工作空间内。返回 None 表示安全。

    allow_root=True 时边界放宽到外层共享根（读操作可访问 shared/ 与上游产出），
    否则限制在当前工作空间（写操作隔离）。
    """
    boundary = get_workspace_bound() if allow_root else get_workspace_root()
    if boundary is None:
        return None  # 未设置工作空间时不限制
    real = os.path.realpath(path)
    if real.startswith(boundary + os.sep) or real == boundary:
        return None
    # 允许临时目录（兼容 macOS /private/tmp）— 仅在显式启用时
    if os.getenv("ALLOW_TMP_ACCESS", "false").lower() in ("1", "true", "yes"):
        tmp_dirs = ["/tmp", "/var/tmp", "/private/tmp", "/private/var/tmp"]
        if any(real.startswith(t) for t in tmp_dirs):
            return None
    return f"Error: 路径超出工作空间边界，拒绝访问: {path}"


def is_binary_file(path: Path) -> bool:
    """快速判断文件是否为二进制：先查扩展名，再读前 1KB 检测 NUL 字节。"""
    if path.suffix.lower() in _BINARY_EXTENSIONS:
        return True
    try:
        with open(path, "rb") as f:
            chunk = f.read(1024)
        return b"\x00" in chunk
    except OSError:
        return False


def _try_stage_change(path: str, new_content: str, change_type: str = "edit") -> str | None:
    """尝试暂存变更（suggest 模式下）。

    Returns:
        None 表示直接写入（非 suggest 模式）；
        str 表示已暂存，返回提示信息给 Agent。
    """
    try:
        from ..sandbox import should_stage_file_change, get_pending_manager
        if not should_stage_file_change():
            return None
        change = get_pending_manager().stage_change(
            file_path=path,
            new_content=new_content,
            change_type=change_type,
        )
        return (
            f"变更已暂存等待用户审批 (id={change.id})。"
            f"用户可以在审查面板中 Accept 或 Reject 此变更。"
        )
    except Exception:
        # 暂存失败，回退到直接写入
        return None


# ── 文件工具类 ────────────────────────────────────────────────────

class ReadFileTool(Tool):
    name = "read_file"
    description = (
        "读取指定路径文件的文本内容，可选指定起止行号读取片段。路径相对于工作空间。"
        "未指定 end_line 时最多读取 2000 行，超出会截断；读大文件请先用 grep 定位再按行号读取。"
    )
    # 未显式指定 end_line 时的默认最大读取行数（防止超大文件爆 token）
    _DEFAULT_MAX_LINES = 2000
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "文件路径（相对于工作空间）"},
            "start_line": {
                "type": "integer",
                "description": "起始行号（1-based），不传则从第1行开始",
            },
            "end_line": {
                "type": "integer",
                "description": "结束行号（1-based，包含），不传则读到末尾",
            },
        },
        "required": ["path"],
    }

    def run(self, path: str, start_line: int | None = None, end_line: int | None = None) -> str:  # type: ignore[override]
        # 相对路径解析：优先当前工作空间（workspace 根）；不存在时回退到外层共享根
        # （读取上游产出或 skills/ 技能资源）
        workspace_root = get_workspace_root()
        if os.path.isabs(path):
            full_path = path
        elif workspace_root:
            candidate = os.path.join(workspace_root, path)
            if os.path.exists(candidate):
                full_path = candidate
            else:
                bound = get_workspace_bound()
                root_candidate = os.path.join(bound, path) if bound else candidate
                full_path = root_candidate if os.path.exists(root_candidate) else candidate
        else:
            full_path = path

        safety_err = check_path_safety(full_path, allow_root=True)
        if safety_err:
            return safety_err
        p = Path(full_path)
        if not p.exists():
            return file_not_found_error(path).to_result_str()
        if not p.is_file():
            return f"Error: 不是文件: {path} (实际路径: {full_path})"
        if is_binary_file(p):
            return f"Error: 文件为二进制格式，无法读取文本内容: {path}"
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        total = len(lines)
        s = max(1, start_line or 1)
        if s > total:
            return f"Error: 起始行 {s} 超出文件总行数 {total}"
        # 大文件兜底：未显式指定 end_line 时最多读 _DEFAULT_MAX_LINES 行
        truncated = False
        if end_line is None:
            e = min(total, s - 1 + self._DEFAULT_MAX_LINES)
            if e < total:
                truncated = True
        else:
            e = min(total, end_line)
        selected = lines[s - 1 : e]
        numbered = [f"{i:>6}→{line}" for i, line in enumerate(selected, start=s)]
        if truncated:
            numbered.append(
                f"...[已截断：共 {total} 行，仅显示 {s}-{e} 行。传入 start_line/end_line 读取其余部分]"
            )

        _emit_file_event({
            "type": "file_opened",
            "path": path,
            "editor_type": "md" if is_markdown_file(path) else "code",
        })
        return "\n".join(numbered)


class WriteFileTool(Tool):
    name = "write_file"
    description = "向指定路径写入完整文本内容（不存在则创建父目录，存在则覆盖）。路径相对于工作空间。"
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "目标文件路径（相对于工作空间）"},
            "content": {"type": "string", "description": "要写入的完整文本"},
        },
        "required": ["path", "content"],
    }

    def run(self, path: str, content: str) -> str:  # type: ignore[override]
        # Bug-fix: 将相对路径转换为相对于 workspace 的绝对路径
        workspace_root = get_workspace_root()
        if workspace_root and not os.path.isabs(path):
            full_path = os.path.join(workspace_root, path)
        else:
            full_path = path
        
        safety_err = check_path_safety(full_path)
        if safety_err:
            return safety_err
        p = Path(full_path)
        existed = p.exists()

        # suggest 模式：暂存变更而非直接写入
        stage_msg = _try_stage_change(path, content, "create" if not existed else "edit")
        if stage_msg is not None:
            return stage_msg

        # 读取旧内容用于 diff 统计（覆盖场景）
        old_content = p.read_text(encoding="utf-8", errors="replace") if existed else ""
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

        # 计算 diff 统计
        if existed:
            added, deleted = _compute_diff_stats(old_content, content)
            diff_tag = f"  [+{added}/-{deleted} 行]"
        else:
            added = len(content.splitlines())
            deleted = 0
            diff_tag = f"  [+{added} 行]"

        _emit_file_event({
            "type": "file_written",
            "path": path,  # 返回原始路径给用户
            "created": not existed,  # True=新建文件，False=覆盖已有
            "added": added,
            "deleted": deleted,
        })

        # 发射结构化 file_change 事件（包含 unified diff，供前端渲染）
        diff_text = _generate_unified_diff(old_content, content, path) if existed else ""
        _emit_file_event({
            "type": "file_change",
            "path": path,
            "operation": "create" if not existed else "edit",
            "diff": diff_text,
            "additions": added,
            "deletions": deleted,
        })

        # 发射 file_ready 事件，使前端创建 file block 并聚合到交付列表（FileDeliverList）
        _emit_file_event({
            "type": "file_ready",
            "path": path,
            "filename": os.path.basename(path),
            "size": os.path.getsize(full_path),
            "description": "新建文件" if not existed else "覆盖文件",
        })
        return f"已写入 {len(content)} 字符 -> {path}{diff_tag}"


class EditFileTool(Tool):
    name = "edit_file"
    description = (
        "在文件中精确替换文本片段（基于 old_text 唯一匹配）。适合局部修改，避免整体覆盖。"
        "支持单处替换（old_text/new_text）或一次调用完成多处替换（edits 数组）。路径相对于工作空间。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "目标文件路径（相对于工作空间）"},
            "old_text": {
                "type": "string",
                "description": "要被替换的原文，必须与文件内容精确匹配（含缩进空格换行）。单处替换时使用",
            },
            "new_text": {
                "type": "string",
                "description": "替换后的新文本。单处替换时使用",
            },
            "replace_all": {
                "type": "boolean",
                "description": "是否替换全部匹配项，默认 false 仅替换第一处",
            },
            "edits": {
                "type": "array",
                "description": "多处替换列表（优先于 old_text/new_text）。按顺序依次应用，一次写入。",
                "items": {
                    "type": "object",
                    "properties": {
                        "old_text": {"type": "string", "description": "要被替换的原文（精确匹配）"},
                        "new_text": {"type": "string", "description": "替换后的新文本"},
                        "replace_all": {"type": "boolean", "description": "是否替换全部匹配，默认 false"},
                    },
                    "required": ["old_text", "new_text"],
                },
            },
        },
        "required": ["path"],
    }

    def run(  # type: ignore[override]
        self,
        path: str,
        old_text: str | None = None,
        new_text: str | None = None,
        replace_all: bool = False,
        edits: list[dict[str, Any]] | None = None,
    ) -> str:
        # Bug-fix: 将相对路径转换为相对于 workspace 的绝对路径
        workspace_root = get_workspace_root()
        if workspace_root and not os.path.isabs(path):
            full_path = os.path.join(workspace_root, path)
        else:
            full_path = path

        safety_err = check_path_safety(full_path)
        if safety_err:
            return safety_err
        p = Path(full_path)
        if not p.is_file():
            return file_not_found_error(path, suggestion="use list_dir to check if the file exists, or check the path spelling").to_result_str()
        if is_binary_file(p):
            return f"Error: 文件为二进制格式，不支持文本替换: {path}"

        # 归一化为统一的编辑列表：edits 优先，否则回退单处 old_text/new_text
        if edits:
            edit_list = edits
        elif old_text is not None and new_text is not None:
            edit_list = [{"old_text": old_text, "new_text": new_text, "replace_all": replace_all}]
        else:
            return "Error: 需提供 old_text/new_text，或 edits 数组"

        content = p.read_text(encoding="utf-8", errors="replace")
        original_content = content  # 保存原始内容用于 diff 统计
        total_replaced = 0
        for i, e in enumerate(edit_list, start=1):
            e_old = e.get("old_text")
            e_new = e.get("new_text")
            if e_old is None or e_new is None:
                return f"Error: 第 {i} 处编辑缺少 old_text 或 new_text"
            e_all = bool(e.get("replace_all", False))
            count = content.count(e_old)
            if count == 0:
                return (
                    f"Error: 第 {i} 处编辑未找到 old_text，请检查匹配是否精确（含缩进/换行）。"
                    f"已应用 {total_replaced} 处后中止，文件未改动。"
                )
            if count > 1 and not e_all:
                return (
                    f"Error: 第 {i} 处编辑的 old_text 在文件中出现 {count} 次，非唯一。"
                    f"请提供更长上下文使其唯一，或设置 replace_all=true。文件未改动。"
                )
            if e_all:
                content = content.replace(e_old, e_new)
                total_replaced += count
            else:
                content = content.replace(e_old, e_new, 1)
                total_replaced += 1

        # suggest 模式：暂存变更而非直接写入
        stage_msg = _try_stage_change(path, content, "edit")
        if stage_msg is not None:
            return f"{stage_msg} ({total_replaced} 处替换)"

        p.write_text(content, encoding="utf-8")

        # 计算 diff 统计与 unified diff 文本
        added, deleted = _compute_diff_stats(original_content, content)
        diff_text = _generate_unified_diff(original_content, content, path)

        _emit_file_event({
            "type": "file_edited",
            "path": path,  # 返回原始路径给用户
            "added": added,
            "deleted": deleted,
        })

        # 发射结构化 file_change 事件（包含 unified diff，供前端渲染）
        _emit_file_event({
            "type": "file_change",
            "path": path,
            "operation": "edit",
            "diff": diff_text,
            "additions": added,
            "deletions": deleted,
        })

        # 返回结果包含 diff 摘要（帮助模型确认变更）
        result = f"已替换 {total_replaced} 处（{len(edit_list)} 组编辑） -> {path}  [+{added}/-{deleted} 行]"
        if diff_text:
            result += f"\n\n```diff\n{diff_text}\n```"
        return result


class ShareFileTool(Tool):
    """向用户发送文件供下载。"""

    name = "share_file"
    description = (
        "向用户发送文件供下载。用于分享生成的文件（如 PPT、PDF、Excel、图片等）。"
        "路径相对于工作空间。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "文件路径（相对于工作空间）",
            },
            "description": {
                "type": "string",
                "description": "文件描述（可选，展示给用户）",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace: str, on_event=None) -> None:
        self._workspace = workspace
        self._on_event = on_event

    def run(self, path: str, description: str = "", **kwargs: Any) -> str:  # type: ignore[override]
        full_path = os.path.join(self._workspace, path)
        if not os.path.isfile(full_path):
            return f"Error: 文件不存在: {path}"
        size = os.path.getsize(full_path)
        filename = os.path.basename(path)
        if self._on_event:
            self._on_event({
                "type": "file_ready",
                "path": path,
                "filename": filename,
                "size": size,
                "description": description,
            })
        size_str = (
            f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024
            else f"{size / 1024:.1f} KB" if size >= 1024
            else f"{size} B"
        )
        return f"已发送文件: {filename} ({size_str})"
