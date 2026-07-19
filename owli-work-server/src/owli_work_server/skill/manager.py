"""技能管理模块：基于目录的技能系统。

技能（Skill）是高于工具（Tool）的能力层：技能不增加新工具，
而是通过注入指令到 system prompt 来增强 Agent 的行为能力。

设计原则：
- 不侵入 Tool / ToolRegistry 体系
- 每个技能是一个目录，包含 SKILL.md 主文件，支持热加载
- 启用/禁用不影响代码，仅影响 prompt 注入
- 每个技能包含：元数据（frontmatter）+ 指令正文

支持多目录加载，加载顺序：common/skills/ → skills/，
后加载的目录中同名技能覆盖先加载的（后者优先）。

目录结构：
    workspace/
      skills/                  # 技能目录（主要）
        skill-name/
          SKILL.md
      common/skills/           # 通用技能（可选，优先级低）
        skill-name/
          SKILL.md

SKILL.md 文件格式：
    ---
    name: code-review
    description: 代码审查技能
    enabled: true
    triggers: 审查,review,代码质量
    ---

    # 代码审查指令

    当用户请求代码审查时，按以下标准检查...
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

SKILL_FILE = "SKILL.md"


def _slugify(name: str) -> str:
    """将名称转为安全的文件名。"""
    slug = re.sub(r"[^\w\u4e00-\u9fff\-]", "_", name.strip())
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "untitled"


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """解析 YAML frontmatter（简单 key: value 格式，支持引号值）。"""
    meta: dict[str, str] = {}
    body = text

    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    value = value.strip()
                    # 去除包裹的引号（单引号或双引号）
                    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                        value = value[1:-1]
                    meta[key.strip()] = value
            body = parts[2].strip()

    return meta, body


# 已知的 frontmatter 字段（其余字段存入 extra_meta 保留）
_KNOWN_META = {"name", "description", "enabled", "triggers", "created", "updated"}


@dataclass
class Skill:
    """单个技能的数据模型。"""
    name: str
    description: str = ""
    enabled: bool = True
    triggers: list[str] = field(default_factory=list)
    instructions: str = ""
    file_path: Path | None = None
    dir_path: Path | None = None
    created: str = ""
    updated: str = ""
    extra_meta: dict[str, str] = field(default_factory=dict)
    scope: str = "common"  # "common" | "agent" — 标记技能来源（common/skills 或其它目录）

    @property
    def trigger_str(self) -> str:
        return ", ".join(self.triggers)

    @property
    def has_references(self) -> bool:
        """是否有参考材料目录。"""
        return self.dir_path is not None and (self.dir_path / "references").is_dir()

    @property
    def has_resources(self) -> bool:
        """是否有附加资源目录。"""
        return self.dir_path is not None and (self.dir_path / "resources").is_dir()

    @property
    def has_scripts(self) -> bool:
        """是否有可执行脚本目录。"""
        return self.dir_path is not None and (self.dir_path / "scripts").is_dir()

    def list_resources(self) -> list[str]:
        """列出技能目录下所有子目录中的附加文件。

        扫描所有子目录（不仅限于 references/resources/scripts），
        递归收集文件路径（相对于技能目录）。
        """
        if not self.dir_path:
            return []
        files: list[str] = []
        for item in sorted(self.dir_path.iterdir()):
            if item.is_dir():
                for f in sorted(item.rglob("*")):
                    if f.is_file():
                        rel = f.relative_to(self.dir_path).as_posix()
                        files.append(rel)
        return files

    def to_summary(self) -> dict:
        """返回摘要信息（用于列表展示）。"""
        return {
            "name": self.name,
            "description": self.description,
            "enabled": self.enabled,
            "triggers": self.triggers,
            "updated": self.updated,
            "scope": self.scope,
        }


class SkillManager:
    """技能管理引擎：加载、启用/禁用、注入指令。

    支持多目录加载：common/skills/ → 其它技能目录，后加载的覆盖同名技能。
    兼容单目录传入（向后兼容现有代码）。
    """

    def __init__(self, skills_dirs: list[str | Path] | str | Path) -> None:
        # 兼容单目录（向后兼容现有代码）
        if isinstance(skills_dirs, (str, Path)):
            skills_dirs = [skills_dirs]
        self.skills_dirs: list[Path] = [Path(d) for d in skills_dirs]
        # 惰性创建：不主动创建目录，仅在写入技能时创建
        self._skills: dict[str, Skill] = {}
        self._last_sig: tuple | None = None
        self.reload()

    @property
    def skills_dir(self) -> Path:
        """兼容属性：返回第一个技能目录（供旧代码访问）。"""
        return self.skills_dirs[0] if self.skills_dirs else Path()

    def _compute_sig(self) -> tuple:
        """计算技能目录的变更指纹（目录与 SKILL.md 的 mtime），用于增量 reload。"""
        sig: list[tuple[str, float]] = []
        for d in self.skills_dirs:
            if not d.exists():
                continue
            try:
                sig.append((str(d), d.stat().st_mtime))
            except OSError:
                pass
            for sub in sorted(d.iterdir()):
                skill_file = sub / SKILL_FILE
                if skill_file.exists():
                    try:
                        sig.append((str(skill_file), skill_file.stat().st_mtime))
                    except OSError:
                        pass
        return tuple(sig)

    def reload(self, force: bool = False) -> None:
        """重新加载所有技能（热更新）。

        基于目录/文件 mtime 做增量判断：无变更时跳过重新解析，避免每轮全量扫描。
        遍历所有技能目录，后加载的目录中同名技能覆盖先加载的（skills/ 优先于 common/skills/）。
        """
        sig = self._compute_sig()
        if not force and sig == self._last_sig and self._skills:
            return
        self._last_sig = sig
        self._skills.clear()
        for d in self.skills_dirs:
            if not d.exists():
                continue
            # 判断当前目录是 common 还是其它来源
            is_common = "common" in d.parts
            for sub in sorted(d.iterdir()):
                if not sub.is_dir():
                    continue
                skill_file = sub / SKILL_FILE
                if not skill_file.exists():
                    continue
                skill = self._load_file(skill_file)
                if skill:
                    skill.scope = "common" if is_common else "agent"
                    self._skills[skill.name] = skill  # 后加载覆盖先加载

    def _load_file(self, path: Path) -> Skill | None:
        """从 SKILL.md 文件加载单个技能。"""
        try:
            text = path.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter(text)
            name = meta.get("name", path.stem)
            triggers_raw = meta.get("triggers", "")
            triggers = [t.strip() for t in triggers_raw.split(",") if t.strip()]
            # 保留未知字段（如 license）
            extra = {k: v for k, v in meta.items() if k not in _KNOWN_META}
            return Skill(
                name=name,
                description=meta.get("description", ""),
                enabled=meta.get("enabled", "true").strip().lower() in {"true", "1", "yes", "on"},
                triggers=triggers,
                instructions=body,
                file_path=path,
                dir_path=path.parent,
                created=meta.get("created", ""),
                updated=meta.get("updated", ""),
                extra_meta=extra,
            )
        except Exception:
            return None

    def _save_skill(self, skill: Skill) -> None:
        """将技能保存到目录中的 SKILL.md 文件，保留额外 frontmatter 字段。

        已有技能保存到原目录（file_path 所在），新建技能保存到第一个可写目录。
        """
        lines = [
            "---",
            f"name: {skill.name}",
            f"description: {skill.description}",
            f"enabled: {'true' if skill.enabled else 'false'}",
            f"triggers: {', '.join(skill.triggers)}",
        ]
        # 保留额外字段（如 license）
        for k, v in skill.extra_meta.items():
            lines.append(f"{k}: {v}")
        if not skill.created:
            skill.created = datetime.now().isoformat(timespec="seconds")
        skill.updated = datetime.now().isoformat(timespec="seconds")
        lines.append(f"created: {skill.created}")
        lines.append(f"updated: {skill.updated}")
        lines.append("---\n")

        text = "\n".join(lines) + "\n" + skill.instructions.strip() + "\n"
        # 已有技能保存到原目录，新建技能保存到第一个目录
        if skill.file_path and skill.file_path.parent.exists():
            skill_dir = skill.file_path.parent
        else:
            skill_dir = self.skills_dirs[0] / _slugify(skill.name)
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / SKILL_FILE
        path.write_text(text, encoding="utf-8")
        skill.file_path = path
        skill.dir_path = skill_dir

    # ── 查询接口 ──

    def list_skills(self) -> list[Skill]:
        """返回所有技能列表。"""
        return list(self._skills.values())

    def list_summary(self) -> str:
        """返回所有技能的文本摘要。"""
        skills = self.list_skills()
        if not skills:
            return "(技能库为空)"
        lines = []
        for s in skills:
            mark = "●" if s.enabled else "○"
            lines.append(f"{mark} {s.name} — {s.description} (triggers: {s.trigger_str or '无'})")
        return "\n".join(lines)

    def get_skill(self, name: str) -> Skill | None:
        """获取指定技能。"""
        return self._skills.get(name)

    def get_skill_detail(self, name: str) -> str:
        """返回指定技能的详细信息。"""
        skill = self._skills.get(name)
        if not skill:
            return f"Error: 技能 '{name}' 不存在"
        lines = [
            f"名称: {skill.name}",
            f"描述: {skill.description}",
            f"状态: {'启用' if skill.enabled else '禁用'}",
            f"触发词: {skill.trigger_str or '无'}",
        ]
        # 显示额外字段（如 license）
        for k, v in skill.extra_meta.items():
            lines.append(f"{k}: {v}")
        if skill.updated:
            lines.append(f"更新: {skill.updated}")
        resources = skill.list_resources()
        if resources:
            lines.append(f"附加文件: {', '.join(resources)}")
        lines.extend(["", "─" * 40, "", skill.instructions])
        return "\n".join(lines)

    # ── 管理接口 ──

    def enable(self, name: str) -> str:
        """启用指定技能。"""
        skill = self._skills.get(name)
        if not skill:
            return f"Error: 技能 '{name}' 不存在"
        if skill.enabled:
            return f"技能 '{name}' 已处于启用状态"
        skill.enabled = True
        self._save_skill(skill)
        return f"已启用技能: {name}"

    def disable(self, name: str) -> str:
        """禁用指定技能。"""
        skill = self._skills.get(name)
        if not skill:
            return f"Error: 技能 '{name}' 不存在"
        if not skill.enabled:
            return f"技能 '{name}' 已处于禁用状态"
        skill.enabled = False
        self._save_skill(skill)
        return f"已禁用技能: {name}"

    def create(
        self,
        name: str,
        description: str,
        instructions: str,
        triggers: str = "",
    ) -> str:
        """创建新技能。"""
        if name in self._skills:
            return f"Error: 技能 '{name}' 已存在"
        trigger_list = [t.strip() for t in triggers.split(",") if t.strip()]
        skill = Skill(
            name=name,
            description=description,
            enabled=True,
            triggers=trigger_list,
            instructions=instructions,
        )
        self._save_skill(skill)
        self._skills[name] = skill
        return f"已创建技能: {name}"

    def delete(self, name: str) -> str:
        """删除指定技能（仅删除技能文件本身）。"""
        skill = self._skills.get(name)
        if not skill:
            return f"Error: 技能 '{name}' 不存在"
        # 仅删除技能 .md 文件本身，避免误删目录
        if skill.file_path:
            try:
                skill.file_path.unlink()
            except Exception:
                pass
        del self._skills[name]
        return f"已删除技能: {name}"

    # ── 指令注入 ──

    def _skill_rel_path(self, skill: "Skill") -> str:
        """返回技能目录相对 workspace 根的路径（如 common/skills/xxx）。

        基于 pathlib 计算，避免之前基于字符串 index("skills") 的脆弱截取。
        """
        if not skill.dir_path:
            return ""
        try:
            # dir_path = <workspace>/common/skills/<name> 或 <workspace>/<dir>/skills/<name>
            # parents[2] 即 workspace 根
            workspace_root = skill.dir_path.parents[2]
            return str(skill.dir_path.relative_to(workspace_root))
        except Exception:
            return skill.dir_path.name

    def get_active_instructions(
        self, scope: str | None = None, user_input: str | None = None,
    ) -> str:
        """获取已启用技能的指令文本，用于注入 system prompt。

        懒加载策略（user_input 不为 None 时）：
        - 有 triggers 且匹配 user_input 的技能 → 完整指令
        - 无 triggers 的技能 → 始终完整指令（视为常驻技能）
        - 有 triggers 但不匹配的技能 → 仅一行摘要（名称+描述+触发词）

        user_input 为 None 时，注入所有已启用技能的完整指令（向后兼容）。

        Args:
            scope: 指定时仅返回该来源（"common"/"agent"）的技能
            user_input: 用户输入文本，用于按 trigger 匹配筛选技能
        """
        active = [
            s for s in self._skills.values()
            if s.enabled and s.instructions.strip()
            and (scope is None or s.scope == scope)
        ]
        if not active:
            return ""

        # 无 user_input 时：全量注入（向后兼容）
        if user_input is None:
            return self._build_full_instructions(active)

        # 懒加载：按 trigger 匹配分流
        matched: list[Skill] = []
        unmatched: list[Skill] = []
        for s in active:
            triggers = s.triggers if s.triggers else self._implicit_triggers(s)
            if not triggers:
                # 无法提取任何触发词的技能视为常驻
                matched.append(s)
            elif self._match_triggers(triggers, user_input):
                matched.append(s)
            else:
                unmatched.append(s)

        if not matched and not unmatched:
            return ""

        parts: list[str] = []

        # 完整指令部分
        if matched:
            parts.append(self._build_full_instructions(matched))

        # 摘要部分：仅列出名称+描述+触发词，让 LLM 知道这些技能存在
        if unmatched:
            parts.append("# 其他可用技能（提及触发词即可激活）\n")
            for s in unmatched:
                desc = s.description or ''
                # 截断过长的描述
                if len(desc) > 120:
                    desc = desc[:120] + '...'
                triggers = s.triggers if s.triggers else self._implicit_triggers(s)
                trigger_str = ', '.join(triggers[:6]) if triggers else '无'
                parts.append(f"- **{s.name}** — {desc}（触发词: {trigger_str}）")
            parts.append("")

        return "\n".join(parts)

    def _build_full_instructions(self, skills: list[Skill]) -> str:
        """构建技能完整指令文本。"""
        parts = ["# 已启用技能\n"]
        for skill in skills:
            parts.append(f"## {skill.name}")
            if skill.description:
                parts.append(f"（{skill.description}）")
            parts.append("")
            # 包含技能目录路径，让 LLM 知道去哪里找脚本和资源
            rel = self._skill_rel_path(skill)
            if rel:
                parts.append(f"> 技能目录: `{rel}/`")
            parts.append("")
            parts.append(skill.instructions.strip())
            # 提示可用的附加资源
            resources = skill.list_resources()
            if resources:
                parts.append("")
                prefix = f"{rel}/" if rel else ""
                full_paths = [f"{prefix}{r}" for r in resources]
                parts.append(f"> 附加文件: {', '.join(full_paths)}（可用 read_file 读取）")
            parts.append("")

        return "\n".join(parts)

    @staticmethod
    def _match_triggers(triggers: list[str], user_input: str) -> bool:
        """检查用户输入是否命中任一触发词（宽松包含匹配）。"""
        if not triggers or not user_input:
            return False
        lowered = user_input.lower()
        for kw in triggers:
            kw = kw.strip().lower()
            if kw and kw in lowered:
                return True
        return False

    @staticmethod
    def _implicit_triggers(skill: Skill) -> list[str]:
        """从技能名称和描述中自动提取隐式触发词。

        当 SKILL.md 未设置显式 triggers 时，从 name 和 description
        中提取关键术语作为触发词，用于懒加载匹配。
        """
        kws: list[str] = []
        # 1. 技能名称本身就是最强触发词
        name = skill.name.strip()
        if name:
            kws.append(name)
            # 名称中的各段（如 web-artifacts-builder → artifacts, builder）
            for seg in name.split('-'):
                if len(seg) >= 3:
                    kws.append(seg)

        # 2. 从描述中提取文件扩展名和关键短语
        desc = skill.description or ''
        if desc:
            # 文件扩展名：.pdf .docx .xlsx .pptx .csv 等
            for m in re.finditer(r'\.\w{2,5}\b', desc):
                ext = m.group(0)  # .pdf, .docx
                kws.append(ext)
                kws.append(ext.lstrip('.'))  # pdf, docx
            # 描述中的中文关键词（2-4字）
            for m in re.finditer(r'[\u4e00-\u9fff]{2,4}', desc):
                kws.append(m.group())

        # 3. 通用别名：已知文件类型的常见中英文同义词
        _ALIASES: dict[str, list[str]] = {
            'pptx': ['ppt', '幻灯片', '演示文稿', 'deck', 'slides', 'presentation'],
            'docx': ['doc', 'word', '文档', '报告', 'letter', 'memo', '模板'],
            'xlsx': ['excel', '表格', 'spreadsheet', '电子表格'],
            'pdf': ['PDF'],
            'algorithmic': ['生成艺术', '算法艺术', 'generative art'],
            'canvas': ['海报', 'poster', 'art'],
            'doc': ['文档', '文档协作', '提案', 'proposal', '技术规范', 'spec'],
            'frontend': ['UI', '界面设计', '前端设计'],
            'internal': ['内部通信', '状态报告', 'status report', '周报', '月报'],
            'skill': ['创建技能', '编辑技能', '优化技能', 'skill', 'evaluate skill'],
            'theme': ['主题', '样式', 'styling', '配色'],
            'artifacts': ['artifact', '组件', 'component'],
            'webapp': ['web应用', '前端测试', 'playwright', '前端页面', '测试页面'],
        }
        for key, aliases in _ALIASES.items():
            if key in name.lower() or any(k.lower() == key for k in kws):
                kws.extend(aliases)

        # 去重并保留顺序
        seen: set[str] = set()
        unique: list[str] = []
        for kw in kws:
            kw = kw.strip().lower()
            if kw and len(kw) >= 2 and kw not in seen:
                seen.add(kw)
                unique.append(kw)
        return unique

    def count(self) -> int:
        """返回技能总数。"""
        return len(self._skills)

    def active_count(self) -> int:
        """返回已启用技能数。"""
        return sum(1 for s in self._skills.values() if s.enabled)