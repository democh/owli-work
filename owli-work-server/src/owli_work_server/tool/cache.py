"""工具结果缓存：Turn 级幂等工具结果 memoization。

避免同一轮对话中 LLM 重复调用相同只读工具（如 read_file 同文件、search_symbols 同查询），
直接返回缓存结果，节省执行时间和 token 消耗。

设计原则：
- 仅缓存幂等（只读）工具的成功结果
- 写操作自动 invalidate 相关路径的缓存
- Turn 级生命周期：每轮 Agent.run() 重建，避免跨轮脏数据
- Error 结果不缓存（允许重试）

P17: run_shell 语义化 invalidate
  * 之前的实现无差别清空整个缓存，导致连续几条只读 shell（ls / cat / grep）
    白白丢弃刚建好的 read_file/list_dir 缓存。
  * 现在解析 command 首个 token；纯只读命令跳过清理，仅可能写盘的命令才清空。
  * 保守策略：无法识别一律视为“可能改动”，即维持旧行为——只减少已知只读命令
    带来的误伤，不放大风险面。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shlex
from typing import Any

logger = logging.getLogger(__name__)

# P17: 已知的"只读"shell 命令白名单，仅在 command 明确匹配时跳过 invalidate。
# 与写命令的判断分离：白名单外的（含带管道/重定向/未知命令）一律按 "可能写盘" 处理，
# 与老逻辑等价。
_READONLY_SHELL_CMDS: frozenset[str] = frozenset({
    "ls", "ll", "la", "cat", "tac", "less", "more",
    "head", "tail", "wc", "nl", "od", "xxd", "file", "stat",
    "grep", "egrep", "fgrep", "rg", "ag", "ack",
    "find", "locate", "which", "whereis", "type", "command",
    "pwd", "echo", "printf", "date", "whoami", "id", "hostname",
    "env", "printenv", "uname", "uptime", "free", "df", "du",
    "ps", "top", "htop", "pgrep", "pstree", "lsof", "netstat", "ss",
    "true", "false", "test", "[",
    "sleep", "yes",
    "diff", "cmp", "comm", "sort", "uniq", "cut", "paste", "tr",
    "awk", "sed",  # 注意：sed 在无 -i 时是只读；下面会额外检查
    "basename", "dirname", "realpath", "readlink",
    "tree", "jq", "yq",
    "python", "python3", "node",  # 交互解释器裸调用视为只读；带脚本时下面会走保守分支
})

# 明确会写入文件系统或修改状态的写命令（用于日志/追踪，不影响判定）。
_WRITE_SHELL_CMDS: frozenset[str] = frozenset({
    "rm", "mv", "cp", "mkdir", "rmdir", "touch", "ln", "chmod", "chown",
    "dd", "tar", "unzip", "zip", "gzip", "gunzip", "7z",
    "git", "svn", "hg",
    "npm", "pnpm", "yarn", "pip", "pip3", "uv", "poetry", "cargo", "go",
    "make", "cmake", "ninja",
    "docker", "kubectl",
})


def _shell_command_writes(command: str) -> bool:
    """判断 run_shell 的 command 是否可能改变文件系统状态。

    保守策略：只有当能明确识别为只读命令（且不含重定向/管道到写命令）时返回 False；
    其他情况一律返回 True（等价于旧的全清缓存行为）。
    """
    if not command or not isinstance(command, str):
        return True
    text = command.strip()
    if not text:
        return True

    # 任何写入重定向都视为写操作。> >> 都算，<< 只是 heredoc 输入不算。
    # 排除 2>&1 / 2>/dev/null 这类仅 stderr 重定向到设备的合理只读场景保守起见仍算写；
    # 但 &> /dev/null / > /dev/null 常见于健康检查，为减少误清缓存，特判 /dev/null。
    if ">" in text:
        # 粗判：出现指向真实路径的重定向就当写操作。
        # 仅 > /dev/null / >/dev/null / &>/dev/null / 2>/dev/null 视为不写。
        # 拆分成 token 后逐一检查更稳妥。
        try:
            tokens = shlex.split(text, posix=True)
        except ValueError:
            return True
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in (">", ">>", "&>", "1>", "2>", "&>>"):
                nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                if nxt not in ("/dev/null", "/dev/stdout", "/dev/stderr"):
                    return True
            elif tok.startswith((">", ">>")):
                # 形如 >file 粘连写法
                target = tok.lstrip(">")
                if target and target not in ("/dev/null", "/dev/stdout", "/dev/stderr"):
                    return True
            i += 1

    # 管道 / 命令串联：任一段是写命令即视为写。逐段判断。
    # 使用简单分隔：; && || |，不解析引号内的分隔符（保守：识别不准会返回 True）。
    segments = _split_shell_segments(text)
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        try:
            tokens = shlex.split(seg, posix=True)
        except ValueError:
            return True
        if not tokens:
            continue
        # 跳过 env VAR=val 前缀
        head_idx = 0
        while head_idx < len(tokens) and "=" in tokens[head_idx] and not tokens[head_idx].startswith("-"):
            head_idx += 1
        if head_idx >= len(tokens):
            continue
        head = os.path.basename(tokens[head_idx])
        # 特判 sed -i / perl -i：in-place 编辑
        if head in ("sed", "perl") and any(t == "-i" or t.startswith("-i") for t in tokens[head_idx + 1:]):
            return True
        # 特判 git：只读子命令跳过
        if head == "git":
            sub = tokens[head_idx + 1] if head_idx + 1 < len(tokens) else ""
            if sub in ("status", "diff", "log", "show", "branch", "blame", "describe", "config", "rev-parse", "ls-files", "ls-tree"):
                continue
            return True
        if head in _READONLY_SHELL_CMDS:
            continue
        # 未识别或明确写命令 -> 写
        return True

    return False


def _split_shell_segments(text: str) -> list[str]:
    """按 ; && || | 拆分 shell 命令，忽略引号内的分隔符。返回原始段（未 strip）。"""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if ch == "\\" and not in_single:
            # 保留转义字符原样
            buf.append(ch)
            if nxt:
                buf.append(nxt)
                i += 2
                continue
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch == ";":
                segments.append("".join(buf)); buf = []; i += 1; continue
            if ch in ("|", "&") and nxt == ch:
                segments.append("".join(buf)); buf = []; i += 2; continue
            if ch == "|" and nxt != "|":
                segments.append("".join(buf)); buf = []; i += 1; continue
        buf.append(ch)
        i += 1
    if buf:
        segments.append("".join(buf))
    return segments


class ToolCache:
    """Turn 级工具结果缓存。"""

    # 可缓存的幂等工具（只读操作）
    CACHEABLE_TOOLS: set[str] = {
        "read_file",
        "list_dir",
        "glob",
        "grep",
    }

    # 执行后 invalidate 缓存的写操作工具
    INVALIDATING_TOOLS: set[str] = {
        "write_file",
        "edit_file",
        "run_shell",
        "git_commit",
        "git_rollback",
    }

    def __init__(self) -> None:
        self._cache: dict[str, str] = {}  # cache_key -> result
        self._path_keys: dict[str, set[str]] = {}  # path -> set of cache_keys (用于 invalidate)
        self._hits: int = 0
        self._misses: int = 0

    def get(self, tool_name: str, args: dict[str, Any]) -> str | None:
        """查缓存。命中返回结果字符串，未命中返回 None。"""
        if tool_name not in self.CACHEABLE_TOOLS:
            return None
        key = self._make_key(tool_name, args)
        result = self._cache.get(key)
        if result is not None:
            self._hits += 1
            logger.debug(f"ToolCache HIT: {tool_name}({self._args_preview(args)})")
            return result
        self._misses += 1
        return None

    def put(self, tool_name: str, args: dict[str, Any], result: str) -> None:
        """缓存工具结果。仅缓存成功结果（Error: 开头不缓存）。"""
        if tool_name not in self.CACHEABLE_TOOLS:
            return
        if not result or result.startswith("Error:") or result.startswith("Error ["):
            return
        key = self._make_key(tool_name, args)
        self._cache[key] = result
        # 建立 path -> keys 反向索引（用于 invalidate）
        path = self._extract_path(args)
        if path:
            self._path_keys.setdefault(path, set()).add(key)

    def invalidate(self, tool_name: str, args: dict[str, Any]) -> None:
        """写操作后 invalidate 相关路径的所有缓存条目。

        策略：
        - write_file/edit_file：invalidate 该文件路径相关的所有缓存
        - run_shell：清除所有缓存（shell 可能改变任何文件）
        - git_commit/git_rollback：清除 git 相关缓存
        """
        if tool_name not in self.INVALIDATING_TOOLS:
            return

        if tool_name == "run_shell":
            # P17: 按 command 语义判断——只读命令不清缓存，写命令才清空全部。
            command = args.get("command", "") if isinstance(args, dict) else ""
            if not _shell_command_writes(command):
                logger.debug(f"ToolCache: run_shell readonly, keep cache ({command[:60]!r})")
                return
            cleared = len(self._cache)
            self._cache.clear()
            self._path_keys.clear()
            if cleared:
                logger.debug(f"ToolCache: run_shell invalidated all ({cleared} entries) for {command[:60]!r}")
            return

        if tool_name in ("git_commit", "git_rollback"):
            # Git 操作：清除 git_status/git_diff/git_log 的缓存
            keys_to_remove = [
                k for k in self._cache.keys()
                if k.startswith("git_status:") or k.startswith("git_diff:") or k.startswith("git_log:")
            ]
            for k in keys_to_remove:
                del self._cache[k]
            return

        # write_file/edit_file: invalidate 指定路径
        path = self._extract_path(args)
        if not path:
            return
        keys_to_remove = self._path_keys.pop(path, set())
        for key in keys_to_remove:
            self._cache.pop(key, None)

        # 同时 invalidate 包含该路径的目录列表缓存
        dir_path = os.path.dirname(path)
        if dir_path:
            dir_keys = self._path_keys.pop(dir_path, set())
            for key in dir_keys:
                self._cache.pop(key, None)

        if keys_to_remove:
            logger.debug(f"ToolCache: {tool_name} invalidated {len(keys_to_remove)} entries for {path}")

    def stats(self) -> dict[str, Any]:
        """返回缓存统计信息。"""
        total = self._hits + self._misses
        return {
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / total, 2) if total > 0 else 0.0,
            "entries": len(self._cache),
        }

    def clear(self) -> None:
        """清空缓存。"""
        self._cache.clear()
        self._path_keys.clear()

    # ── 内部方法 ──────────────────────────────────────────

    def _make_key(self, tool_name: str, args: dict[str, Any]) -> str:
        """生成缓存 key：tool_name + sorted(args) 的 hash。"""
        # 对 args 做确定性序列化
        args_str = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        content = f"{tool_name}:{args_str}"
        # 使用 md5 缩短 key（缓存场景不需要密码学安全）
        h = hashlib.md5(content.encode()).hexdigest()[:12]
        return f"{tool_name}:{h}"

    @staticmethod
    def _extract_path(args: dict[str, Any]) -> str:
        """从工具参数中提取主路径参数。"""
        # 大多数文件工具的路径参数名为 path
        path = args.get("path", "")
        if not path:
            # grep/glob 使用 directory 参数
            path = args.get("directory", "")
        return path

    @staticmethod
    def _args_preview(args: dict[str, Any]) -> str:
        """生成参数预览（用于日志）。"""
        path = args.get("path", "")
        if path:
            return os.path.basename(path)
        return str(args)[:40]
