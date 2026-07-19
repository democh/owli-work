/**
 * API 测试状态 Store
 *
 * 管理 API 项目、请求、环境、编排序列的状态。
 * 通过 REST API 与后端 api_router 交互。
 */
import { create } from 'zustand'

// ── 类型定义 ──

export interface Environment {
  id: string
  name: string
  variables: Record<string, string>
}

export interface Folder {
  id: string
  name: string
  parent_id: string | null
}

export interface VariableExtractor {
  id: string
  source: 'status' | 'header' | 'body_json' | 'body_text'
  path: string
  variable_name: string
}

export interface Assertion {
  id: string
  source: 'status' | 'header' | 'body_json' | 'body_text' | 'time'
  path: string
  operator: 'eq' | 'neq' | 'contains' | 'not_contains' | 'gt' | 'lt' | 'exists' | 'regex'
  expected: string
}

export interface RequestBody {
  type: 'none' | 'json' | 'form' | 'text' | 'raw'
  content: string
}

export interface RequestAuth {
  type: 'none' | 'bearer' | 'basic' | 'apikey'
  token?: string
  username?: string
  password?: string
  key?: string
  value?: string
  addTo?: 'header' | 'query'
}

export interface ApiRequest {
  id: string
  folder_id: string | null
  name: string
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH' | 'HEAD' | 'OPTIONS'
  url: string
  headers: Record<string, string>
  params: Record<string, string>
  body: RequestBody
  auth: RequestAuth
  extractors: VariableExtractor[]
  assertions: Assertion[]
  tags?: string[]
}

export interface StepInputMapping {
  target: string
  source: string
}

export interface StepOutputMapping {
  name: string
  source: 'status' | 'header' | 'body_json' | 'body_text'
  path: string
}

export interface SequenceInput {
  name: string
  type: 'string' | 'number' | 'boolean'
  default: string
  required: boolean
  description: string
}

export interface SequenceStep {
  id: string
  request_id: string
  enabled: boolean
  variable_overrides: Record<string, string>
  // 增强字段
  input_mappings: StepInputMapping[]
  output_mappings: StepOutputMapping[]
  depends_on: string[]
  condition: string
  on_error: 'stop' | 'continue'
}

export interface TestSequence {
  id: string
  name: string
  description: string
  steps: SequenceStep[]
  inputs: SequenceInput[]
  on_error: 'stop' | 'continue'
}

export interface ApiProject {
  id: string
  name: string
  description: string
  base_url: string
  created_at: string
  updated_at: string
  environments: Environment[]
  folders: Folder[]
  requests: ApiRequest[]
  sequences: TestSequence[]
}

export interface ProjectSummary {
  id: string
  name: string
  description: string
  base_url: string
  created_at: string
  updated_at: string
  request_count: number
  sequence_count: number
  environment_count: number
}

export interface AssertionResult {
  id: string
  passed: boolean
  source: string
  path: string
  operator: string
  expected: string
  actual: string
  error: string
}

export interface ExecutionResult {
  request_id: string
  request_name: string
  method: string
  url: string
  status_code: number
  reason: string
  headers: Record<string, string>
  body: string
  time_ms: number
  assertions: AssertionResult[]
  assertions_passed: number
  assertions_total: number
  extracted_variables: Record<string, string>
  error: string
}

export interface SequenceStepResult {
  step_id: string
  step_index: number
  request_id: string
  request_name: string
  result: ExecutionResult | null
  skipped: boolean
  skip_reason: string
  condition_eval: string
}

// ── 常量 ──

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

export const HTTP_METHODS = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'OPTIONS'] as const

export const METHOD_COLORS: Record<string, string> = {
  GET: '#3b82f6',
  POST: '#22c55e',
  PUT: '#f59e0b',
  DELETE: '#ef4444',
  PATCH: '#a78bfa',
  HEAD: '#6b7280',
  OPTIONS: '#6b7280',
}

// ── Store 接口 ──

interface ApiState {
  // 项目管理
  projects: ProjectSummary[]
  activeProject: ApiProject | null
  activeProjectId: string | null
  activeEnvironmentId: string | null
  loading: boolean
  error: string | null

