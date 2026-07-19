/**
 * 编辑器状态 Store
 *
 * 管理代码编辑器和 MD 编辑器的多 Tab 状态：
 * - 通过 REST API 读取/保存文件
 * - 按 .md 扩展名自动路由到 MD 编辑器，其他到代码编辑器
 * - 通过 PanelBus 接收 Agent 文件操作事件，自动打开文件
 *
 * 替代原 useEditor.ts，消除全部 ref 反模式（Zustand get() 直接读取最新状态）。
 */
import { create } from 'zustand'
import { subscribePanelEvent } from '@/hooks/usePanelBus'
import { useUIStore } from '@/stores/uiStore'

// ── 类型定义 ──

/** 工作区状态（用于保存/恢复打开的文件列表） */
export interface WorkspaceState {
  open_files: { path: string }[]
  active_file: string
  expanded_dirs: string[]
}

export interface EditorTab {
  id: string
  path: string
  filename: string
  content: string
  savedContent: string
  language: string
  dirty: boolean
  editorType: 'code' | 'md'
  loading: boolean
}

interface EditorState {
  codeTabs: EditorTab[]
  mdTabs: EditorTab[]
  activeCodeTabId: string | null
  activeMdTabId: string | null
  focusedFilePath: string | null
  fileBrowserOpen: boolean
  fileBrowserTarget: 'code' | 'md' | 'auto'
  saving: boolean
  error: string | null
  /** Git diff 模式是否开启（当前活动 Tab） */
  diffMode: boolean
  // actions
  openFile: (filePath: string, forceEditorType?: 'code' | 'md') => Promise<void>
  openFileForAgent: (filePath: string, editorType: 'code' | 'md', opts?: { diff?: boolean }) => Promise<void>
  saveFile: (tabId: string, editorType: 'code' | 'md') => Promise<void>
  closeTab: (tabId: string, editorType: 'code' | 'md') => void
  switchTab: (tabId: string, editorType: 'code' | 'md') => void
  updateContent: (tabId: string, editorType: 'code' | 'md', content: string) => void
  openFileBrowser: (target?: 'code' | 'md' | 'auto') => void
  closeFileBrowser: () => void
  clearError: () => void
  toggleDiffMode: () => void
  /** 保存当前工作区状态到后端（debounce 500ms） */
  persistWorkspaceState: () => void
  /** 从后端恢复工作区状态 */
  restoreWorkspaceState: (state: WorkspaceState) => Promise<void>
}

// ── 工具函数 ──

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

function detectEditorType(path: string): 'code' | 'md' {
  return /\.(md|markdown)$/i.test(path) ? 'md' : 'code'
}

function basename(path: string): string {
  const parts = path.replace(/\\/g, '/').split('/')
  return parts[parts.length - 1] || path
}

let tabCounter = 0
function nextTabId(): string {
  return `editor-tab-${Date.now()}-${++tabCounter}`
}

// ── Store ──

