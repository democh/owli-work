"""意图路由器：两阶段多标签意图识别，驱动工具组动态加载。

架构（关键词快速路径 + LLM 语义兜底）：
- 第一层：关键词预筛（detect_groups_with_confidence），零延迟。
  某组命中关键词数 ≥ 阈值即视为高置信，直接采用，跳过 LLM。
- 第二层：LLM 多标签分类（llm_detect_groups），仅当关键词未命中
  或低置信时触发，用于覆盖同义词/隐含意图等语义表达。设严格超时，
  超时/失败降级为关键词结果，绝不阻塞主流程。
- route_groups：两层编排入口。

命中后对应工具组的 schema 和使用指南才注入本轮 LLM 请求，降低 token。

架构要点：
- ALWAYS_ON_TOOLS：核心常驻工具，每轮始终可用
- TOOL_GROUPS：7 个领域组，按意图命中动态激活
- 累积策略：会话中已激活的组保持可用，上下文压缩时重置
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..core.llm import LLMClient

logger = logging.getLogger(__name__)

# ── 核心常驻工具（始终加载）──────────────────────────────────
ALWAYS_ON_TOOLS: set[str] = {
    # 文件操作
    "read_file",
    "write_file",
    "edit_file",
    "list_dir",
    "glob",
    "grep",
    # 执行
    "run_shell",
    "run_code",
    # 其他核心
    "share_file",
    "update_plan",
    "web_search",
    "fetch_page",
}

# ── 领域工具组定义 ──────────────────────────────────────────
# 每组含：tools(工具名集合)、guide(md指南路径)、keywords(触发关键词)
TOOL_GROUPS: dict[str, dict] = {
    "browser": {
        "tools": {
            "browser_open",
            "browser_navigate",
            "browser_snapshot",
            "browser_click",
            "browser_fill",
            "browser_press",
            "browser_scroll",
            "browser_screenshot",
            "browser_close",
            "browser_task",
        },
        "guide": "system/browser.md",
        "desc": "网页浏览与自动化操作：打开网站、点击、填表、滚动、截图等",
        "keywords": [
            "浏览器", "网页", "打开网站", "打开网页", "截图", "click",
            "browser", "登录网站", "页面", "网页操作", "scroll",
            "点击按钮", "填表", "填写表单", "网站操作", "浏览网页",
            "网页截图", "自动化操作", "navigate", "关闭浏览器",
        ],
    },
    "db": {
        "tools": {
            "db_connect",
            "db_query",
            "db_list_tables",
            "db_disconnect",
            "db_sqlite_create",
            "db_sqlite_list",
            "db_create_table",
            "db_describe",
            "db_list_connections",
        },
        "guide": "system/database.md",
        "desc": "数据库操作：连接数据库、执行 SQL 查询、建表、查看表结构（MySQL/PostgreSQL/SQLite）",
        "keywords": [
            "数据库", "sql", "查询数据", "建表", "sqlite", "mysql",
            "postgres", "postgresql", "db_", "表结构", "插入数据",
            "数据库连接", "sql查询", "建数据库", "列出表", "表字段",
            "断开数据库", "数据查询",
        ],
    },
    "cron": {
        "tools": {
            "cron_create_task",
            "cron_list_tasks",
            "cron_update_task",
            "cron_delete_task",
            "cron_run_task",
            "cron_toggle_task",
        },
        "guide": "system/cron.md",
        "desc": "定时任务与周期调度：创建/管理 cron 风格的定时任务，定时执行命令或指令",
        "keywords": [
            "定时", "cron", "计划任务", "定时执行", "定时触发",
            "周期任务", "定时器", "定时运行", "定时调用", "定时任务",
            "每隔", "每天", "每小时", "定时发", "定时提醒",
        ],
    },
    "api": {
        "tools": {
            "api_list_projects",
            "api_get_project",
            "api_list_requests",
            "api_list_environments",
            "api_execute_request",
            "api_run_sequence",
        },
        "guide": "system/api.md",
        "desc": "API 接口测试：管理测试项目、执行 HTTP 请求与请求序列（类 Postman）",
        "keywords": [
            "api", "接口", "请求", "postman", "接口测试",
            "http请求", "api测试", "接口调用", "api项目",
            "api请求", "接口请求", "rest", "接口项目", "api执行",
        ],
    },
    "memory": {
        "tools": {
            "memory_list",
            "memory_read",
            "memory_write",
            "memory_search",
            "memory_update",
            "memory_delete",
        },
        "guide": "system/memory.md",
        "desc": "记忆与经验：读写、搜索、更新、删除长期记忆与历史经验",
        "keywords": [
            "记忆", "记住", "经验", "历史", "memory",
            "回忆", "之前说过", "记录下来", "保存经验",
            "查记忆", "读取记忆", "搜索记忆", "更新记忆",
            "删除记忆", "记忆库", "之前提到",
        ],
    },
    "ssh": {
        "tools": {
            "ssh_connect",
            "ssh_exec",
            "ssh_disconnect",
            "ssh_list_connections",
        },
        "guide": "system/ssh.md",
        "desc": "远程服务器：通过 SSH 连接远程主机、执行远程命令",
        "keywords": [
            "ssh", "远程服务器", "远程连接", "连接服务器",
            "远程执行", "远程命令", "主机连接", "ssh连接",
            "远程主机", "服务器连接", "ssh执行", "断开ssh",
            "ssh连接历史", "远程登录",
        ],
    },
    "calendar": {
        "tools": {
            "calendar_add_event",
            "calendar_list_events",
            "calendar_update_event",
            "calendar_delete_event",
        },
        "guide": "system/calendar.md",
        "desc": "日历日程：添加、查询、更新、删除日历事件与会议安排",
        "keywords": [
            "日历", "日程", "事件", "提醒", "calendar",
            "安排", "会议", "日历事件", "添加日程", "列出日程",
            "更新日程", "删除日程", "日程安排", "日历提醒",
        ],
    },
}

# 构建反查索引：工具名 -> 组名
_TOOL_TO_GROUP: dict[str, str] = {}
for _grp, _info in TOOL_GROUPS.items():
    for _t in _info["tools"]:
        _TOOL_TO_GROUP[_t] = _grp


def detect_groups(text: str) -> set[str]:
    """基于关键词匹配检测用户输入命中的工具组。

    纯字符串包含匹配，零延迟。采用宽松策略：只要文本中包含
    任一关键词即命中该组，宁多勿少。

    Args:
        text: 用户输入文本

    Returns:
        命中的工具组名集合（可能为空集，表示仅核心工具即可）
    """
    if not text:
        return set()
    lowered = text.lower()
    hit: set[str] = set()
    for group_name, info in TOOL_GROUPS.items():
        for kw in info["keywords"]:
            if kw in lowered:
                hit.add(group_name)
                break
    return hit


def get_active_tool_names(active_groups: set[str]) -> set[str]:
    """返回当前活跃的工具名集合 = 核心常驻 ∪ 已激活领域组。

    Args:
        active_groups: 已激活的领域组名集合

    Returns:
        完整的活跃工具名集合
    """
    tools = set(ALWAYS_ON_TOOLS)
    for grp in active_groups:
        info = TOOL_GROUPS.get(grp)
        if info:
            tools |= info["tools"]
    return tools


def get_group_for_tool(tool_name: str) -> str | None:
    """反查工具所属的领域组名。

    Args:
        tool_name: 工具名

    Returns:
        组名，若为核心工具或不存在的工具则返回 None
    """
    return _TOOL_TO_GROUP.get(tool_name)


# ── 第一层：关键词预筛（含置信度）────────────────────────────
def detect_groups_with_confidence(text: str) -> tuple[set[str], int]:
    """关键词预筛，同时返回命中组与最大单组命中关键词数。

    Args:
        text: 用户输入文本

    Returns:
        (命中组名集合, 所有组中单组最大命中关键词数)。
        最大命中数用于判断高置信（≥阈值则可跳过 LLM）。
    """
    if not text:
        return set(), 0
    lowered = text.lower()
    hit: set[str] = set()
    max_hits = 0
    for group_name, info in TOOL_GROUPS.items():
        cnt = 0
        for kw in info["keywords"]:
            if kw in lowered:
                cnt += 1
        if cnt > 0:
            hit.add(group_name)
            if cnt > max_hits:
                max_hits = cnt
    return hit, max_hits


# ── 第二层：LLM 多标签分类 ─────────────────────────────────────
def llm_detect_groups(text: str, llm: "LLMClient") -> set[str]:
    """调用 LLM 进行多标签意图分类，返回需要激活的领域组。

    使用结构化 JSON 输出（response_format），解析后仅保留合法组名。
    调用方负责异常/超时控制（见 route_groups）。

    Args:
        text: 用户输入文本
        llm: LLMClient 实例

    Returns:
        合法领域组名集合（可能为空）
    """
    # 延迟导入，避免模块循环依赖
    from ..prompts import build_intent_prompt

    prompt = build_intent_prompt(text)
    resp = llm.chat(
        [{"role": "user", "content": prompt}],
        stream=False,
        response_format={"type": "json_object"},
    )
    content = resp.get("choices", [{}])[0].get("message", {}).get("content") or ""
    if not content:
        return set()
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return set()
    raw_groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(raw_groups, list):
        return set()
    return {g for g in raw_groups if isinstance(g, str) and g in TOOL_GROUPS}


# ── 两阶段编排入口 ────────────────────────────────────────────
def route_groups(
    text: str,
    llm: "LLMClient | None" = None,
    *,
    enabled: bool = True,
    high_conf_threshold: int = 2,
    timeout: float = 4.0,
) -> set[str]:
    """两阶段意图路由：关键词快速路径 + LLM 语义兜底。

    - 关键词高置信（某组命中≥阈值）→ 直接返回关键词结果，跳过 LLM
    - 否则若 enabled 且提供 llm → 超时可控地调用 LLM，与关键词结果取并集；
      超时/异常降级为关键词结果
    - enabled=False 或无 llm → 退回纯关键词

    Args:
        text: 用户输入文本
        llm: 用于意图分类的 LLMClient，为 None 时仅用关键词
        enabled: 是否启用 LLM 兜底层
        high_conf_threshold: 高置信阈值（单组命中关键词数 ≥ 此值即跳过 LLM）
        timeout: LLM 调用超时（秒）

    Returns:
        需要激活的领域组名集合
    """
    kw_groups, max_hits = detect_groups_with_confidence(text)

    # 高置信快速路径：关键词强命中，无需 LLM
    if max_hits >= high_conf_threshold:
        return kw_groups

    # 未启用或无可用 LLM：退回纯关键词
    if not enabled or llm is None:
        return kw_groups

    # P16: 低置信/未命中：提交到模块级共享 pool，避免高频 route 时重复创建/销毁线程。
    # 超时/异常只 cancel 本 future；残留任务依靠 LLM 自身超时回收。
    try:
        future = _get_router_pool().submit(llm_detect_groups, text, llm)
    except RuntimeError as e:
        logger.warning(f"router pool 不可用，降级为关键词结果: {e}")
        return kw_groups
    try:
        llm_groups = future.result(timeout=timeout)
        return kw_groups | llm_groups
    except Exception as e:  # 含 TimeoutError，降级为关键词结果
        future.cancel()
        logger.warning(f"LLM 意图分类失败/超时，降级为关键词结果: {e}")
        return kw_groups


# P16: 模块级共享线程池（daemon 线程，不阻止进程退出）。
# 惰性创建：首次 route_groups 需要 LLM 兜底时才分配，避免非交互入口无谓创建线程。
_ROUTER_POOL: ThreadPoolExecutor | None = None


def _get_router_pool() -> ThreadPoolExecutor:
    global _ROUTER_POOL
    if _ROUTER_POOL is None:
        _ROUTER_POOL = ThreadPoolExecutor(
            max_workers=4,
            thread_name_prefix="intent-router",
        )
    return _ROUTER_POOL

