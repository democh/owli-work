import { useState, useEffect, useRef, useCallback, type ComponentType } from 'react'
import { X, Save, RotateCcw, Loader2, ChevronDown, Check, Info, Brain, Bot, Shield, UserCheck, Sparkles, Monitor, Layers, MessageSquare, Database, Server, Route, Filter } from 'lucide-react'
import type { SettingsData } from '@/lib/types'
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from '@/components/ui/tooltip'
import { useUIStore } from '@/stores/uiStore'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

// 配置字段定义：环境变量名 -> 显示信息
interface FieldDef {
  envKey: string
  label: string
  type: 'text' | 'number' | 'toggle' | 'select' | 'multiselect' | 'password' | 'browserpath'
  step?: number
  min?: number
  max?: number
  options?: { value: string; label: string }[]
  hint?: string
  /** 动态获取选项列表（优先级高于 options） */
  getOptions?: () => { value: string; label: string }[]
}

interface SectionDef {
  key: keyof SettingsData
  title: string
  info: string
  icon: ComponentType<{ size?: number }>
  fields: FieldDef[]
}

const SECTIONS: SectionDef[] = [
  {
    key: 'llm', title: 'LLM 连接',
    info: '配置大语言模型的连接参数，包括 API 地址、模型名称、生成参数等。这些设置直接影响 AI 的响应质量和速度。',
    icon: Brain,
    fields: [
      { envKey: 'LLM_API_KEY', label: 'API Key', type: 'password', hint: '留空=不修改' },
      { envKey: 'LLM_MODEL', label: '模型', type: 'text' },
      { envKey: 'LLM_BASE_URL', label: 'API 地址', type: 'text' },
      { envKey: 'MAX_ITERATIONS', label: '最大迭代步数', type: 'number', min: 1, max: 100, step: 1 },
      { envKey: 'TEMPERATURE', label: '温度', type: 'number', min: 0, max: 2, step: 0.1 },
      { envKey: 'TOP_P', label: 'Top-P 采样', type: 'number', min: 0, max: 1, step: 0.05, hint: '留空=不传' },
      { envKey: 'MAX_TOKENS', label: '最大 Token 数', type: 'number', min: 0, step: 256, hint: '留空=模型端控制' },
      { envKey: 'STREAM', label: '流式输出', type: 'toggle' },
      { envKey: 'ENABLE_THINKING', label: '思考模式', type: 'toggle', hint: '仅 DeepSeek R1 等模型' },
    ],
  },
  {
    key: 'agent', title: 'Agent 行为',
    info: '控制 Agent 的运行时行为，包括上下文管理、循环检测、安全护栏和工具结果裁剪。合理配置可提升稳定性和效率。',
    icon: Bot,
    fields: [
      { envKey: 'CONTEXT_TOKEN_THRESHOLD', label: '上下文 Token 阈值', type: 'number', min: 1000, step: 10000 },
      { envKey: 'KEEP_RECENT', label: '保留最近消息数', type: 'number', min: 1, max: 100, step: 1 },
      { envKey: 'LOOP_WINDOW', label: '循环检测窗口', type: 'number', min: 1, max: 20, step: 1 },
      { envKey: 'GUARDRAILS_INTERVAL', label: '护栏注入间隔', type: 'number', min: 1, max: 50, step: 1 },
      { envKey: 'TOOL_RESULT_MAX_CHARS', label: '工具结果截断字符数', type: 'number', min: 500, step: 1000, hint: '超过此长度的结果保留头尾摘要' },
      { envKey: 'TOOL_FOLD_WINDOW', label: '工具轮保鲜窗口', type: 'number', min: 1, max: 20, step: 1, hint: '仅最近N轮保留完整结果' },
      { envKey: 'LLM_TIMEOUT', label: 'LLM 请求超时(s)', type: 'number', min: 10, max: 600, step: 10 },
    ],
  },
  {
    key: 'intent', title: '意图路由',
    info: '两阶段意图识别：关键词预筛 + LLM 语义兜底。关键词命中数超过阈值时跳过 LLM 调用以降低延迟。',
    icon: Route,
    fields: [
      { envKey: 'INTENT_LLM_ENABLED', label: '启用 LLM 意图兜底', type: 'toggle' },
      { envKey: 'INTENT_LLM_TIMEOUT', label: 'LLM 超时(s)', type: 'number', min: 1, max: 30, step: 0.5, hint: '超时降级为关键词匹配' },
      { envKey: 'INTENT_HIGH_CONF_THRESHOLD', label: '高置信阈值', type: 'number', min: 1, max: 10, step: 1, hint: '关键词命中数≥此值跳过LLM' },
    ],
  },
  {
    key: 'context', title: '上下文治理',
    info: '自适应 Schema 裁剪、推测性预执行和 CRITICAL 消息生命周期管理。优化上下文 token 使用效率。',
    icon: Filter,
    fields: [
      { envKey: 'SCHEMA_PRUNING_ENABLED', label: 'Schema 裁剪', type: 'toggle', hint: '自动移除未使用工具的schema' },
      { envKey: 'SCHEMA_PRUNING_AFTER_ITERATION', label: '裁剪起始轮', type: 'number', min: 1, max: 20, step: 1, hint: 'N轮后开始裁剪' },
      { envKey: 'SPECULATIVE_ENABLED', label: '推测性预执行', type: 'toggle', hint: 'streaming模式下预执行可能工具' },
      { envKey: 'MAX_CRITICAL_MESSAGES', label: 'CRITICAL 消息上限', type: 'number', min: 1, max: 50, step: 1, hint: '超出后最早消息降级为HIGH' },
    ],
  },
  {
    key: 'security', title: '安全策略',
    info: 'Shell 命令执行安全控制。黑名单可阻止危险命令（如 rm -rf、shutdown 等）被执行。',
    icon: Shield,
    fields: [
      { envKey: 'ALLOW_SHELL', label: '允许 Shell 命令', type: 'toggle' },
      { envKey: 'SHELL_BLACKLIST', label: 'Shell 黑名单', type: 'text', hint: '逗号分隔' },
    ],
  },
  {
    key: 'hitl', title: 'Human-in-the-Loop',
    info: '人工确认机制。可设置全部确认、仅高危确认或直接放行三种模式，平衡安全性与效率。',
    icon: UserCheck,
    fields: [
      { envKey: 'HITL_MODE', label: '确认模式', type: 'select', options: [
        { value: 'all', label: '全部确认' },
        { value: 'risky', label: '仅高危确认' },
        { value: 'none', label: '直接放行' },
      ]},
      { envKey: 'HITL_TOOLS', label: '需确认工具', type: 'multiselect', hint: '仅 risky 模式生效' },
    ],
  },
  {
    key: 'evolution', title: '自进化系统',
    info: 'Agent 自学习能力，包括对话后反思、工具模式识别、Prompt 自适应优化和用户画像建模。',
    icon: Sparkles,
    fields: [
      { envKey: 'ENABLE_EVOLUTION', label: '启用自进化', type: 'toggle' },
      { envKey: 'EVOLUTION_REFLECT_MIN_TOOLS', label: '反思最小工具数', type: 'number', min: 1, max: 20, step: 1 },
      { envKey: 'EVOLUTION_ANALYSIS_INTERVAL', label: '深度分析间隔(h)', type: 'number', min: 1, max: 168, step: 1 },
    ],
  },
  {
    key: 'browser', title: '浏览器自动化',
    info: '浏览器控制参数，包括无头模式、多模态视觉、操作延迟和录屏质量。多模态模式需配合支持 vision 的模型使用。',
    icon: Monitor,
    fields: [
      { envKey: 'BROWSER_HEADLESS', label: '无头模式', type: 'toggle', hint: 'true=不显示窗口' },
      { envKey: 'BROWSER_MULTIMODAL', label: '多模态模式', type: 'toggle', hint: '配合 vision 模型使用截图' },
      { envKey: 'BROWSER_TASK_MAX_STEPS', label: '任务最大步数', type: 'number', min: 1, max: 100, step: 1 },
      { envKey: 'BROWSER_VISION_HISTORY_WINDOW', label: 'Vision 历史窗口', type: 'number', min: 1, max: 20, step: 1, hint: '保留最近 N 步截图' },
      { envKey: 'BROWSER_ACTION_DELAY_MIN', label: '操作延迟下限(s)', type: 'number', min: 0, max: 10, step: 0.1 },
      { envKey: 'BROWSER_ACTION_DELAY_MAX', label: '操作延迟上限(s)', type: 'number', min: 0, max: 30, step: 0.1 },
      { envKey: 'BROWSER_SCREENCAST_FPS', label: 'Screencast 帧率', type: 'number', min: 1, max: 30, step: 1 },
      { envKey: 'BROWSER_SCREENCAST_QUALITY', label: 'Screencast 质量', type: 'number', min: 10, max: 100, step: 10 },
      { envKey: 'BROWSER_VIEWPORT_WIDTH', label: '视口宽度', type: 'number', min: 640, max: 3840, step: 80 },
      { envKey: 'BROWSER_VIEWPORT_HEIGHT', label: '视口高度', type: 'number', min: 480, max: 2160, step: 80 },
      { envKey: 'BROWSER_EXECUTABLE_PATH', label: '浏览器路径', type: 'browserpath', hint: '留空=系统默认' },
      { envKey: 'BROWSER_USER_DATA_DIR', label: '用户数据目录', type: 'text', hint: 'Cookie持久化目录' },
      { envKey: 'BROWSER_CDP_ENDPOINT', label: 'CDP 端点', type: 'text', hint: '连接已打开的Chrome' },
      { envKey: 'BROWSER_SNAPSHOT_DEPTH', label: 'AX树快照深度', type: 'number', min: 0, max: 10, step: 1, hint: '0=自动' },
      { envKey: 'BROWSER_DIALOG_ACTION', label: '对话框处理', type: 'select', options: [
        { value: 'accept', label: '接受 (accept)' },
        { value: 'dismiss', label: '关闭 (dismiss)' },
      ]},
      { envKey: 'BROWSER_SOM_ENABLED', label: 'SoM 视觉标注', type: 'toggle', hint: '编号驱动视觉定位' },
      { envKey: 'BROWSER_VISION_LLM_TIMEOUT', label: 'Vision LLM 超时(s)', type: 'number', min: 10, max: 300, step: 10 },
      { envKey: 'BROWSER_VISION_STEP_ACTION_BUDGET', label: '单步动作预算(s)', type: 'number', min: 5, max: 120, step: 5 },
      { envKey: 'BROWSER_VISION_MAX_PAGE_TEXT', label: '页面文本上限', type: 'number', min: 1000, max: 100000, step: 1000, hint: '字符数' },
    ],
  },
  {
    key: 'models', title: '多模型配置',
    info: '为不同任务分配专用模型。浏览器操作可使用多模态模型（如 GPT-4o）。未配置时自动 fallback 到主模型。',
    icon: Layers,
    fields: [
      { envKey: 'BROWSER_LLM_API_KEY', label: 'Browser API Key', type: 'password', hint: '留空=使用主模型配置' },
      { envKey: 'BROWSER_LLM_BASE_URL', label: 'Browser Base URL', type: 'text', hint: '留空=使用主模型配置' },
      { envKey: 'BROWSER_LLM_MODEL', label: 'Browser 模型', type: 'text', hint: '留空=使用主模型配置' },
      { envKey: 'BROWSER_MAX_TOKENS', label: 'Browser Max Tokens', type: 'text', hint: '留空=使用主模型配置' },
      { envKey: 'BROWSER_TEMPERATURE', label: 'Browser 温度', type: 'text', hint: '留空=使用主模型配置' },
    ],
  },
  {
    key: 'channel', title: '渠道配置',
    info: '飞书/钉钉机器人长连接配置。通过 WebSocket 接收 IM 消息，无需公网 IP。变更后需重启服务生效。',
    icon: MessageSquare,
    fields: [
      { envKey: 'FEISHU_APP_ID', label: '飞书 App ID', type: 'text', hint: '飞书开放平台应用凭证' },
      { envKey: 'FEISHU_APP_SECRET', label: '飞书 App Secret', type: 'password', hint: '留空=不修改' },
      { envKey: 'DINGTALK_APP_KEY', label: '钉钉 AppKey', type: 'text', hint: '钉钉开放平台应用凭证' },
      { envKey: 'DINGTALK_APP_SECRET', label: '钉钉 AppSecret', type: 'password', hint: '留空=不修改' },
      { envKey: 'CHANNEL_SESSION_TTL', label: '会话超时(秒)', type: 'number', min: 60, max: 7200, step: 60, hint: '空闲超时自动回收' },
    ],
  },
  {
    key: 'database', title: '数据库',
    info: 'SQLite 数据库存储与访问控制。写操作开关控制是否允许 DDL/DML 语句执行。',
    icon: Database,
    fields: [
      { envKey: 'SQLITE_DB_DIR', label: '存储目录', type: 'text', hint: '相对于工作空间' },
      { envKey: 'DB_ALLOW_WRITES', label: '允许写操作', type: 'toggle', hint: '建表/插数据等DDL/DML' },
    ],
  },
  {
    key: 'service', title: '服务配置',
    info: 'Web 服务监听地址与端口、Shell 命令超时和图表渲染服务地址。变更后需重启服务生效。',
    icon: Server,
    fields: [
      { envKey: 'HOST', label: '监听地址', type: 'text' },
      { envKey: 'PORT', label: '监听端口', type: 'number', min: 1, max: 65535, step: 1 },
      { envKey: 'SHELL_TIMEOUT', label: 'Shell 超时(s)', type: 'number', min: 10, max: 600, step: 10 },
      { envKey: 'KROKI_URL', label: 'Kroki 图表服务', type: 'text', hint: 'Mermaid/PlantUML渲染' },
    ],
  },
]