export const useEditorStore = create<EditorState>((set, get) => ({
  codeTabs: [],
  mdTabs: [],
  activeCodeTabId: null,
  activeMdTabId: null,
  focusedFilePath: null,
  fileBrowserOpen: false,
  fileBrowserTarget: 'auto',
  saving: false,
  error: null,
  diffMode: false,

  openFile: async (filePath, forceEditorType) => {
    if (!filePath.trim()) return

    const editorType = forceEditorType || detectEditorType(filePath)
    const filename = basename(filePath)

    // 用 get() 读取最新状态，无需 ref
    const existingTabs = editorType === 'code' ? get().codeTabs : get().mdTabs
    const existing = existingTabs.find((t) => t.path === filePath)
    if (existing) {
      set(editorType === 'code'
        ? { activeCodeTabId: existing.id }
        : { activeMdTabId: existing.id })
      return
    }

    const tabId = nextTabId()

    // 先创建 loading Tab
    const newTab: EditorTab = {
      id: tabId,
      path: filePath,
      filename,
      content: '',
      savedContent: '',
      language: '',
      dirty: false,
      editorType,
      loading: true,
    }

    set((s) => editorType === 'code'
      ? { codeTabs: [...s.codeTabs, newTab], activeCodeTabId: tabId, error: null, focusedFilePath: filePath }
      : { mdTabs: [...s.mdTabs, newTab], activeMdTabId: tabId, error: null, focusedFilePath: filePath })

    try {
      const resp = await fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(filePath)}`)
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      set((s) => {
        const tabs = editorType === 'code' ? s.codeTabs : s.mdTabs
        const updated = tabs.map((t) =>
          t.id === tabId
            ? { ...t, content: data.content || '', savedContent: data.content || '', dirty: false, loading: false, language: data.language || '' }
            : t,
        )
        return editorType === 'code' ? { codeTabs: updated } : { mdTabs: updated }
      })
    } catch (e) {
      // 移除 loading Tab
      set((s) => {
        const tabs = editorType === 'code' ? s.codeTabs : s.mdTabs
        const filtered = tabs.filter((t) => t.id !== tabId)
        return editorType === 'code'
          ? { codeTabs: filtered, error: `打开文件失败: ${e instanceof Error ? e.message : String(e)}` }
          : { mdTabs: filtered, error: `打开文件失败: ${e instanceof Error ? e.message : String(e)}` }
      })
    }
  },

  openFileForAgent: async (filePath, editorType, opts) => {
    if (!filePath.trim()) return
    // 打开右侧面板 Code 视图并聚焦该文件（Work/Code 模式均支持）
    useUIStore.getState().openRightPanel('code')
    set({ focusedFilePath: filePath })

    const tabs = editorType === 'code' ? get().codeTabs : get().mdTabs
    const existing = tabs.find((t) => t.path === filePath)

    if (existing) {
      // 已打开：聚焦；未 dirty 时重新拉取最新内容
      set(editorType === 'code'
        ? { activeCodeTabId: existing.id }
        : { activeMdTabId: existing.id })
      if (!existing.dirty && !existing.loading) {
        try {
          const resp = await fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(filePath)}`)
          if (resp.ok) {
            const data = await resp.json()
            set((s) => {
              const list = editorType === 'code' ? s.codeTabs : s.mdTabs
              const updated = list.map((t) =>
                t.id === existing.id
                  ? { ...t, content: data.content || '', savedContent: data.content || '', dirty: false, language: data.language || t.language }
                  : t,
              )
              return editorType === 'code' ? { codeTabs: updated } : { mdTabs: updated }
            })
          }
        } catch (e) {
          set({ error: `文件重新加载失败: ${e instanceof Error ? e.message : String(e)}` })
        }
      }
    } else {
      // 未打开：新建 Tab 并加载内容
      await get().openFile(filePath, editorType)
    }

    // 打开/聚焦完成后再设置 diff 模式（switchTab 会重置为 false）
    set({ diffMode: !!opts?.diff })
  },

  saveFile: async (tabId, editorType) => {
    const tabs = editorType === 'code' ? get().codeTabs : get().mdTabs
    const tab = tabs.find((t) => t.id === tabId)
    if (!tab || !tab.dirty) return

    set({ saving: true })
    try {
      const resp = await fetch(`${API_BASE}/api/file/write`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: tab.path, content: tab.content }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      set((s) => {
        const tabs = editorType === 'code' ? s.codeTabs : s.mdTabs
        const updated = tabs.map((t) =>
          t.id === tabId ? { ...t, savedContent: t.content, dirty: false } : t,
        )
        return editorType === 'code'
          ? { codeTabs: updated, saving: false }
          : { mdTabs: updated, saving: false }
      })
    } catch (e) {
      set({ error: `保存失败: ${e instanceof Error ? e.message : String(e)}`, saving: false })
    }
  },

  closeTab: (tabId, editorType) => {
    set((s) => {
      if (editorType === 'code') {
        const tabs = s.codeTabs.filter((t) => t.id !== tabId)
        let activeId = s.activeCodeTabId
        if (activeId === tabId) {
          activeId = tabs.length > 0 ? tabs[tabs.length - 1].id : null
        }
        return { codeTabs: tabs, activeCodeTabId: activeId }
      } else {
        const tabs = s.mdTabs.filter((t) => t.id !== tabId)
        let activeId = s.activeMdTabId
        if (activeId === tabId) {
          activeId = tabs.length > 0 ? tabs[tabs.length - 1].id : null
        }
        return { mdTabs: tabs, activeMdTabId: activeId }
      }
    })
  },

  switchTab: (tabId, editorType) => {
    set(editorType === 'code'
      ? { activeCodeTabId: tabId, diffMode: false }
      : { activeMdTabId: tabId, diffMode: false })
  },

  updateContent: (tabId, editorType, content) => {
    set((s) => {
      const tabs = editorType === 'code' ? s.codeTabs : s.mdTabs
      const updated = tabs.map((t) =>
        t.id === tabId
          ? { ...t, content, dirty: t.savedContent !== content }
          : t,
      )
      return editorType === 'code' ? { codeTabs: updated } : { mdTabs: updated }
    })
  },

  openFileBrowser: (target = 'auto') => {
    set({ fileBrowserOpen: true, fileBrowserTarget: target })
  },

  closeFileBrowser: () => {
    set({ fileBrowserOpen: false })
  },

  clearError: () => {
    set({ error: null })
  },

  toggleDiffMode: () => {
    set((s) => ({ diffMode: !s.diffMode }))
  },

  persistWorkspaceState: (() => {
    // 项目管理已移除，此函数保留为空操作以兼容调用方
    return () => {
      // no-op
    }
  })(),

  restoreWorkspaceState: async (state) => {
    // 清除当前标签页
    set({ codeTabs: [], mdTabs: [], activeCodeTabId: null, activeMdTabId: null, focusedFilePath: null })
    // 重新打开之前保存的文件
    for (const f of state.open_files) {
      await get().openFile(f.path)
    }
    // 恢复活动文件焦点
    if (state.active_file) {
      const codeTab = get().codeTabs.find((t) => t.path === state.active_file)
      if (codeTab) {
        set({ activeCodeTabId: codeTab.id, focusedFilePath: state.active_file })
      } else {
        const mdTab = get().mdTabs.find((t) => t.path === state.active_file)
        if (mdTab) {
          set({ activeMdTabId: mdTab.id, focusedFilePath: state.active_file })
        }
      }
    }
  },
}))

