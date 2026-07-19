"""文件操作路由。

包含：文件上传、列表、解析、读取、写入、目录浏览等端点。
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, File

from ...tool.filesystem import (
    is_binary_file, detect_language, is_markdown_file,
)
from ...tool.document_parser import (
    get_file_type, parse_document, MAX_FILE_SIZE,
)

logger = logging.getLogger("owli_work")


def create_files_router(workspace: str) -> APIRouter:
    """创建文件操作路由。

    workspace 为默认工作空间（快速模式）。
    当用户通过项目管理打开项目后，文件浏览相关端点会自动切换到项目路径。
    """
    router = APIRouter()

    def _resolve_ws() -> str:
        """动态解析当前应使用的工作空间根目录。"""
        return workspace

    # ── 文件上传与解析 ──

    @router.post("/api/upload")
    async def upload_files(files: list[UploadFile] = File(...)) -> dict[str, Any]:
        """上传文件到 workspace/download/ 目录。

        限制：
        - 最多 10 个文件
        - 每个文件不超过 10MB
        - 支持的文件类型：Office/PDF/文本
        """
        if len(files) > 10:
            raise HTTPException(status_code=400, detail="最多上传 10 个文件")

        download_dir = os.path.join(workspace, "download")
        os.makedirs(download_dir, exist_ok=True)

        results: list[dict[str, Any]] = []
        errors: list[str] = []

        for file in files:
            filename = file.filename or "unknown"
            file_type = get_file_type(filename)

            if not file_type:
                errors.append(f"{filename}: 不支持的文件类型")
                continue

            # 读取文件内容
            content = await file.read()
            if len(content) > MAX_FILE_SIZE:
                errors.append(f"{filename}: 文件过大 ({len(content) / 1024 / 1024:.1f}MB > 10MB)")
                continue

            # 保存文件
            file_path = os.path.join(download_dir, filename)
            # 处理重名
            base, ext = os.path.splitext(filename)
            counter = 1
            while os.path.exists(file_path):
                file_path = os.path.join(download_dir, f"{base}_{counter}{ext}")
                counter += 1
            actual_filename = os.path.basename(file_path)

            with open(file_path, "wb") as f:
                f.write(content)

            # 解析文档为 Markdown
            markdown_content = ""
            try:
                markdown_content = parse_document(file_path, actual_filename)
            except Exception as e:
                logger.warning(f"文档解析失败: {actual_filename}, 错误: {e}")
                markdown_content = f"（解析失败: {e}）"

            results.append({
                "filename": actual_filename,
                "path": f"download/{actual_filename}",
                "size": len(content),
                "type": file_type,
                "markdown": markdown_content,
            })

        return {
            "uploaded": results,
            "errors": errors,
            "total": len(results),
        }

    @router.get("/api/files")
    async def list_files() -> dict[str, Any]:
        """列出 workspace/download/ 目录下的所有文件。"""
        download_dir = os.path.join(workspace, "download")

        if not os.path.isdir(download_dir):
            return {"files": [], "total": 0}

        files: list[dict[str, Any]] = []
        for name in sorted(os.listdir(download_dir)):
            file_path = os.path.join(download_dir, name)
            if os.path.isfile(file_path):
                stat = os.stat(file_path)
                files.append({
                    "filename": name,
                    "path": f"download/{name}",
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "type": get_file_type(name) or "unknown",
                })

        return {"files": files, "total": len(files)}

    @router.post("/api/files/parse")
    async def parse_file(body: dict[str, Any]) -> dict[str, Any]:
        """解析指定文件为 Markdown。"""
        path = body.get("path", "")
        if not path:
            raise HTTPException(status_code=400, detail="缺少 path 参数")

        full_path = os.path.normpath(os.path.join(workspace, path))

        # 防止路径穿越
        if not full_path.startswith(workspace + os.sep):
            raise HTTPException(status_code=403, detail="路径越界")
        if not os.path.isfile(full_path):
            raise HTTPException(status_code=404, detail="文件不存在")

        filename = os.path.basename(full_path)
        try:
            markdown = parse_document(full_path, filename)
            return {"success": True, "markdown": markdown, "filename": filename}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ── 编辑器文件 REST API ──

    @router.get("/api/file/read")
    async def read_file_content(path: str):
        """读取文件文本内容（供编辑器使用，不带行号）。"""
        ws = _resolve_ws()
        # 相对路径自动拼接 workspace 前缀
        if not os.path.isabs(path):
            path = os.path.join(ws, path)
        # 额外安全检查：确保路径在 workspace 内（防止路径穿越）
        full_path = os.path.realpath(path)
        ws_real = os.path.realpath(ws)
        if not (full_path == ws_real or full_path.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        p = Path(path)
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"文件不存在: {path}")
        if not p.is_file():
            raise HTTPException(status_code=400, detail=f"不是文件: {path}")
        if is_binary_file(p):
            raise HTTPException(status_code=400, detail=f"二进制文件，无法读取: {path}")
        content = p.read_text(encoding="utf-8", errors="replace")
        return {
            "path": path,
            "content": content,
            "language": detect_language(path),
            "size": len(content),
        }

    @router.post("/api/file/write")
    async def write_file_content(body: dict[str, Any]):
        """写入文件内容（供编辑器保存使用）。"""
        ws = _resolve_ws()
        path = body.get("path", "")
        content = body.get("content", "")
        if not path:
            raise HTTPException(status_code=400, detail="缺少 path 参数")
        # 相对路径自动拼接 workspace 前缀
        if not os.path.isabs(path):
            path = os.path.join(ws, path)
        # 路径安全检查：确保在当前工作空间内
        full_path = os.path.realpath(path)
        ws_real = os.path.realpath(ws)
        if not (full_path == ws_real or full_path.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return {"success": True, "path": path, "size": len(content)}

    @router.get("/api/file/list")
    async def list_directory(path: str = ""):
        """列出工作空间内指定目录的文件和子目录。

        当有活跃项目时，以项目路径为根目录；否则使用默认 workspace。
        """
        ws = _resolve_ws()
        target = os.path.normpath(os.path.join(ws, path)) if path else ws
        # 路径遍历防护
        ws_real = os.path.realpath(ws)
        target_real = os.path.realpath(target)
        if not (target_real == ws_real or target_real.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        if not os.path.isdir(target):
            raise HTTPException(status_code=404, detail=f"目录不存在: {path}")
        entries: list[dict[str, Any]] = []
        for name in sorted(os.listdir(target)):
            # 跳过隐藏文件和常见忽略目录
            if name.startswith("."):
                continue
            full = os.path.join(target, name)
            stat = os.stat(full)
            entries.append({
                "name": name,
                "type": "directory" if os.path.isdir(full) else "file",
                "size": stat.st_size if os.path.isfile(full) else 0,
                "modified": stat.st_mtime,
                "language": detect_language(full) if os.path.isfile(full) else None,
                "is_markdown": is_markdown_file(full) if os.path.isfile(full) else False,
            })
        rel_path = os.path.relpath(target, ws) if target != ws else ""
        return {"path": rel_path, "workspace": ws, "entries": entries}

    # ── Git Diff API ──

    @router.post("/api/file/create")
    async def create_file_or_dir(body: dict[str, Any]):
        """创建文件或目录。

        参数：
        - path: 相对路径（基于 workspace）
        - type: 'file' 或 'directory'
        """
        ws = _resolve_ws()
        rel_path = body.get("path", "")
        item_type = body.get("type", "file")
        if not rel_path:
            raise HTTPException(status_code=400, detail="缺少 path 参数")
        full = os.path.normpath(os.path.join(ws, rel_path))
        # 路径安全检查
        full_real = os.path.realpath(full)
        ws_real = os.path.realpath(ws)
        if not (full_real == ws_real or full_real.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        if os.path.exists(full):
            raise HTTPException(status_code=409, detail=f"已存在: {rel_path}")
        if item_type == "directory":
            os.makedirs(full, exist_ok=False)
        else:
            p = Path(full)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("", encoding="utf-8")
        return {"success": True, "path": rel_path, "type": item_type}

    @router.get("/api/file/git-diff")
    async def git_diff_file(path: str, ref: str = "HEAD"):
        """获取文件相对于 git HEAD（或指定 ref）的 diff。

        返回：
        - original: git 仓库中的原始内容
        - modified: 当前工作区内容
        - diff: unified diff 文本
        - has_changes: 是否有变更
        """
        ws = _resolve_ws()
        if not path:
            raise HTTPException(status_code=400, detail="缺少 path 参数")
        # 相对路径自动拼接 workspace
        if not os.path.isabs(path):
            path = os.path.join(ws, path)
        # 路径安全检查
        full_path = os.path.realpath(path)
        ws_real = os.path.realpath(ws)
        if not (full_path == ws_real or full_path.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        p = Path(path)
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"文件不存在: {path}")

        # 读取当前工作区内容
        try:
            modified = p.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"读取文件失败: {e}")

        # 尝试从 git 获取原始内容
        try:
            # 先找到 git 仓库根目录
            git_root_result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True, text=True, timeout=5,
                cwd=str(p.parent),
            )
            if git_root_result.returncode != 0:
                return {
                    "original": modified,
                    "modified": modified,
                    "diff": "",
                    "has_changes": False,
                    "error": "Not a git repository",
                }

            git_root = git_root_result.stdout.strip()
            # 计算文件相对于 git 根目录的路径
            rel_to_git = os.path.relpath(str(p), git_root)

            # 获取 git 中的文件内容
            show_result = subprocess.run(
                ["git", "show", f"{ref}:{rel_to_git}"],
                capture_output=True, text=True, timeout=10,
                cwd=git_root,
            )
            if show_result.returncode != 0:
                # 文件可能是是新增的（untracked）
                return {
                    "original": "",
                    "modified": modified,
                    "diff": "",
                    "has_changes": True,
                    "is_new": True,
                }

            original = show_result.stdout

            # 计算 unified diff
            diff_result = subprocess.run(
                ["git", "diff", "--no-color", "--no-ext-diff", ref, "--", rel_to_git],
                capture_output=True, text=True, timeout=10,
                cwd=git_root,
            )
            diff_text = diff_result.stdout

            return {
                "original": original,
                "modified": modified,
                "diff": diff_text,
                "has_changes": original != modified,
                "is_new": False,
            }

        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=408, detail="git 操作超时")
        except FileNotFoundError:
            return {
                "original": modified,
                "modified": modified,
                "diff": "",
                "has_changes": False,
                "error": "git not found",
            }

    @router.get("/api/file/git-status")
    async def git_status():
        """获取工作区 git 状态（变更文件列表）。"""
        ws = _resolve_ws()
        try:
            result = subprocess.run(
                ["git", "status", "--porcelain=v1", "-z"],
                capture_output=True, text=True, timeout=10,
                cwd=ws,
            )
            if result.returncode != 0:
                return {"files": [], "error": "Not a git repository"}

            entries = []
            # porcelain v1 -z 用 \0 分隔
            raw = result.stdout
            if raw:
                for line in raw.split("\0"):
                    line = line.strip()
                    if not line:
                        continue
                    # 格式: XY filename
                    status_code = line[:2].strip()
                    filename = line[3:] if len(line) > 3 else ""
                    if filename:
                        entries.append({
                            "path": filename,
                            "status": status_code,
                            "staged": status_code[0] != " " if len(status_code) > 0 else False,
                        })

            return {"files": entries}

        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=408, detail="git 操作超时")
        except FileNotFoundError:
            return {"files": [], "error": "git not found"}

    # ── 文件重命名/删除/移动 ──

    def _check_path_safety(ws: str, path: str) -> str:
        """校验路径在 workspace 内并返回绝对路径。"""
        if not os.path.isabs(path):
            path = os.path.join(ws, path)
        full_path = os.path.realpath(path)
        ws_real = os.path.realpath(ws)
        if not (full_path == ws_real or full_path.startswith(ws_real + os.sep)):
            raise HTTPException(status_code=403, detail="路径越界")
        return full_path

    @router.post("/api/file/rename")
    async def rename_file_or_dir(body: dict[str, Any]):
        """重命名文件或目录。"""
        ws = _resolve_ws()
        old_path = body.get("old_path", "")
        new_path = body.get("new_path", "")
        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="缺少 old_path 或 new_path 参数")
        full_old = _check_path_safety(ws, old_path)
        full_new = _check_path_safety(ws, new_path)
        if not os.path.exists(full_old):
            raise HTTPException(status_code=404, detail=f"源路径不存在: {old_path}")
        if os.path.exists(full_new):
            raise HTTPException(status_code=409, detail=f"目标已存在: {new_path}")
        os.rename(full_old, full_new)
        return {"success": True, "old_path": old_path, "new_path": new_path}

    @router.post("/api/file/delete")
    async def delete_file_or_dir(body: dict[str, Any]):
        """删除文件或目录（目录递归删除）。"""
        ws = _resolve_ws()
        path = body.get("path", "")
        if not path:
            raise HTTPException(status_code=400, detail="缺少 path 参数")
        full_path = _check_path_safety(ws, path)
        if not os.path.exists(full_path):
            raise HTTPException(status_code=404, detail=f"路径不存在: {path}")
        if os.path.isdir(full_path):
            shutil.rmtree(full_path)
        else:
            os.unlink(full_path)
        return {"success": True, "path": path}

    @router.post("/api/file/move")
    async def move_file_or_dir(body: dict[str, Any]):
        """移动文件或目录。"""
        ws = _resolve_ws()
        src_path = body.get("src_path", "")
        dest_path = body.get("dest_path", "")
        if not src_path or not dest_path:
            raise HTTPException(status_code=400, detail="缺少 src_path 或 dest_path 参数")
        full_src = _check_path_safety(ws, src_path)
        full_dest = _check_path_safety(ws, dest_path)
        if not os.path.exists(full_src):
            raise HTTPException(status_code=404, detail=f"源路径不存在: {src_path}")
        if os.path.exists(full_dest):
            raise HTTPException(status_code=409, detail=f"目标已存在: {dest_path}")
        os.makedirs(os.path.dirname(full_dest), exist_ok=True)
        shutil.move(full_src, full_dest)
        return {"success": True, "src_path": src_path, "dest_path": dest_path}

    return router