// 精确映射
function getFlatValue(data: SettingsData, envKey: string): string | number | boolean | null {
  const mapping: Record<string, [keyof SettingsData, string]> = {
    LLM_API_KEY: ['llm', 'api_key_masked'],
    LLM_MODEL: ['llm', 'model'],
    LLM_BASE_URL: ['llm', 'base_url'],
    MAX_ITERATIONS: ['llm', 'max_iterations'],
    TEMPERATURE: ['llm', 'temperature'],
    TOP_P: ['llm', 'top_p'],
    MAX_TOKENS: ['llm', 'max_tokens'],
    STREAM: ['llm', 'stream'],
    ENABLE_THINKING: ['llm', 'enable_thinking'],
    CONTEXT_TOKEN_THRESHOLD: ['agent', 'context_token_threshold'],
    KEEP_RECENT: ['agent', 'keep_recent'],
    LOOP_WINDOW: ['agent', 'loop_window'],
    GUARDRAILS_INTERVAL: ['agent', 'guardrails_interval'],
    TOOL_RESULT_MAX_CHARS: ['agent', 'tool_result_max_chars'],
    TOOL_FOLD_WINDOW: ['agent', 'tool_fold_window'],
    LLM_TIMEOUT: ['agent', 'llm_timeout'],
    INTENT_LLM_ENABLED: ['intent', 'intent_llm_enabled'],
    INTENT_LLM_TIMEOUT: ['intent', 'intent_llm_timeout'],
    INTENT_HIGH_CONF_THRESHOLD: ['intent', 'intent_high_conf_threshold'],
    SCHEMA_PRUNING_ENABLED: ['context', 'schema_pruning_enabled'],
    SCHEMA_PRUNING_AFTER_ITERATION: ['context', 'schema_pruning_after_iteration'],
    SPECULATIVE_ENABLED: ['context', 'speculative_enabled'],
    MAX_CRITICAL_MESSAGES: ['context', 'max_critical_messages'],
    ALLOW_SHELL: ['security', 'allow_shell'],
    SHELL_BLACKLIST: ['security', 'shell_blacklist'],
    HITL_MODE: ['hitl', 'hitl_mode'],
    HITL_TOOLS: ['hitl', 'hitl_tools'],
    ENABLE_EVOLUTION: ['evolution', 'enable_evolution'],
    EVOLUTION_REFLECT_MIN_TOOLS: ['evolution', 'evolution_reflect_min_tools'],
    EVOLUTION_ANALYSIS_INTERVAL: ['evolution', 'evolution_analysis_interval'],
    BROWSER_HEADLESS: ['browser', 'browser_headless'],
    BROWSER_MULTIMODAL: ['browser', 'browser_multimodal'],
    BROWSER_TASK_MAX_STEPS: ['browser', 'browser_task_max_steps'],
    BROWSER_VISION_HISTORY_WINDOW: ['browser', 'browser_vision_history_window'],
    BROWSER_ACTION_DELAY_MIN: ['browser', 'browser_action_delay_min'],
    BROWSER_ACTION_DELAY_MAX: ['browser', 'browser_action_delay_max'],
    BROWSER_SCREENCAST_FPS: ['browser', 'browser_screencast_fps'],
    BROWSER_SCREENCAST_QUALITY: ['browser', 'browser_screencast_quality'],
    BROWSER_VIEWPORT_WIDTH: ['browser', 'browser_viewport_width'],
    BROWSER_VIEWPORT_HEIGHT: ['browser', 'browser_viewport_height'],
    BROWSER_EXECUTABLE_PATH: ['browser', 'browser_executable_path'],
    BROWSER_USER_DATA_DIR: ['browser', 'browser_user_data_dir'],
    BROWSER_CDP_ENDPOINT: ['browser', 'browser_cdp_endpoint'],
    BROWSER_SNAPSHOT_DEPTH: ['browser', 'browser_snapshot_depth'],
    BROWSER_DIALOG_ACTION: ['browser', 'browser_dialog_action'],
    BROWSER_SOM_ENABLED: ['browser', 'browser_som_enabled'],
    BROWSER_VISION_LLM_TIMEOUT: ['browser', 'browser_vision_llm_timeout'],
    BROWSER_VISION_STEP_ACTION_BUDGET: ['browser', 'browser_vision_step_action_budget'],
    BROWSER_VISION_MAX_PAGE_TEXT: ['browser', 'browser_vision_max_page_text'],
    BROWSER_LLM_API_KEY: ['models', 'browser_llm_api_key_masked'],
    BROWSER_LLM_BASE_URL: ['models', 'browser_llm_base_url'],
    BROWSER_LLM_MODEL: ['models', 'browser_llm_model'],
    BROWSER_MAX_TOKENS: ['models', 'browser_max_tokens'],
    BROWSER_TEMPERATURE: ['models', 'browser_temperature'],
    FEISHU_APP_ID: ['channel', 'feishu_app_id'],
    FEISHU_APP_SECRET: ['channel', 'feishu_app_secret_masked'],
    DINGTALK_APP_KEY: ['channel', 'dingtalk_app_key'],
    DINGTALK_APP_SECRET: ['channel', 'dingtalk_app_secret_masked'],
    CHANNEL_SESSION_TTL: ['channel', 'channel_session_ttl'],
    SQLITE_DB_DIR: ['database', 'sqlite_db_dir'],
    DB_ALLOW_WRITES: ['database', 'db_allow_writes'],
    HOST: ['service', 'host'],
    PORT: ['service', 'port'],
    SHELL_TIMEOUT: ['service', 'shell_timeout'],
    KROKI_URL: ['service', 'kroki_url'],
  }
  const m = mapping[envKey]
  if (!m) return null
  const group = data[m[0]] as Record<string, unknown> | undefined
  if (!group) return null
  const v = group[m[1]]
  return (v ?? null) as string | number | boolean | null
}