  // 请求编辑
  selectedRequestId: string | null
  editingRequest: ApiRequest | null
  dirty: boolean

  // 响应
  lastResponse: ExecutionResult | null
  executing: boolean

  // 编排
  activeSequenceId: string | null
  sequenceResults: SequenceStepResult[] | null
  runningSequence: boolean

  // OpenAPI 导入
  showImportDialog: boolean

  // 视图模式
  viewMode: 'request' | 'sequence'

  // actions
  loadProjects: () => Promise<void>
  createProject: (name: string, baseUrl: string, description?: string) => Promise<void>
  selectProject: (id: string) => Promise<void>
  deleteProject: (id: string) => Promise<void>

  selectRequest: (id: string) => void
  updateRequest: (patch: Partial<ApiRequest>) => void
  saveRequest: () => Promise<boolean>
  addNewRequest: () => Promise<void>
  deleteRequest: (id: string) => Promise<void>

  executeRequest: () => Promise<void>

  // 编排
  selectSequence: (id: string) => void
  addNewSequence: () => Promise<void>
  deleteSequence: (id: string) => Promise<void>
  updateSequence: (id: string, patch: Partial<TestSequence>) => Promise<void>
  runSequence: (sequenceId: string, inputs?: Record<string, string>) => Promise<void>

  // 环境
  addEnvironment: (name: string) => Promise<void>
  updateEnvironment: (envId: string, patch: Partial<Environment>) => Promise<void>
  deleteEnvironment: (envId: string) => Promise<void>
  setActiveEnvironment: (envId: string | null) => void

  // 导入
  importOpenAPI: (content: string, format: string) => Promise<number>
  setShowImportDialog: (show: boolean) => void

  // 视图
  setViewMode: (mode: 'request' | 'sequence') => void
  clearError: () => void
}

// ── 辅助函数 ──

// ── Store 实现 ──

