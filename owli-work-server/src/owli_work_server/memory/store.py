"""基于 Markdown 文件的记忆系统。

每条记忆为一个 .md 文件，包含 YAML frontmatter（元数据）+ 正文内容。
记忆文件存储在 workspace/memories/ 目录下，持久化保存。

文件格式：
    ---
    title: 记忆标题
    category: project | user | knowledge | general | conversation
    keywords: 关键词1, 关键词2
    created: 2024-01-01T12:00:00
    updated: 2024-01-01T12:00:00
    ---

    记忆正文内容...
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path


def _slugify(title: str) -> str:
    """将标题转为安全的文件名：保留中文/字母/数字，空格转下划线，其他移除。"""
    # 保留中文、字母、数字、连字符
    slug = re.sub(r"[^\w\u4e00-\u9fff\-]", "_", title.strip())
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "untitled"


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """解析 Markdown 文件的 YAML frontmatter（简单 key: value 格式）。"""
    meta: dict[str, str] = {}
    body = text

    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip()
            body = parts[2].strip()

    return meta, body


def _build_frontmatter(meta: dict[str, str]) -> str:
    """构建 YAML frontmatter 字符串。"""
    lines = ["---"]
    for key in ("title", "category", "keywords", "created", "updated"):
        if key in meta:
            lines.append(f"{key}: {meta[key]}")
    lines.append("---\n")
    return "\n".join(lines)


class MemoryStore:
    """基于 Markdown 文件的记忆存储引擎。

    Args:
        base_dir: 记忆文件存储目录（workspace/memories/）
    """

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        # 惰性创建：不主动创建目录，仅在写入时创建
        self._index: dict[str, tuple[dict[str, str], str]] = {}
        self._index_dirty = True

    def _ensure_index(self) -> None:
        """惰性构建/刷新内存索引。"""
        if not self._index_dirty:
            return
        self._index.clear()
        for f in self.base_dir.glob("*.md"):
            try:
                text = f.read_text(encoding="utf-8")
                meta, body = _parse_frontmatter(text)
                title = meta.get("title", f.stem)
                self._index[title] = (meta, body.lower())
            except Exception:
                continue
        self._index_dirty = False

    def _memory_path(self, title: str) -> Path:
        """根据标题生成记忆文件路径。"""
        return self.base_dir / f"{_slugify(title)}.md"

    def add(
        self,
        title: str,
        content: str,
        category: str = "general",
        keywords: str = "",
    ) -> str:
        """创建新记忆。若同名记忆已存在则返回错误。"""
        path = self._memory_path(title)
        if path.exists():
            return f"Error: 记忆 '{title}' 已存在，请使用 memory_update 更新或更换标题"

        now = datetime.now().isoformat(timespec="seconds")
        meta = {
            "title": title,
            "category": category,
            "keywords": keywords,
            "created": now,
            "updated": now,
        }
        file_text = _build_frontmatter(meta) + "\n" + content.strip() + "\n"
        # 惰性创建目录
        self.base_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(file_text, encoding="utf-8")
        self._index_dirty = True  # 标记索引需要刷新
        return f"已创建记忆: {title} (分类: {category}, 文件: {path.name})"

    def get(self, title: str) -> str:
        """读取指定记忆的完整内容。"""
        path = self._memory_path(title)
        if not path.exists():
            return f"Error: 记忆 '{title}' 不存在"
        return path.read_text(encoding="utf-8")

    def list_all(self, exclude_conversations: bool = False) -> str:
        """列出所有记忆的摘要信息。

        Bug-47: 使用内存索引而非每次读取所有文件。

        Args:
            exclude_conversations: 为 True 时排除对话日志（category=conversation），
                                   用于侧边栏记忆列表只展示结构化记忆。
        """
        self._ensure_index()
        if not self._index:
            return "(记忆库为空)"

        lines = []
        for title, (meta, _) in sorted(self._index.items()):
            category = meta.get("category", "general")
            if exclude_conversations and category == "conversation":
                continue
            keywords = meta.get("keywords", "")
            updated = meta.get("updated", "")
            lines.append(f"- [{category}] {title} (keywords: {keywords}, updated: {updated})")

        if not lines:
            return "(记忆库为空)"
        return "\n".join(lines)

    def search(self, query: str) -> str:
        """在记忆库中搜索：匹配标题、关键词、正文内容。

        Bug-46: 添加基于词频的相关性排序。
        """
        self._ensure_index()
        query_lower = query.lower()
        if not self._index:
            return "(记忆库为空)"

        # Bug-46: 分词并计算相关性得分
        query_terms = [t for t in query_lower.split() if len(t) > 1]
        scored_results: list[tuple[int, str, str, str]] = []  # (score, category, title, snippet)

        for title, (meta, body_lower) in self._index.items():
            keywords = meta.get("keywords", "")
            category = meta.get("category", "general")
            # 匹配标题、关键词或正文
            searchable = f"{title.lower()} {keywords.lower()} {body_lower}"
            if query_lower not in searchable:
                # 尝试分词匹配
                if not any(term in searchable for term in query_terms):
                    continue

            # 计算相关性得分：标题匹配 > 关键词匹配 > 正文匹配
            score = 0
            if query_lower in title.lower():
                score += 10
            if query_lower in keywords.lower():
                score += 5
            # 词频统计
            for term in query_terms:
                score += body_lower.count(term)

            # 提取匹配上下文
            idx = body_lower.find(query_lower)
            if idx < 0 and query_terms:
                for term in query_terms:
                    idx = body_lower.find(term)
                    if idx >= 0:
                        break
            if idx >= 0:
                start = max(0, idx - 40)
                end = min(len(body_lower), idx + len(query) + 60)
                snippet = ("..." if start > 0 else "") + body_lower[start:end] + ("..." if end < len(body_lower) else "")
            else:
                snippet = body_lower[:100] + ("..." if len(body_lower) > 100 else "")

            scored_results.append((score, category, title, snippet))

        if not scored_results:
            return f"(未找到匹配 '{query}' 的记忆)"

        # 按得分降序排序
        scored_results.sort(key=lambda x: x[0], reverse=True)
        results = [f"- [{cat}] {title}\n  {snippet}" for _, cat, title, snippet in scored_results]

        return f"找到 {len(results)} 条匹配记忆:\n" + "\n".join(results)

    def update(self, title: str, content: str) -> str:
        """更新已有记忆的正文内容（保留元数据，更新 updated 时间）。"""
        path = self._memory_path(title)
        if not path.exists():
            return f"Error: 记忆 '{title}' 不存在，请先使用 memory_write 创建"

        text = path.read_text(encoding="utf-8")
        meta, _ = _parse_frontmatter(text)
        meta["updated"] = datetime.now().isoformat(timespec="seconds")

        file_text = _build_frontmatter(meta) + "\n" + content.strip() + "\n"
        path.write_text(file_text, encoding="utf-8")
        self._index_dirty = True  # 标记索引需要刷新
        return f"已更新记忆: {title}"

    def delete(self, title: str) -> str:
        """删除指定记忆。"""
        path = self._memory_path(title)
        if not path.exists():
            return f"Error: 记忆 '{title}' 不存在"
        path.unlink()
        self._index_dirty = True  # 标记索引需要刷新
        return f"已删除记忆: {title}"

    def count(self) -> int:
        """返回记忆总数。"""
        return len(list(self.base_dir.glob("*.md")))