// ── PanelBus 订阅（模块级注册一次）──

/** 依据事件 meta 判定是否自动进入 Git Diff 视图。
 * 编辑已有文件(edit)或覆盖已有文件(write & created===false)→ 显示 Diff；
 * 新建文件/读取 → 直接显示内容。 */
function shouldShowDiff(meta: Record<string, unknown> | undefined): boolean {
  if (!meta) return false
  const op = meta.op
  if (op === 'edit') return true
  if (op === 'write' && meta.created === false) return true
  return false
}

subscribePanelEvent('code', (ev) => {
  if (ev.type === 'panel_open' && ev.panelId) {
    // LLM 打开/写入/编辑文件时自动弹出编辑器并聚焦；按 meta 决定是否进入 Diff
    useEditorStore.getState().openFileForAgent(ev.panelId, 'code', { diff: shouldShowDiff(ev.meta) })
  } else if (ev.type === 'panel_update' && ev.panelId) {
    // 兼容旧的 panel_update：Agent 修改了文件，重新加载内容（仅当 Tab 未 dirty 时）
    const tab = useEditorStore.getState().codeTabs.find((t) => t.path === ev.panelId)
    if (tab && !tab.dirty && !tab.loading) {
      fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(ev.panelId)}`)
        .then((r) => r.json())
        .then((data) => {
          useEditorStore.setState((s) => ({
            codeTabs: s.codeTabs.map((t) =>
              t.id === tab.id
                ? { ...t, content: data.content || '', savedContent: data.content || '', dirty: false, language: data.language }
                : t,
            ),
          }))
        })
        .catch((e) => {
          useEditorStore.setState({ error: `文件重新加载失败: ${e instanceof Error ? e.message : String(e)}` })
        })
    }
  }
})

subscribePanelEvent('md', (ev) => {
  if (ev.type === 'panel_open' && ev.panelId) {
    // LLM 打开/写入/编辑文件时自动弹出编辑器并聚焦；按 meta 决定是否进入 Diff
    useEditorStore.getState().openFileForAgent(ev.panelId, 'md', { diff: shouldShowDiff(ev.meta) })
  } else if (ev.type === 'panel_update' && ev.panelId) {
    const tab = useEditorStore.getState().mdTabs.find((t) => t.path === ev.panelId)
    if (tab && !tab.dirty) {
      fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(ev.panelId)}`)
        .then((r) => r.json())
        .then((data) => {
          useEditorStore.setState((s) => ({
            mdTabs: s.mdTabs.map((t) =>
              t.id === tab.id
                ? { ...t, content: data.content || '', savedContent: data.content || '', dirty: false, language: data.language }
                : t,
            ),
          }))
        })
        .catch((e) => {
          useEditorStore.setState({ error: `文件重新加载失败: ${e instanceof Error ? e.message : String(e)}` })
        })
    }
  }
})
