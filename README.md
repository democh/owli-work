# Owli Work


---

## 目录

- [项目概述](#项目概述)
- [系统架构](#系统架构)
- [三大子系统](#三大子系统)
  - [owli-work-server（后端）](#owli-work-server后端)
  - [owli-work-frontend（前端）](#owli-work-frontend前端)
- [Agent 核心引擎](#agent-核心引擎)
  - [Codex 式主循环](#codex-式主循环)
  - [意图路由系统](#意图路由系统)
  - [上下文治理](#上下文治理)
  - [工具系统](#工具系统)
  - [安全策略与人机确认](#安全策略与人机确认)
- [领域能力模块](#领域能力模块)
  - [浏览器自动化](#浏览器自动化)
  - [SSH 远程终端](#ssh-远程终端)
  - [数据库管理](#数据库管理)
  - [行情量化分析](#行情量化分析)
  - [代码智能引擎](#代码智能引擎)
  - [Git 版本控制](#git-版本控制)
  - [API 测试平台](#api-测试平台)
  - [日历行程管理](#日历行程管理)
  - [定时任务调度](#定时任务调度)
  - [记忆系统](#记忆系统)
  - [自进化系统](#自进化系统)
  - [技能系统](#技能系统)
  - [项目管理](#项目管理)
  - [沙箱与执行策略](#沙箱与执行策略)
- [IM 渠道集成](#im-渠道集成)
- [前端 UI 体系](#前端-ui-体系)
  - [整体布局](#整体布局)
  - [面板系统](#面板系统)
  - [聊天渲染](#聊天渲染)
  - [状态管理](#状态管理)
- [Prompt 工程](#prompt-工程)
- [技术栈](#技术栈)
- [项目目录结构](#项目目录结构)
- [快速开始](#快速开始)
  - [环境要求](#环境要求)
  - [安装与配置](#安装与配置)
  - [启动方式](#启动方式)
- [配置参考](#配置参考)
- [技能列表](#技能列表)

---

## 项目概述

Owli Work 是一个**从零构建的 AI Agent 系统**，不依赖 LangChain / AutoGen 等第三方 Agent 框架。项目由两个子项目组成：

| 子项目 | 定位 | 技术 |
|--------|------|------|
| `owli-work-server` | Agent 后端服务 | Python / FastAPI / OpenAI SDK |
| `owli-work-frontend` | Web 前端界面 | React 19 / Vite / Tailwind CSS 4 |

核心特性：
- **Codex 式极简主循环** — 单一 while 循环，信任模型原生能力
- **两阶段意图路由** — 关键词预筛 + LLM 语义兜底，按需加载工具组
- **分层上下文窗口** — Token 追踪、压缩、循环检测、安全护栏注入
- **40+ 内置工具** — 文件/Shell/搜索/浏览器/SSH/数据库/行情/Git/API/日历/定时等
- **浏览器自动化** — Patchright 引擎 + AX 树 + Screencast + Vision Agent
- **代码智能** — Tree-sitter 多语言符号提取 + 语义搜索 + 向量嵌入
- **多模型配置** — 主模型/浏览器模型/规划模型/路由模型可独立配置
- **自进化系统** — 对话后自动反思、经验提取、用户画像
- **IM 渠道** — 飞书/钉钉机器人长连接集成

---

## 系统架构

```
┌─────────────────────────────────────────────────────────────────┐
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  ┌─────────────────────────────────────────────────────┐  │  │
│  │  │              FastAPI + WebSocket                     │  │  │
│  │  │  ┌──────────┐  ┌──────────┐  ┌──────────────────┐  │  │  │
│  │  │  │  Agent   │  │  Tool    │  │   Domain Mods    │  │  │  │
│  │  │  │  Engine  │  │  Registry│  │ Browser/SSH/DB/..│  │  │  │
│  │  │  └──────────┘  └──────────┘  └──────────────────┘  │  │  │
│  │  └─────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  WebView: owli-work-frontend (React 19)              │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

**通信协议：**
- 前端 ↔ 后端：REST API (`/api/*`) + WebSocket (`/ws/chat`, `/ws/browser`, `/ws/ssh`)
- IM 渠道 ↔ 后端：飞书长连接 / 钉钉 Stream 模式

---

## 三大子系统

### owli-work-server（后端）

Python 后端，承载 Agent 核心引擎、工具系统、Web API 和所有领域模块。

**入口命令：**
```bash
owli-work-server                  # 交互式 REPL（默认）
owli-work-server --web            # Web 界面模式
owli-work-server --workspace DIR  # 指定工作空间
owli-work-server cron list        # 定时任务管理
```

### owli-work-frontend（前端）

React 19 SPA 前端，提供完整的 IDE 式交互界面。开发时通过 Vite proxy 代理到后端 `127.0.0.1:8000`。


1. 启动 Python 后端 sidecar（支持 `uv run` / `python -m` / PyInstaller 打包二进制）
2. 健康检查轮询等待后端就绪
3. 加载前端 WebView
4. 应用退出时自动终止后端进程

---

## Agent 核心引擎

### Codex 式主循环

位于 `agent/agent.py`，采用极简 agentic 循环设计：

```
理解(用户输入) → 工具调用 → 结果注入 → 理解 → ... → 最终回复
```

核心能力：
- **上下文管理** — Token 追踪、分层压缩、循环检测、Guardrails/Skills 注入
- **HITL 确认** — 高风险操作需用户确认（`all` / `risky` / `none` 三档）
- **ReWOO 并行** — 无依赖关系的工具并行执行（ThreadPoolExecutor）
- **多模态截图** — 浏览器操作截图自动分析注入
- **停止机制** — 用户可随时中断（Ctrl+C 或 WebSocket `stop` 信号）
- **update_plan 工具** — 模型自主维护任务计划，前端实时渲染

### 意图路由系统

位于 `tool/intent_router.py`，两阶段多标签意图识别：

1. **第一层：关键词预筛** — 零延迟，某组命中关键词数 ≥ 阈值即高置信采用
2. **第二层：LLM 语义兜底** — 仅当关键词未命中时触发，严格超时（默认 4s），超时降级

**工具分组策略：**

| 分组 | 包含工具 | 触发场景 |
|------|----------|----------|
| **常驻工具** | read_file, write_file, edit_file, run_shell, grep, glob, web_search 等 | 始终加载 |
| **browser** | browser_open, navigate, click, fill, screenshot 等 | 网页浏览与自动化 |
| **ssh** | ssh_connect, ssh_exec, ssh_disconnect 等 | 远程服务器操作 |
| **database** | db_connect, db_query, db_list_tables 等 | 数据库操作 |
| **quant** | get_kline, draw_line, run_strategy 等 | 行情量化分析 |
| **calendar** | calendar_add/list/update/delete_event | 日历行程 |
| **cron** | cron_create/list/update/delete/run_task | 定时任务 |
| **api** | api_list_projects, execute_request, run_sequence | API 测试 |

累积策略：会话中已激活的组保持可用，上下文压缩时重置。

### 上下文治理

位于 `agent/context.py`，智能上下文构建器：

- **@file 引用** — 自动读取并注入引用文件内容
- **语义搜索** — 相关代码片段自动注入
- **Git diff** — 讨论代码变更时自动注入
- **Token 预算控制** — 超过阈值（默认 850K）触发分层压缩
- **循环检测** — 检测最近 N 轮是否重复（Jaccard 相似度），注入警告
- **自适应 Schema 裁剪** — 自动移除未使用工具的 schema
- **推测性预执行** — Streaming 模式下预执行可能的工具调用
- **工具结果折叠** — 仅最近 N 轮保留完整工具结果，更早的折叠为摘要
- **Auto-Context** — 自动发现相关文件和实体

### 工具系统

位于 `tool/` 目录，统一注册表架构：

- **ToolRegistry** — 集中管理工具，提供 schema 列表与统一调用入口
- **动态启用/禁用** — 运行时按需激活或禁用工具
- **Schema 排序** — 按工具名字母序排序，最大化 Prefix Cache 命中率
- **ToolCache** — 工具结果缓存，避免重复调用
- **ToolError** — 结构化错误传递，包含错误码、消息和建议

**内置工具清单：**

| 工具名 | 功能 |
|--------|------|
| `read_file` | 读取文件内容（支持行范围） |
| `write_file` | 写入文件（自动创建目录） |
| `edit_file` | 编辑文件（基于搜索替换） |
| `list_dir` | 列出目录内容 |
| `glob` | 按模式查找文件 |
| `grep` | 文件内容搜索（正则） |
| `run_shell` | 执行 Shell 命令 |
| `run_code` | 执行代码片段（20+ 语言） |
| `share_file` | 分享文件（触发前端下载） |
| `web_search` | 百度网页搜索 + 正文提取 |
| `fetch_page` | 抓取网页正文（httpx + Scrapling 双引擎） |
| `update_plan` | 更新任务计划 |
| `search_symbols` | 搜索代码符号定义 |
| `find_references` | 查找符号引用 |
| `search_code` | 代码语义搜索 |
| `semantic_search` | 向量语义搜索 |
| `get_project_structure` | 获取项目结构树 |
| `get_diagnostics` | 获取代码诊断信息 |

### 安全策略与人机确认

- **Shell 黑名单** — 危险命令拦截（`rm -rf /`, `mkfs`, `fork bomb` 等）
- **路径安全检查** — 禁止目录穿越和系统目录访问
- **HITL 模式** — `all`（全部确认）/ `risky`（仅高危确认）/ `none`（直接放行）
- **命令白名单/黑名单** — 按执行策略级别控制自动执行范围

---

## 领域能力模块

### 浏览器自动化

位于 `browser/` 目录，基于 **Patchright**（Playwright 反检测增强版）引擎：

| 组件 | 功能 |
|------|------|
| `session.py` | 浏览器会话封装：CDP 通信、Screencast 实时帧推送、AriaSnapshot |
| `automation.py` | 页面自动化：导航、点击、填写、滚动、等待 |
| `vision_agent.py` | 视觉 Agent：截图 + AX 树融合分析，多模态决策 |
| `recorder.py` | 操作录制：记录用户操作步骤为 JSON |
| `replayer.py` | 操作回放：按录制步骤自动重放 |
| `manager.py` | 浏览器生命周期管理 |
| `tools.py` | Agent 工具组（10 个工具） |
| `ws_handler.py` | WebSocket 处理器（Screencast 帧推送到前端） |

**核心特性：**
- **AX 树 + DOM 坐标融合** — 无障碍树结构与像素坐标双重定位
- **Set-of-Marks 视觉标注** — 在页面上叠加编号标注辅助模型理解
- **Screencast 实时监控** — CDP 帧推送到前端实时预览
- **多模态模式** — 每次操作自动附带截图分析（需 Vision 模型）
- **录制与回放** — 完整操作记录与自动重放
- **对话框自动处理** — accept/dismiss 可配置

### SSH 远程终端

位于 `ssh/` 目录，基于 **asyncssh**：

- SSH 连接管理（多连接并存）
- 远程命令执行
- PTY 交互式终端（WebSocket 双向通信）
- 连接信息持久化（JSON 存储）
- Agent 工具组（ssh_connect / ssh_exec / ssh_disconnect 等）

### 数据库管理

位于 `database/` 目录，基于 **SQLAlchemy + asyncio**：

- **多引擎支持** — SQLite / MySQL（aiomysql）/ PostgreSQL（asyncpg）
- **连接管理** — 多连接并存，连接信息持久化
- **SQLite 管理** — 本地 SQLite 文件管理（建表/查表/导入）
- **SQL 执行** — 读/写操作，结果格式化返回
- **Schema 查询** — 表结构、列信息、索引
- **Agent 工具组** — db_connect / db_query / db_list_tables 等

### 行情量化分析

位于 `market/` 目录，专业级量化分析模块：

**数据源（三源可插拔）：**

| Provider | 特点 |
|----------|------|
| `akshare` | A 股全量行情，日线/分钟线 |
| `baostock` | 历史行情，稳定可靠 |
| `mootdx` | 通达信本地数据，分钟线高频 |

**指标计算：**
- 基础指标：MA / EMA / MACD / RSI / KDJ / BOLL 等（TA-Lib 优先，纯 Python 兜底）
- 结构分析：支撑/阻力位检测、供需区识别
- 形态识别：K 线形态（锤子线/十字星/吞没等）
- 多时间框架分析

**策略引擎：**
- YAML DSL 定义策略规则
- 回测引擎（信号生成 + 绩效统计）
- 内置策略模板（突破回踩、均线交叉、反转形态、SMC 需求区等）

**可视化工具：**
- 画线工具（趋势线/水平线/斐波那契/通道/供给需求区等 20+ 类型）
- 标注工具（文字标注、交易标记）
- 信号发射（带免责声明）
- 前端 K 线图表实时渲染（klinecharts）

### 代码智能引擎

位于 `intelligence/` 目录，基于 **Tree-sitter + sqlite-vec**：

- **符号提取** — 支持 15+ 语言（Python/JS/TS/Go/Rust/Java/C/C++/Ruby/PHP/C#/Bash/HTML/CSS）
- **符号搜索** — 按名称/类型/语言/文件模式模糊查找
- **引用查找** — 追踪符号在代码中的使用位置
- **语义搜索** — ONNX 嵌入模型 + sqlite-vec 向量检索
- **文件监听** — Watchdog 实时监听文件变更，增量更新索引
- **依赖图** — 分析文件间的 import/require 依赖关系

### Git 版本控制

位于 `git_ops/` 目录，基于 **GitPython**：

- 仓库状态查看（分支/暂存/远程跟踪）
- 文件 diff 查看（unified diff 格式）
- 提交（commit）与回滚（rollback）
- 分支管理（创建/切换）
- 提交历史查看
- 前端 Git Diff 视图渲染

### API 测试平台

位于 `api/` 目录，类 Postman 的 API 测试能力：

- **项目管理** — 多项目隔离，JSON 文件持久化
- **请求构建** — Method / URL / Headers / Body / Query 完整配置
- **环境管理** — 多环境切换（dev/staging/prod），变量替换
- **认证配置** — Bearer / API Key / Basic Auth
- **请求执行** — 基于 httpx 异步执行
- **编排序列** — 多请求按顺序执行，支持变量传递
- **OpenAPI 导入** — 从 Swagger/OpenAPI JSON 导入
- **Agent 工具组** — api_list_projects / execute_request / run_sequence 等

### 日历行程管理

位于 `schedule/` 目录，SQLite 持久化日历：

- 添加/查询/更新/删除行程
- 支持分类（work / personal / important / other）
- 时间范围查询
- 前端多视图渲染（月/周/日/议程）
- Agent 工具组（calendar_add/list/update/delete_event）

### 定时任务调度

位于 `cron/` 目录，完整的 cron 调度系统：

- **任务类型** — `shell`（执行命令）/ `agent`（发送提示词给 Agent）
- **调度方式** — 标准 5 字段 cron 表达式 + 特殊别名（@hourly/@daily/@weekly/@monthly）
- **一次性任务** — 支持 ISO8601 定时触发
- **守护进程** — 独立调度器，30s 轮询间隔
- **执行历史** — 记录每次执行状态
- **CLI 管理** — `cron list/run/daemon/enable/disable/remove/logs`
- **Agent 工具组** — cron_create/list/update/delete/run/toggle_task

### 记忆系统

位于 `memory/` 目录，基于 Markdown 文件的持久记忆：

- 每条记忆为一个 `.md` 文件（YAML frontmatter + 正文）
- 分类：project / user / knowledge / general / conversation
- 关键词标注与检索
- 记忆 CRUD 工具（memory_save / memory_search / memory_list / memory_delete）
- 供自进化系统写入经验教训

### 自进化系统

位于 `evolution/` 目录，Agent 自学习能力：

| 组件 | 功能 |
|------|------|
| `evolver.py` | 对话后自动反思：异步提取经验教训、工具洞察、用户偏好 |
| `metrics.py` | 指标收集器：工具调用统计、成功率、耗时分析 |
| `user_profile.py` | 用户画像：偏好识别、使用模式分析 |
| `prompt_adapter.py` | Prompt 适配器：根据画像动态调整提示 |
| `scheduler.py` | 进化调度器：控制深度分析频率 |

### 技能系统

位于 `skill/` 目录，可扩展的能力插件：

- 技能以 Markdown 文件（`SKILL.md`）定义
- 运行时动态加载到 System Prompt
- 支持启用/禁用/查看详情
- 技能目录：`workspace/skills/`

### 项目管理

位于 `project/` 目录，多项目生命周期管理：

- **三种导入方式** — 本地文件夹 / Git Clone / ZIP 解压
- **自动检测** — 语言识别（30+ 扩展名）+ 框架检测（package.json/pyproject.toml 等标记文件）
- **项目切换** — 工作空间和 Agent 上下文联动
- **项目状态** — active / archived / error

### 沙箱与执行策略

位于 `sandbox/` 目录，安全执行环境：

- **执行策略三级** — `suggest`（全部确认）/ `auto_edit`（文件自动，命令确认）/ `full_auto`（全自动）
- **文件快照** — 修改前自动备份，支持回滚
- **挂起队列** — 待确认操作排队处理
- **路径安全** — 正则校验 + 黑名单目录保护

---

## IM 渠道集成

位于 `channel/` 目录，WebSocket 长连接对接 IM 平台：

| 平台 | SDK | 模式 |
|------|-----|------|
| 飞书 | `lark-oapi` | 长连接（无需公网 IP） |
| 钉钉 | `dingtalk-stream` | Stream 模式 |

- **ChannelManager** — 统一生命周期管理
- **渠道会话** — 独立会话管理，空闲超时自动回收
- **消息去重** — 5 分钟去重缓存
- **文件处理** — 图片识别、Markdown 渲染
- 与 FastAPI Web 服务并行运行

---

## 前端 UI 体系

### 整体布局

```
┌──────────┬────────────────────────────┬──────────────┐
│          │         TopBar             │              │
│          ├────────────────────────────┤   Right      │
│ Sidebar  │        ChatArea            │   Panel      │
│          ├────────────────────────────┤              │
│          │        InputArea           │              │
└──────────┴────────────────────────────┴──────────────┘
```

- **Sidebar** — 会话列表、项目卡片、模式切换（Work/Code）、设置入口
- **TopBar** — 标题、模型信息、快捷操作
- **ChatArea** — 消息流渲染（Markdown/代码块/图表/工具调用/确认卡片）
- **InputArea** — 多行输入、文件上传、快捷键
- **RightPanel** — 上下文面板（浏览器/SSH/数据库/代码编辑器/行情/日历等）

### 面板系统

| 面板 | 功能 |
|------|------|
| `BrowserViewPanel` | 浏览器 Screencast 实时预览 + 操作日志 |
| `SSHViewPanel` | SSH 终端（xterm.js） |
| `DatabasePanel` | SQL 编辑器 + 查询结果 + Schema 侧栏 |
| `CodePanel` | Monaco 代码编辑器 + 文件浏览器 + Git Diff |
| `MarketViewPanel` | K 线图表（klinecharts）+ 指标面板 |
| `ChangesPanel` | Git 变更文件列表 + Diff 预览 |
| `CalendarPanel` | 日历多视图（月/周/日/议程） |

### 聊天渲染

`MarkdownContent` 组件支持丰富的内容格式：

- **Markdown** — react-markdown + remark-gfm + remark-breaks
- **代码高亮** — highlight.js
- **数学公式** — KaTeX（remark-math + rehype-katex）
- **Mermaid 图表** — 流程图/时序图/甘特图等
- **ECharts 图表** — 柱状图/折线图/饼图等
- **K 线图表** — klinecharts 专业 K 线渲染
- **HTML 预览** — iframe 内嵌预览
- **SVG 预览** — 矢量图直接渲染
- **Diff 视图** — 代码变更对比
- **文件卡片** — 文件交付展示（下载/预览）
- **工具调用块** — 展开/折叠工具执行详情
- **确认卡片** — Human-in-the-Loop 审批交互
- **搜索卡片** — 网页搜索结果展示
- **计划块** — 任务计划进度展示
- **Admonition** — 提示/警告/注意事项块

### 状态管理

基于 **Zustand** 的轻量状态管理：

| Store | 职责 |
|-------|------|
| `chatStore` | 消息列表、发送状态、会话上下文 |
| `wsConnection` | WebSocket 连接管理、消息分发 |
| `agentStore` | Agent 状态、模型配置、工具列表 |
| `browserStore` | 浏览器状态、Screencast 帧 |
| `sshStore` | SSH 连接、终端数据 |
| `databaseStore` | 数据库连接、查询结果 |
| `editorStore` | 编辑器状态、文件树 |
| `marketStore` | 行情数据、图表配置 |
| `projectStore` | 项目列表、当前项目 |
| `gitStore` | Git 状态、变更列表 |
| `calendarStore` | 日历事件 |
| `apiStore` | API 项目、请求、环境 |
| `uiStore` | UI 全局状态（面板可见性、主题） |

**PanelBus** — 面板联动总线（`hooks/usePanelBus.ts`），统一调度右侧面板的打开/关闭/切换。

---

## Prompt 工程

位于 `prompts/` 目录，模块化 Prompt 体系：

```
prompts/
├── md/
│   ├── system/          # System Prompt 片段
│   │   ├── system.md        # 核心系统提示
│   │   ├── code_agent.md    # Code Agent 专用提示
│   │   ├── tools.md         # 工具使用指南
│   │   ├── guardrails.md    # 安全护栏
│   │   ├── browser.md       # 浏览器操作指南
│   │   ├── ssh.md           # SSH 操作指南
│   │   ├── database.md      # 数据库操作指南
│   │   ├── market_analyst.md # 行情分析师角色
│   │   ├── quant.md         # 量化工具指南
│   │   ├── calendar.md      # 日历工具指南
│   │   ├── cron.md          # 定时任务指南
│   │   ├── api.md           # API 测试指南
│   │   ├── memory.md        # 记忆系统指南
│   │   ├── skills.md        # 技能系统指南
│   │   ├── intent.md        # 意图识别提示
│   │   └── code_guardrails.md # 代码安全护栏
│   ├── vision/          # 视觉 Agent Prompt
│   ├── context/         # 上下文压缩 Prompt
│   ├── messages/        # 系统消息模板
│   └── evolution/       # 自进化反思 Prompt
├── builder.py           # Prompt 构建器（动态组装）
├── messages.py          # 消息构造函数
└── __init__.py          # 统一导出
```

- **动态组装** — 根据意图路由结果，仅注入相关工具组的使用指南
- **分层注入** — System Prompt = 核心 + 工具 + 领域 + Guardrails + Skills
- **Go-template 风格** — 使用 `{variable}` 占位符，运行时替换

---

## 技术栈

### 后端

| 组件 | 技术 |
|------|------|
| Web 框架 | FastAPI + Uvicorn |
| LLM 调用 | OpenAI SDK（兼容 DeepSeek/Kimi 等） |
| 浏览器引擎 | Patchright（Playwright 反检测版） |
| SSH | asyncssh |
| 数据库 ORM | SQLAlchemy 2.0 + asyncio |
| 数据库驱动 | aiosqlite / aiomysql / asyncpg |
| 代码解析 | Tree-sitter（15+ 语言） |
| 向量搜索 | sqlite-vec + ONNX Runtime + Tokenizers |
| 行情数据 | akshare / baostock / mootdx |
| 技术指标 | TA-Lib（C 库）+ numpy 兜底 |
| 文件监听 | Watchdog |
| 定时调度 | croniter |
| IM 集成 | dingtalk-stream / lark-oapi |
| HTTP 客户端 | httpx |
| 网页抓取 | Scrapling（StealthyFetcher） |
| 文档解析 | python-docx / openpyxl / python-pptx / PyPDF2 |
| Git | GitPython |
| 构建 | Hatchling |
| 包管理 | uv |

### 前端

| 组件 | 技术 |
|------|------|
| 框架 | React 19 |
| 构建 | Vite 8 |
| 样式 | Tailwind CSS 4 |
| UI 组件 | Radix UI + Lucide Icons + CVA |
| 代码编辑器 | Monaco Editor |
| 终端 | xterm.js 6 |
| 图表 | ECharts 6 + klinecharts 9 |
| Markdown | react-markdown + remark-gfm + rehype-katex |
| 图表描述 | Mermaid 11 |
| 状态管理 | Zustand 5 |
| 路由 | React Router 7 |
| 面板 | react-resizable-panels |
| 测试 | Vitest + Testing Library |
| Lint | oxlint |
| 语言 | TypeScript 6 |


| 组件 | 技术 |
|------|------|
| 语言 | Rust |

---

## 项目目录结构

```
owli-work/
├── owli-work-server/          # 后端服务
│   ├── src/owli_work_server/
│   │   ├── agent/                 # Agent 核心引擎
│   │   │   ├── agent.py           #   主循环（Codex 式）
│   │   │   ├── context.py         #   上下文构建器
│   │   │   ├── turn_board.py      #   TurnBoard 轻量黑板
│   │   │   └── speculative.py     #   推测性预执行
│   │   ├── api/                   # API 测试模块
│   │   │   ├── executor.py        #   HTTP 请求执行器
│   │   │   ├── models.py          #   数据模型
│   │   │   ├── openapi_parser.py  #   OpenAPI 导入
│   │   │   ├── project_store.py   #   项目持久化
│   │   │   └── tools.py           #   Agent 工具注册
│   │   ├── browser/               # 浏览器自动化
│   │   │   ├── session.py         #   CDP 会话管理
│   │   │   ├── automation.py      #   页面自动化
│   │   │   ├── vision_agent.py    #   视觉 Agent
│   │   │   ├── recorder.py        #   操作录制
│   │   │   ├── replayer.py        #   操作回放
│   │   │   ├── manager.py         #   生命周期管理
│   │   │   ├── tools.py           #   Agent 工具
│   │   │   └── ws_handler.py      #   WebSocket 处理
│   │   ├── channel/               # IM 渠道集成
│   │   │   ├── feishu.py          #   飞书机器人
│   │   │   ├── dingtalk.py        #   钉钉机器人
│   │   │   └── session.py         #   渠道会话管理
│   │   ├── config/                # 运行时配置
│   │   ├── core/                  # 核心组件
│   │   │   └── llm.py             #   LLM 客户端
│   │   ├── cron/                  # 定时任务调度
│   │   ├── database/              # 数据库管理
│   │   ├── evolution/             # 自进化系统
│   │   ├── git_ops/               # Git 版本控制
│   │   ├── intelligence/          # 代码智能引擎
│   │   │   ├── extractor.py       #   Tree-sitter 符号提取
│   │   │   ├── indexer.py         #   索引构建
│   │   │   ├── search.py          #   符号/语义搜索
│   │   │   ├── embedder.py        #   向量嵌入
│   │   │   ├── watcher.py         #   文件监听
│   │   │   └── dep_graph.py       #   依赖图
│   │   ├── market/                # 行情量化
│   │   │   ├── providers/         #   数据源（akshare/baostock/mootdx）
│   │   │   ├── indicators/        #   技术指标
│   │   │   ├── strategies/        #   策略引擎
│   │   │   └── tools.py           #   Agent 工具
│   │   ├── memory/                # 记忆系统
│   │   ├── project/               # 项目管理
│   │   ├── prompts/               # Prompt 工程
│   │   │   └── md/                #   Markdown Prompt 模板
│   │   ├── sandbox/               # 沙箱与执行策略
│   │   ├── schedule/              # 日历行程
│   │   ├── session/               # 会话管理
│   │   ├── skill/                 # 技能系统
│   │   ├── ssh/                   # SSH 远程终端
│   │   ├── terminal/              # PTY 终端管理
│   │   ├── tool/                  # 工具系统
│   │   │   ├── registry.py        #   工具注册表
│   │   │   ├── filesystem.py      #   文件操作
│   │   │   ├── shell.py           #   Shell 执行
│   │   │   ├── code_runner.py     #   代码执行（20+ 语言）
│   │   │   ├── search.py          #   搜索工具
│   │   │   ├── web_search.py      #   网页搜索
│   │   │   ├── document_parser.py #   文档解析
│   │   │   ├── intent_router.py   #   意图路由
│   │   │   ├── cache.py           #   工具缓存
│   │   │   └── errors.py          #   结构化错误
│   │   ├── web/                   # Web 后端
│   │   │   ├── app.py             #   FastAPI 应用
│   │   │   └── routers/           #   API 路由（15 个）
│   │   ├── cli.py                 # 命令行入口
│   │   └── __main__.py            # 模块入口
│   ├── tests/                     # 测试
│   ├── pyproject.toml             # 项目配置
│   └── .env.example               # 配置示例
│
├── owli-work-frontend/        # 前端
│   ├── src/
│   │   ├── components/            # UI 组件
│   │   │   ├── workspace/         #   主工作区
│   │   │   ├── sidebar/           #   侧边栏
│   │   │   ├── topbar/            #   顶栏
│   │   │   ├── chat/              #   聊天渲染（20+ 组件）
│   │   │   ├── panel/             #   右侧面板（10 个）
│   │   │   ├── browser/           #   浏览器面板
│   │   │   ├── database/          #   数据库面板
│   │   │   ├── editor/            #   代码编辑器
│   │   │   ├── calendar/          #   日历面板
│   │   │   ├── api/               #   API 测试面板
│   │   │   ├── settings/          #   设置面板
│   │   │   └── common/            #   通用组件
│   │   ├── stores/                # Zustand 状态（13 个）
│   │   ├── hooks/                 # 自定义 Hooks
│   │   ├── lib/                   # 工具库
│   │   ├── App.tsx                # 应用入口
│   │   └── main.tsx               # 挂载入口
│   ├── vite.config.ts             # Vite 配置
│   └── package.json               # 依赖配置
│
│   ├── src-tauri/
│   │   ├── Cargo.toml             # Rust 依赖
│   └── package.json               # Node 依赖
│
└── workspace/                     # 工作空间（运行时数据）
    ├── skills/                    # 技能目录（13 个内置技能）
    ├── databases/                 # 数据库文件
    ├── recordings/                # 浏览器操作录制
    ├── schedules/                 # 日历/定时任务数据
    ├── sessions/                  # 会话持久化
    ├── strategies/                # 量化策略 YAML
    └── browser-data/              # 浏览器用户数据
```

---

## 快速开始

### 环境要求

- **Python** ≥ 3.10
- **Node.js** ≥ 18
- **uv**（Python 包管理器）
- **macOS** 或 **Linux**（项目使用 `uv` environments 限定）

### 安装与配置

#### 1. 后端

```bash
cd owli-work-server

# 安装依赖
uv sync

# 复制配置文件并填写 LLM API Key
cp .env.example .env
# 编辑 .env，至少设置 LLM_API_KEY
```

#### 2. 前端

```bash
cd owli-work-frontend

# 安装依赖
npm install
```


```bash

# 安装依赖
npm install
```

### 启动方式

#### 方式一：Web 开发模式

```bash
# 终端 1：启动后端
cd owli-work-server
uv run owli-work-server --web --port 8000

# 终端 2：启动前端
cd owli-work-frontend
npm run dev
```

浏览器打开 `http://localhost:5173`

#### 方式二：REPL 交互模式

```bash
cd owli-work-server
uv run owli-work-server
```


```bash
npm run dev
```

#### 方式四：PyInstaller 打包

```bash
cd owli-work-server
uv run pyinstaller pyinstaller_entry.py --onefile --name owli-work-server
```


---

## 配置参考

所有配置通过 `.env` 文件或环境变量设置，完整选项参见 [`.env.example`](owli-work-server/.env.example)。

**核心配置：**

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `LLM_API_KEY` | — | LLM API Key（必填） |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | API 基础地址 |
| `LLM_MODEL` | `deepseek-v4-flash` | 模型名称 |
| `MAX_ITERATIONS` | `20` | Agent 最大迭代步数 |
| `TEMPERATURE` | `0.2` | 生成温度 |
| `STREAM` | `true` | 流式输出 |
| `ENABLE_THINKING` | `false` | 思考模式 |
| `CONTEXT_TOKEN_THRESHOLD` | `850000` | 上下文压缩阈值 |
| `HITL_MODE` | `risky` | 人机确认模式 |
| `ENABLE_EVOLUTION` | `true` | 自进化开关 |

**多模型配置：**

| 用途 | 环境变量前缀 | 说明 |
|------|-------------|------|
| 默认 | `LLM_*` | 主模型 |
| 浏览器 | `BROWSER_LLM_*` | 多模态模型（Vision） |
| 规划 | `PLANNING_LLM_*` | 复杂任务规划 |
| 路由 | `ROUTER_LLM_*` | 意图分类 |

---

## 技能列表

内置 13 个技能（位于 `workspace/skills/`）：

| 技能 | 说明 |
|------|------|
| `pdf` | PDF 文档生成与处理 |
| `docx` | Word 文档生成与处理 |
| `pptx` | PowerPoint 演示文稿生成 |
| `xlsx` | Excel 表格处理 |
| `canvas-design` | Canvas 画布设计 |
| `frontend-design` | 前端界面设计 |
| `web-artifacts-builder` | Web 交互组件构建 |
| `webapp-testing` | Web 应用测试 |
| `algorithmic-art` | 算法艺术生成 |
| `theme-factory` | 主题工厂 |
| `doc-coauthoring` | 文档协作编写 |
| `internal-comms` | 内部沟通模板 |
| `skill-creator` | 技能创建向导 |