// ── 多选下拉组件 ──────────────────────────────────────────────────
interface MultiSelectProps {
  value: string  // 逗号分隔
  options: { value: string; label: string }[]
  isOpen: boolean
  onToggle: () => void
  onChange: (value: string) => void
}

function MultiSelect({ value, options, isOpen, onToggle, onChange }: MultiSelectProps) {
  const dropdownRef = useRef<HTMLDivElement>(null)
  const selected = value ? value.split(',').map((s) => s.trim()).filter(Boolean) : []

  // 点击外部关闭下拉
  useEffect(() => {
    if (!isOpen) return
    const handler = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        onToggle()  // 关闭
      }
    }
    const timer = setTimeout(() => document.addEventListener('mousedown', handler), 50)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('mousedown', handler)
    }
  }, [isOpen, onToggle])

  const toggleItem = (itemValue: string) => {
    const next = selected.includes(itemValue)
      ? selected.filter((v) => v !== itemValue)
      : [...selected, itemValue]
    onChange(next.join(','))
  }

  return (
    <div className="settings-multiselect" ref={dropdownRef}>
      <button className="settings-multiselect-trigger" onClick={onToggle}>
        <span className="settings-multiselect-value">
          {selected.length > 0 ? `已选 ${selected.length} 项` : '未选择'}
        </span>
        <ChevronDown size={14} className={`settings-multiselect-arrow${isOpen ? ' open' : ''}`} />
      </button>
      {isOpen && (
        <div className="settings-multiselect-dropdown">
          {options.length === 0 ? (
            <div className="settings-multiselect-empty">加载中...</div>
          ) : (
            options.map((opt) => (
              <label key={opt.value} className="settings-multiselect-item" onClick={() => toggleItem(opt.value)}>
                <span className={`settings-multiselect-checkbox${selected.includes(opt.value) ? ' checked' : ''}`}>
                  {selected.includes(opt.value) && <Check size={12} />}
                </span>
                <span className="settings-multiselect-label">{opt.label}</span>
              </label>
            ))
          )}
        </div>
      )}
    </div>
  )
}