export const useApiStore = create<ApiState>((set, get) => ({
  projects: [],
  activeProject: null,
  activeProjectId: null,
  activeEnvironmentId: null,
  loading: false,
  error: null,

  selectedRequestId: null,
  editingRequest: null,
  dirty: false,

  lastResponse: null,
  executing: false,

  activeSequenceId: null,
  sequenceResults: null,
  runningSequence: false,

  showImportDialog: false,
  viewMode: 'request',

  // ── 项目管理 ──

  loadProjects: async () => {
    set({ loading: true, error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set({ projects: data.projects || [], loading: false })
    } catch (e) {
      set({ error: `加载项目列表失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
    }
  },

  createProject: async (name, baseUrl, description = '') => {
    set({ loading: true, error: null })
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, base_url: baseUrl, description }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const project = await resp.json()
      set((s) => ({
        projects: [...s.projects, {
          id: project.id,
          name: project.name,
          description: project.description,
          base_url: project.base_url,
          created_at: project.created_at,
          updated_at: project.updated_at,
          request_count: 0,
          sequence_count: 0,
          environment_count: 0,
        }],
        loading: false,
      }))
      // 自动选中新项目
      await get().selectProject(project.id)
    } catch (e) {
      set({ error: `创建项目失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
    }
  },

  selectProject: async (id) => {
    set({ loading: true, error: null, selectedRequestId: null, editingRequest: null, lastResponse: null, sequenceResults: null })
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${id}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const project = await resp.json()
      set({
        activeProject: project,
        activeProjectId: id,
        activeEnvironmentId: project.environments?.[0]?.id || null,
        loading: false,
      })
    } catch (e) {
      set({ error: `加载项目失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
    }
  },

  deleteProject: async (id) => {
    try {
      await fetch(`${API_BASE}/api/api/projects/${id}`, { method: 'DELETE' })
      set((s) => {
        const projects = s.projects.filter((p) => p.id !== id)
        const shouldClear = s.activeProjectId === id
        return {
          projects,
          activeProject: shouldClear ? null : s.activeProject,
          activeProjectId: shouldClear ? null : s.activeProjectId,
          selectedRequestId: shouldClear ? null : s.selectedRequestId,
          editingRequest: shouldClear ? null : s.editingRequest,
          lastResponse: shouldClear ? null : s.lastResponse,
        }
      })
    } catch (e) {
      set({ error: `删除项目失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  // ── 请求编辑 ──

  selectRequest: (id) => {
    const project = get().activeProject
    if (!project) return
    const req = project.requests.find((r) => r.id === id)
    if (req) {
      set({ selectedRequestId: id, editingRequest: JSON.parse(JSON.stringify(req)), dirty: false, lastResponse: null, viewMode: 'request' })
    }
  },

  updateRequest: (patch) => {
    set((s) => {
      if (!s.editingRequest) return s
      return {
        editingRequest: { ...s.editingRequest, ...patch },
        dirty: true,
      }
    })
  },

  saveRequest: async () => {
    const { editingRequest, activeProjectId } = get()
    if (!editingRequest || !activeProjectId) return false
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/requests/${editingRequest.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(editingRequest),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const saved = await resp.json()
      // 更新本地项目数据
      set((s) => {
        if (!s.activeProject) return s
        const requests = s.activeProject.requests.map((r) => (r.id === saved.id ? saved : r))
        return {
          activeProject: { ...s.activeProject, requests },
          editingRequest: JSON.parse(JSON.stringify(saved)),
          dirty: false,
        }
      })
      return true
    } catch (e) {
      set({ error: `保存请求失败: ${e instanceof Error ? e.message : String(e)}` })
      return false
    }
  },

  addNewRequest: async () => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/requests`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'New Request', method: 'GET', url: '' }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const created = await resp.json()
      set((s) => {
        if (!s.activeProject) return s
        const requests = [...s.activeProject.requests, created]
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, request_count: p.request_count + 1 } : p
        )
        return {
          activeProject: { ...s.activeProject, requests },
          projects,
          selectedRequestId: created.id,
          editingRequest: JSON.parse(JSON.stringify(created)),
          dirty: false,
          viewMode: 'request',
        }
      })
    } catch (e) {
      set({ error: `添加请求失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  deleteRequest: async (id) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/requests/${id}`, { method: 'DELETE' })
      set((s) => {
        if (!s.activeProject) return s
        const requests = s.activeProject.requests.filter((r) => r.id !== id)
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, request_count: Math.max(0, p.request_count - 1) } : p
        )
        const shouldClear = s.selectedRequestId === id
        return {
          activeProject: { ...s.activeProject, requests },
          projects,
          selectedRequestId: shouldClear ? null : s.selectedRequestId,
          editingRequest: shouldClear ? null : s.editingRequest,
          lastResponse: shouldClear ? null : s.lastResponse,
        }
      })
    } catch (e) {
      set({ error: `删除请求失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  // ── 请求执行 ──

  executeRequest: async () => {
    const { editingRequest, activeProject, activeEnvironmentId } = get()
    if (!editingRequest) return

    // 先保存未保存的更改
    if (get().dirty) {
      await get().saveRequest()
    }

    set({ executing: true, error: null })
    try {
      // 构建环境变量
      const variables: Record<string, string> = {}
      if (activeProject && activeEnvironmentId) {
        const env = activeProject.environments.find((e) => e.id === activeEnvironmentId)
        if (env) Object.assign(variables, env.variables)
      }

      const resp = await fetch(`${API_BASE}/api/api/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          request: editingRequest,
          variables,
          base_url: activeProject?.base_url || '',
        }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const result = await resp.json()
      set({ lastResponse: result, executing: false })
    } catch (e) {
      set({
        error: `请求执行失败: ${e instanceof Error ? e.message : String(e)}`,
        executing: false,
      })
    }
  },

  // ── 编排 ──

  selectSequence: (id) => {
    set({ activeSequenceId: id, viewMode: 'sequence', sequenceResults: null })
  },

  addNewSequence: async () => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/sequences`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'New Sequence' }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const created = await resp.json()
      set((s) => {
        if (!s.activeProject) return s
        const sequences = [...s.activeProject.sequences, created]
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, sequence_count: p.sequence_count + 1 } : p
        )
        return {
          activeProject: { ...s.activeProject, sequences },
          projects,
          activeSequenceId: created.id,
          viewMode: 'sequence',
        }
      })
    } catch (e) {
      set({ error: `添加编排失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  deleteSequence: async (id) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/sequences/${id}`, { method: 'DELETE' })
      set((s) => {
        if (!s.activeProject) return s
        const sequences = s.activeProject.sequences.filter((seq) => seq.id !== id)
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, sequence_count: Math.max(0, p.sequence_count - 1) } : p
        )
        const shouldClear = s.activeSequenceId === id
        return {
          activeProject: { ...s.activeProject, sequences },
          projects,
          activeSequenceId: shouldClear ? null : s.activeSequenceId,
          sequenceResults: shouldClear ? null : s.sequenceResults,
          viewMode: shouldClear ? 'request' : s.viewMode,
        }
      })
    } catch (e) {
      set({ error: `删除编排失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  updateSequence: async (id, patch) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/sequences/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const saved = await resp.json()
      set((s) => {
        if (!s.activeProject) return s
        const sequences = s.activeProject.sequences.map((seq) => (seq.id === id ? saved : seq))
        return { activeProject: { ...s.activeProject, sequences } }
      })
    } catch (e) {
      set({ error: `更新编排失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  runSequence: async (sequenceId, inputs) => {
    const { activeProjectId, activeEnvironmentId } = get()
    if (!activeProjectId) return
    set({ runningSequence: true, error: null, sequenceResults: null })
    try {
      const resp = await fetch(`${API_BASE}/api/api/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: activeProjectId,
          sequence_id: sequenceId,
          environment_id: activeEnvironmentId,
          inputs: inputs || {},
        }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set({ sequenceResults: data.results || [], runningSequence: false })
    } catch (e) {
      set({
        error: `编排执行失败: ${e instanceof Error ? e.message : String(e)}`,
        runningSequence: false,
      })
    }
  },

  // ── 环境 ──

  addEnvironment: async (name) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/environments`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, variables: {} }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const created = await resp.json()
      set((s) => {
        if (!s.activeProject) return s
        const environments = [...s.activeProject.environments, created]
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, environment_count: p.environment_count + 1 } : p
        )
        return {
          activeProject: { ...s.activeProject, environments },
          projects,
          activeEnvironmentId: created.id,
        }
      })
    } catch (e) {
      set({ error: `添加环境失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  updateEnvironment: async (envId, patch) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      const resp = await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/environments/${envId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const saved = await resp.json()
      set((s) => {
        if (!s.activeProject) return s
        const environments = s.activeProject.environments.map((e) => (e.id === envId ? saved : e))
        return { activeProject: { ...s.activeProject, environments } }
      })
    } catch (e) {
      set({ error: `更新环境失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  deleteEnvironment: async (envId) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return
    try {
      await fetch(`${API_BASE}/api/api/projects/${activeProjectId}/environments/${envId}`, { method: 'DELETE' })
      set((s) => {
        if (!s.activeProject) return s
        const environments = s.activeProject.environments.filter((e) => e.id !== envId)
        const projects = s.projects.map((p) =>
          p.id === activeProjectId ? { ...p, environment_count: Math.max(0, p.environment_count - 1) } : p
        )
        const shouldChange = s.activeEnvironmentId === envId
        return {
          activeProject: { ...s.activeProject, environments },
          projects,
          activeEnvironmentId: shouldChange ? (environments[0]?.id || null) : s.activeEnvironmentId,
        }
      })
    } catch (e) {
      set({ error: `删除环境失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  setActiveEnvironment: (envId) => {
    set({ activeEnvironmentId: envId })
  },

  // ── 导入 ──

  importOpenAPI: async (content, format) => {
    const { activeProjectId } = get()
    if (!activeProjectId) return 0
    try {
      const resp = await fetch(`${API_BASE}/api/api/import`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: activeProjectId, content, format }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      const count = data.imported || 0
      // 重新加载项目以获取导入的请求
      await get().selectProject(activeProjectId)
      return count
    } catch (e) {
      set({ error: `导入失败: ${e instanceof Error ? e.message : String(e)}` })
      return 0
    }
  },

  setShowImportDialog: (show) => set({ showImportDialog: show }),

  // ── 视图 ──

  setViewMode: (mode) => set({ viewMode: mode }),

  clearError: () => set({ error: null }),
}))