export function SettingsPanel() {
  const open = useUIStore((s) => s.settingsOpen)
  const setSettingsOpen = useUIStore((s) => s.setSettingsOpen)
  const onClose = () => setSettingsOpen(false)
  const [data, setData] = useState<SettingsData | null>(null)
  const [changes, setChanges] = useState<Record<string, string | number | boolean>>({})
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState<{ type: 'success' | 'error'; msg: string } | null>(null)
  const [toolOptions, setToolOptions] = useState<{ value: string; label: string }[]>([])
  const [openDropdown, setOpenDropdown] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState(0)
  const [browserPaths, setBrowserPaths] = useState<{ value: string; label: string }[]>([])
  const [customPathMode, setCustomPathMode] = useState<Record<string, boolean>>({})
  const panelRef = useRef<HTMLDivElement>(null)

  // 检查某 section 是否有未保存的修改
  const sectionChanged = (section: SectionDef): boolean =>
    section.fields.some(f => f.envKey in changes)

  // 加载配置
  const loadSettings = useCallback(async () => {
    try {
      const resp = await fetch(`${API_BASE}/api/settings`)
      const json = await resp.json()
      setData(json as SettingsData)
      setChanges({})
    } catch {
      setToast({ type: 'error', msg: '加载配置失败' })
    }
  }, [])

  // 加载工具列表
  const loadTools = useCallback(async () => {
    try {
      const resp = await fetch(`${API_BASE}/api/tools`)
      const json = await resp.json()
      const tools = (json.tools || []) as string[]
      setToolOptions(tools.map((t) => ({ value: t, label: t })))
    } catch {
      // 工具列表加载失败不影响其他功能
    }
  }, [])

  // 探测系统已安装的浏览器
  const loadBrowserPaths = useCallback(async () => {
    try {
      const resp = await fetch(`${API_BASE}/api/browser/detect`)
      const json = await resp.json()
      setBrowserPaths(json.browsers || [])
    } catch {
      // 探测失败不影响其他功能
    }
  }, [])

  useEffect(() => {
    if (open) {
      loadSettings()
      loadTools()
      loadBrowserPaths()
    }
  }, [open, loadSettings, loadTools, loadBrowserPaths])

  const setValue = (envKey: string, value: string | number | boolean) => {
    setChanges((prev) => ({ ...prev, [envKey]: value }))
  }

  const getDisplayValue = (envKey: string): string | number | boolean | null => {
    if (envKey in changes) return changes[envKey]
    if (!data) return null
    return getFlatValue(data, envKey)
  }

  const hasChanges = Object.keys(changes).length > 0

  const handleSave = async () => {
    if (!hasChanges) return
    setSaving(true)
    try {
      const resp = await fetch(`${API_BASE}/api/settings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ changes }),
      })
      const json = await resp.json()
      if (json.updated?.length > 0) {
        setToast({ type: 'success', msg: `已更新 ${json.updated.length} 项配置` })
        setData(json.settings)
        setChanges({})
      } else {
        setToast({ type: 'error', msg: '无有效变更' })
      }
    } catch {
      setToast({ type: 'error', msg: '保存失败' })
    } finally {
      setSaving(false)
      setTimeout(() => setToast(null), 3000)
    }
  }

  const handleReset = () => {
    setChanges({})
    setToast(null)
  }

  if (!open) return null

  const activeSection = SECTIONS[activeTab] || SECTIONS[0]

  return (
    <TooltipProvider>
      <div className="settings-overlay" onClick={onClose}>
        <div className="settings-panel" ref={panelRef} onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="settings-header">
          <h3>Settings</h3>
          {hasChanges && <span className="settings-changed-count">{Object.keys(changes).length} 项未保存</span>}
          <button className="settings-close" onClick={onClose} title="关闭">
            <X size={16} />
          </button>
        </div>

        {/* Main: left tabs + right content */}
        <div className="settings-main">
          {/* Left sidebar tabs */}
          <div className="settings-sidebar">
            {SECTIONS.map((section, i) => {
              const Icon = section.icon
              const isActive = i === activeTab
              const isChanged = sectionChanged(section)
              return (
                <div
                  key={section.key}
                  className={`settings-tab-item${isActive ? ' active' : ''}`}
                  onClick={() => setActiveTab(i)}
                >
                  <Icon size={15} />
                  <span className="settings-tab-label">{section.title}</span>
                  {isChanged && <span className="settings-tab-dot" />}
                </div>
              )
            })}
          </div>

          {/* Right content */}
          <div className="settings-body">
            <div className="settings-section">
              <div className="settings-section-title">
                {activeSection.title}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Info size={12} className="settings-info-icon" />
                  </TooltipTrigger>
                  <TooltipContent side="bottom" align="start" className="max-w-[320px] text-xs">
                    {activeSection.info}
                  </TooltipContent>
                </Tooltip>
              </div>
              {activeSection.fields.map((field) => {
                const val = getDisplayValue(field.envKey)
                const changed = field.envKey in changes
                return (
                  <div key={field.envKey} className={`settings-field${changed ? ' changed' : ''}`}>
                    <label className="settings-label">
                      {field.label}
                      {field.hint && <span className="settings-hint">{field.hint}</span>}
                    </label>
                    {field.type === 'toggle' ? (
                      <button
                        className={`settings-toggle${val ? ' active' : ''}`}
                        onClick={() => setValue(field.envKey, !val)}
                      >
                        <span className="settings-toggle-thumb" />
                      </button>
                    ) : field.type === 'select' ? (
                      <select
                        className="settings-select"
                        value={String(val ?? '')}
                        onChange={(e) => setValue(field.envKey, e.target.value)}
                      >
                        {field.options?.map((opt) => (
                          <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                      </select>
                    ) : field.type === 'multiselect' ? (
                      <MultiSelect
                        value={String(val ?? '')}
                        options={field.getOptions ? field.getOptions() : (field.options || toolOptions)}
                        isOpen={openDropdown === field.envKey}
                        onToggle={() => setOpenDropdown(openDropdown === field.envKey ? null : field.envKey)}
                        onChange={(v) => setValue(field.envKey, v)}
                      />
                    ) : field.type === 'browserpath' ? (
                      (() => {
                        const v = String(val ?? '')
                        const matched = browserPaths.find((b) => b.value === v)
                        const forceCustom = customPathMode[field.envKey] ?? false
                        const isCustom = forceCustom || (v !== '' && !matched)
                        const selectVal = matched ? matched.value : (isCustom ? '__custom__' : '')
                        return (
                          <div className="settings-browserpath">
                            <select
                              className="settings-select"
                              value={selectVal}
                              onChange={(e) => {
                                if (e.target.value === '__custom__') {
                                  setCustomPathMode((prev) => ({ ...prev, [field.envKey]: true }))
                                } else {
                                  setCustomPathMode((prev) => ({ ...prev, [field.envKey]: false }))
                                  setValue(field.envKey, e.target.value)
                                }
                              }}
                            >
                              <option value="">系统默认</option>
                              {browserPaths.map((b) => (
                                <option key={b.value} value={b.value}>{b.label}</option>
                              ))}
                              <option value="__custom__">自定义路径...</option>
                            </select>
                            {isCustom && (
                              <input
                                className="settings-input settings-browserpath-custom"
                                type="text"
                                value={v}
                                placeholder="输入浏览器可执行文件路径"
                                onChange={(e) => setValue(field.envKey, e.target.value)}
                              />
                            )}
                          </div>
                        )
                      })()
                    ) : field.type === 'password' ? (
                      <input
                        className="settings-input"
                        type="password"
                        value={val != null ? String(val) : ''}
                        placeholder="输入新值以更新，留空不修改"
                        onChange={(e) => setValue(field.envKey, e.target.value)}
                      />
                    ) : (
                      <input
                        className="settings-input"
                        type={field.type === 'number' ? 'number' : 'text'}
                        value={val != null ? String(val) : ''}
                        step={field.step}
                        min={field.min}
                        max={field.max}
                        placeholder={field.type === 'number' ? '默认' : ''}
                        onChange={(e) => {
                          const v = field.type === 'number'
                            ? (e.target.value === '' ? '' : Number(e.target.value))
                            : e.target.value
                          setValue(field.envKey, v)
                        }}
                      />
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="settings-footer">
          {toast && (
            <span className={`settings-toast ${toast.type}`}>{toast.msg}</span>
          )}
          <div className="settings-actions">
            {hasChanges && (
              <button className="btn btn-sm" onClick={handleReset} disabled={saving}>
                <RotateCcw size={13} />
                <span>重置</span>
              </button>
            )}
            <button
              className="btn btn-sm btn-primary"
              onClick={handleSave}
              disabled={saving || !hasChanges}
            >
              {saving ? <Loader2 size={13} className="spin" /> : <Save size={13} />}
              <span>{saving ? '保存中...' : '保存'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
    </TooltipProvider>
  )
}
