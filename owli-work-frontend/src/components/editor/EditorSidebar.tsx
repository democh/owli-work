/**
 * 编辑器侧栏 - 文件目录树
 *
 * 功能：
 * - 目录树导航（调用 /api/file/list）
 * - 单击文件夹展开/折叠
 * - 单击文件打开
 * - 面包屑路径导航
 * - 新建文件 / 文件夹（内联输入）
 * - 刷新按钮
 * - 右键上下文菜单（重命名/删除/复制路径）
 * - 文件类型图标
 * - 自动刷新（5秒轮询，静默）
 * - 展开/折叠全部
 */
import { useState, useEffect, useCallback, useRef, memo } from 'react'
import {
  Folder, FolderOpen, File as FileIcon, ChevronRight, ChevronDown,
  RefreshCw, X, FilePlus, FolderPlus, FileCode, FileText, Braces,
  Palette, Globe, ListCollapse, ListTree,
} from 'lucide-react'
import { useEditorStore } from '@/stores/editorStore'
import { useAgentStore } from '@/stores/agentStore'
import { FileTreeContextMenu, type ContextMenuTarget } from './FileTreeContextMenu'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

// 系统内部目录，不在文件树中显示
const HIDDEN_DIRS = new Set(['memories', 'sessions'])

interface FileEntry {
  name: string
  type: 'directory' | 'file'
  size: number
  modified: number
  language?: string
  is_markdown?: boolean
}

// ── 文件类型图标 ──

function getLanguageIcon(filename: string): typeof FileIcon {
  const ext = filename.split('.').pop()?.toLowerCase() || ''
  if (['ts', 'tsx', 'js', 'jsx', 'mjs', 'cjs', 'py', 'pyw', 'go', 'rs', 'java', 'kt', 'swift', 'c', 'cpp', 'cs', 'rb', 'php', 'sh', 'dart', 'lua'].includes(ext)) return FileCode
  if (['md', 'markdown', 'txt'].includes(ext)) return FileText
  if (['json', 'jsonc', 'yaml', 'yml', 'toml', 'xml'].includes(ext)) return Braces
  if (['css', 'scss', 'sass', 'less'].includes(ext)) return Palette
  if (['html', 'htm', 'vue', 'svelte', 'astro'].includes(ext)) return Globe
  return FileIcon
}

function getIconColor(filename: string): string {
  const ext = filename.split('.').pop()?.toLowerCase() || ''
  if (['ts', 'tsx'].includes(ext)) return 'var(--color-blue, #3b82f6)'
  if (['js', 'jsx', 'mjs', 'cjs'].includes(ext)) return 'var(--color-yellow, #eab308)'
  if (['py', 'pyw'].includes(ext)) return 'var(--color-green, #22c55e)'
  if (['json', 'jsonc'].includes(ext)) return 'var(--color-orange, #f97316)'
  if (['css', 'scss', 'sass', 'less'].includes(ext)) return 'var(--color-pink, #ec4899)'
  if (['html', 'htm'].includes(ext)) return 'var(--color-orange, #f97316)'
  return 'inherit'
}

interface EditorSidebarProps {
  onOpenFile: (path: string) => void
  onClose: () => void
  filter?: 'code' | 'md' | 'all'
  createSignal?: number
  refreshSignal?: number
}

// ── 右键菜单状态 ──
interface ContextMenuState {
  x: number
  y: number
  targetPath: string
  targetType: ContextMenuTarget
}

export function EditorSidebar({ onOpenFile, onClose, filter = 'all', createSignal, refreshSignal }: EditorSidebarProps) {
  const [currentPath, setCurrentPath] = useState('')
  const [entries, setEntries] = useState<FileEntry[]>([])
  const [loading, setLoading] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(new Set())
  const [workspaceRoot, setWorkspaceRoot] = useState('')
  const [loadError, setLoadError] = useState(false)
  const [creating, setCreating] = useState<'file' | 'dir' | null>(null)
  const [newName, setNewName] = useState('')
  const [createError, setCreateError] = useState('')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameName, setRenameName] = useState('')
  const [contextMenu, setContextMenu] = useState<ContextMenuState | null>(null)
  const newNameInputRef = useRef<HTMLInputElement>(null)
  const renameInputRef = useRef<HTMLInputElement>(null)
  const focusedFilePath = useEditorStore((s) => s.focusedFilePath)
  const agentWorkspace = useAgentStore((s) => s.workspace)
  const prevNavRef = useRef<string | null>(null)

  // 加载目录内容
  const loadDir = useCallback(async (dirPath: string): Promise<boolean> => {
    setLoading(true)
    setLoadError(false)
    try {
      const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(dirPath)}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      setEntries(data.entries || [])
      setCurrentPath(data.path || '')
      if (data.workspace) setWorkspaceRoot(data.workspace)
      setLoaded(true)
      return true
    } catch {
      setEntries([])
      setLoadError(true)
      return false
    } finally {
      setLoading(false)
    }
  }, [])

  // 静默刷新目录（不显示 loading，仅更新 entries）
  const silentRefresh = useCallback(async (dirPath: string) => {
    try {
      const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(dirPath)}`)
      if (!resp.ok) return
      const data = await resp.json()
      setEntries(data.entries || [])
      setCurrentPath(data.path || '')
      if (data.workspace) setWorkspaceRoot(data.workspace)
    } catch { /* ignore */ }
  }, [])

  // 挂载时自动加载 workspace 根目录
  useEffect(() => {
    if (loaded) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tryLoad = async () => {
      if (cancelled) return
      const ok = await loadDir('')
      if (ok || cancelled) return
      timer = setTimeout(tryLoad, 2000)
    }
    tryLoad()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [loaded, loadDir])

  // 当 workspace 发生变化时，重新加载文件树根目录
  useEffect(() => {
    if (!agentWorkspace) return
    setLoaded(false)
    setExpandedDirs(new Set())
    loadDir('')
  }, [agentWorkspace]) // eslint-disable-line react-hooks/exhaustive-deps

  // 自动刷新：每 5 秒静默刷新当前目录
  useEffect(() => {
    if (!loaded) return
    const timer = setInterval(() => {
      silentRefresh(currentPath)
    }, 5000)
    return () => clearInterval(timer)
  }, [loaded, currentPath, silentRefresh])

  // 将绝对路径转换为相对路径
  const toRelative = useCallback((absPath: string): string => {
    if (!absPath) return ''
    const normalized = absPath.replace(/\\/g, '/')
    if (!normalized.startsWith('/')) return normalized
    if (workspaceRoot && normalized.startsWith(workspaceRoot.replace(/\\/g, '/'))) {
      const rel = normalized.slice(workspaceRoot.length).replace(/^\//, '')
      return rel
    }
    return normalized
  }, [workspaceRoot])

  // 当 focusedFilePath 变化时，自动导航文件树
  useEffect(() => {
    if (!focusedFilePath) return
    const relPath = toRelative(focusedFilePath)
    if (!relPath) return
    if (relPath === prevNavRef.current) return
    prevNavRef.current = relPath

    const parts = relPath.split('/')
    const dirParts = parts.slice(0, -1)

    if (dirParts.length === 0) return

    const parentDir = dirParts.join('/')
    if (currentPath !== parentDir) {
      loadDir(parentDir)
    }

    setExpandedDirs(prev => {
      const next = new Set(prev)
      for (let i = 1; i <= dirParts.length; i++) {
        next.add(dirParts.slice(0, i).join('/'))
      }
      return next
    })
  }, [focusedFilePath, toRelative, currentPath, loadDir])

  const isFocused = useCallback((fileRelPath: string): boolean => {
    if (!focusedFilePath) return false
    return toRelative(focusedFilePath) === fileRelPath
  }, [focusedFilePath, toRelative])

  const toggleDir = (dirName: string) => {
    const fullPath = currentPath ? `${currentPath}/${dirName}` : dirName
    setExpandedDirs(prev => {
      const next = new Set(prev)
      if (next.has(fullPath)) next.delete(fullPath)
      else next.add(fullPath)
      return next
    })
  }

  const handleFileClick = (entry: FileEntry) => {
    if (filter === 'code' && entry.is_markdown) return
    if (filter === 'md' && !entry.is_markdown) return
    const fullPath = currentPath ? `${currentPath}/${entry.name}` : entry.name
    onOpenFile(fullPath)
  }

  const goUp = () => {
    if (!currentPath) return
    const parts = currentPath.split('/')
    parts.pop()
    loadDir(parts.join('/'))
  }

  // ── 展开/折叠全部 ──

  const expandAll = () => {
    // 收集所有目录路径并展开
    setExpandedDirs(prev => {
      const next = new Set(prev)
      for (const entry of entries) {
        if (entry.type === 'directory') {
          const fullPath = currentPath ? `${currentPath}/${entry.name}` : entry.name
          next.add(fullPath)
        }
      }
      return next
    })
  }

  const collapseAll = () => {
    setExpandedDirs(new Set())
  }

  // ── 新建文件 / 文件夹 ──

  const startCreate = (type: 'file' | 'dir') => {
    setCreating(type)
    setNewName('')
    setCreateError('')
    setTimeout(() => newNameInputRef.current?.focus(), 50)
  }

  useEffect(() => {
    if (createSignal && createSignal > 0) startCreate('file')
  }, [createSignal])

  useEffect(() => {
    if (refreshSignal && refreshSignal > 0) loadDir(currentPath)
  }, [refreshSignal]) // eslint-disable-line react-hooks/exhaustive-deps

  const confirmCreate = async () => {
    if (!newName.trim()) {
      setCreating(null)
      return
    }
    const trimName = newName.trim()
    const fullPath = currentPath ? `${currentPath}/${trimName}` : trimName
    setCreateError('')
    try {
      const resp = await fetch(`${API_BASE}/api/file/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: fullPath, type: creating === 'dir' ? 'directory' : 'file' }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: '创建失败' }))
        setCreateError(err.detail || '创建失败')
        return
      }
      await loadDir(currentPath)
      if (creating === 'file') {
        onOpenFile(fullPath)
      } else {
        setExpandedDirs(prev => {
          const next = new Set(prev)
          next.add(fullPath)
          return next
        })
      }
      setCreating(null)
      setNewName('')
    } catch {
      setCreateError('网络错误')
    }
  }

  const cancelCreate = () => {
    setCreating(null)
    setNewName('')
    setCreateError('')
  }

  const handleCreateKeydown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') { e.preventDefault(); confirmCreate() }
    else if (e.key === 'Escape') { e.preventDefault(); cancelCreate() }
  }

  // ── 重命名 ──

  const startRename = (path: string) => {
    const parts = path.split('/')
    setRenameName(parts.pop() || '')
    setRenaming(path)
    setTimeout(() => renameInputRef.current?.focus(), 50)
  }

  const confirmRename = async () => {
    if (!renaming || !renameName.trim()) {
      setRenaming(null)
      return
    }
    const trimName = renameName.trim()
    const parts = renaming.split('/')
    parts.pop()
    const newPath = parts.length > 0 ? `${parts.join('/')}/${trimName}` : trimName
    if (newPath === renaming) {
      setRenaming(null)
      return
    }
    try {
      const resp = await fetch(`${API_BASE}/api/file/rename`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ old_path: renaming, new_path: newPath }),
      })
      if (resp.ok) {
        await loadDir(currentPath)
      }
    } catch { /* ignore */ }
    setRenaming(null)
    setRenameName('')
  }

  const cancelRename = () => {
    setRenaming(null)
    setRenameName('')
  }

  const handleRenameKeydown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') { e.preventDefault(); confirmRename() }
    else if (e.key === 'Escape') { e.preventDefault(); cancelRename() }
  }

  // ── 右键菜单 ──

  const handleContextMenu = (e: React.MouseEvent, targetPath: string, targetType: ContextMenuTarget) => {
    e.preventDefault()
    e.stopPropagation()
    setContextMenu({ x: e.clientX, y: e.clientY, targetPath, targetType })
  }

  // 过滤显示的文件
  const filteredEntries = entries.filter(e => {
    if (e.type === 'directory' && HIDDEN_DIRS.has(e.name)) return false
    if (e.type === 'directory') return true
    if (filter === 'code') return !e.is_markdown
    if (filter === 'md') return e.is_markdown
    return true
  })

  const directories = filteredEntries.filter(e => e.type === 'directory')
  const files = filteredEntries.filter(e => e.type === 'file')

  return (
    <div className="editor-sidebar">
      {/* 头部：新建按钮 + 刷新 + 展开/折叠 + 关闭 */}
      <div className="editor-sidebar-header">
        <div className="editor-sidebar-actions">
          <button className="editor-sidebar-btn" onClick={() => startCreate('file')} title="新建文件">
            <FilePlus size={13} />
          </button>
          <button className="editor-sidebar-btn" onClick={() => startCreate('dir')} title="新建文件夹">
            <FolderPlus size={13} />
          </button>
          <button className="editor-sidebar-btn" onClick={() => loadDir(currentPath)} title="刷新">
            <RefreshCw size={13} />
          </button>
          <button className="editor-sidebar-btn" onClick={expandAll} title="展开全部">
            <ListTree size={13} />
          </button>
          <button className="editor-sidebar-btn" onClick={collapseAll} title="折叠全部">
            <ListCollapse size={13} />
          </button>
          <button className="editor-sidebar-btn" onClick={onClose} title="关闭">
            <X size={13} />
          </button>
        </div>
      </div>

      {!loaded ? (
        <div className="editor-sidebar-empty-state">
          {loadError ? (
            <>
              <RefreshCw size={28} className="editor-sidebar-empty-icon editor-sidebar-spinner" />
              <p className="editor-sidebar-empty-text">正在连接后端服务，请稍候…</p>
              <button className="editor-sidebar-open-folder-btn" onClick={() => loadDir('')}>
                立即重试
              </button>
            </>
          ) : loading ? (
            <>
              <RefreshCw size={28} className="editor-sidebar-empty-icon editor-sidebar-spinner" />
              <p className="editor-sidebar-empty-text">正在加载文件树…</p>
            </>
          ) : (
            <>
              <FolderOpen size={48} className="editor-sidebar-empty-icon" />
              <p className="editor-sidebar-empty-text">选择一个文件夹开始浏览</p>
              <button className="editor-sidebar-open-folder-btn" onClick={() => loadDir('')}>
                打开 workspace 根目录
              </button>
            </>
          )}
        </div>
      ) : (
        <>
          {/* 路径导航 */}
          <div className="editor-sidebar-path">
            {currentPath && (
              <button className="editor-sidebar-back" onClick={goUp} title="返回上级">
                ← 上级目录
              </button>
            )}
            <div className="editor-sidebar-breadcrumb">
              <span className="editor-sidebar-crumb" onClick={() => loadDir('')}>
                workspace
              </span>
              {currentPath && currentPath.split('/').map((part, i, arr) => (
                <span key={i} className="editor-sidebar-crumb-item">
                  <ChevronRight size={10} />
                  <span className="editor-sidebar-crumb" onClick={() => loadDir(arr.slice(0, i + 1).join('/'))}>
                    {part}
                  </span>
                </span>
              ))}
            </div>
          </div>

          {/* 文件列表 */}
          <div
            className="editor-sidebar-tree"
            onContextMenu={(e) => handleContextMenu(e, currentPath, 'empty')}
          >
            {loading ? (
              <div className="editor-sidebar-loading">加载中...</div>
            ) : (
              <>
                {/* 新建文件/文件夹内联输入 */}
                {creating && (
                  <div className="editor-sidebar-create-row">
                    {creating === 'dir' ? (
                      <Folder size={14} className="editor-sidebar-icon folder" />
                    ) : (
                      <FileIcon size={14} className="editor-sidebar-icon file" />
                    )}
                    <input
                      ref={newNameInputRef}
                      className="editor-sidebar-create-input"
                      type="text"
                      value={newName}
                      onChange={(e) => setNewName(e.target.value)}
                      onKeyDown={handleCreateKeydown}
                      onBlur={cancelCreate}
                      placeholder={creating === 'dir' ? '文件夹名称...' : '文件名称...'}
                    />
                  </div>
                )}
                {createError && (
                  <div className="editor-sidebar-create-error">{createError}</div>
                )}
                {filteredEntries.length === 0 && !creating ? (
                  <div className="editor-sidebar-empty">空目录</div>
                ) : (
                  <>
                    {directories.map(entry => {
                      const fullPath = currentPath ? `${currentPath}/${entry.name}` : entry.name
                      const isExpanded = expandedDirs.has(fullPath)
                      return (
                        <div key={entry.name} className="editor-sidebar-item directory">
                          <div
                            className="editor-sidebar-entry"
                            onClick={() => toggleDir(entry.name)}
                            onContextMenu={(e) => handleContextMenu(e, fullPath, 'directory')}
                          >
                            {isExpanded ? (
                              <ChevronDown size={12} className="editor-sidebar-chevron" />
                            ) : (
                              <ChevronRight size={12} className="editor-sidebar-chevron" />
                            )}
                            {isExpanded ? (
                              <FolderOpen size={14} className="editor-sidebar-icon folder" />
                            ) : (
                              <Folder size={14} className="editor-sidebar-icon folder" />
                            )}
                            <span className="editor-sidebar-name">{entry.name}</span>
                          </div>
                          {isExpanded && (
                            <div className="editor-sidebar-subtree">
                              <SubDirectory
                                path={fullPath}
                                filter={filter}
                                onOpenFile={onOpenFile}
                                focusedFilePath={focusedFilePath}
                                toRelative={toRelative}
                                refreshSignal={refreshSignal}
                                renaming={renaming}
                                renameName={renameName}
                                renameInputRef={renameInputRef}
                                onRenameChange={setRenameName}
                                onRenameConfirm={confirmRename}
                                onRenameCancel={cancelRename}
                                onRenameKeydown={handleRenameKeydown}
                                onContextMenu={handleContextMenu}
                              />
                            </div>
                          )}
                        </div>
                      )
                    })}
                    {files.map(entry => {
                      const fullPath = currentPath ? `${currentPath}/${entry.name}` : entry.name
                      const LangIcon = getLanguageIcon(entry.name)
                      const iconColor = getIconColor(entry.name)
                      const isRenaming = renaming === fullPath
                      return (
                        <div key={entry.name} className="editor-sidebar-item file">
                          {isRenaming ? (
                            <div className="editor-sidebar-create-row">
                              <FileIcon size={14} className="editor-sidebar-icon file" />
                              <input
                                ref={renameInputRef}
                                className="editor-sidebar-create-input"
                                type="text"
                                value={renameName}
                                onChange={(e) => setRenameName(e.target.value)}
                                onKeyDown={handleRenameKeydown}
                                onBlur={cancelRename}
                              />
                            </div>
                          ) : (
                            <div
                              className={`editor-sidebar-entry${isFocused(fullPath) ? ' active' : ''}`}
                              onClick={() => handleFileClick(entry)}
                              onContextMenu={(e) => handleContextMenu(e, fullPath, 'file')}
                            >
                              <LangIcon size={14} className="editor-sidebar-icon file" style={{ color: iconColor }} />
                              <span className="editor-sidebar-name">{entry.name}</span>
                              {entry.language && (
                                <span className="editor-sidebar-lang">{entry.language}</span>
                              )}
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </>
                )}
              </>
            )}
          </div>
        </>
      )}

      {/* 右键上下文菜单 */}
      {contextMenu && (
        <FileTreeContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          targetPath={contextMenu.targetPath}
          targetType={contextMenu.targetType}
          onClose={() => setContextMenu(null)}
          onOpen={(path) => onOpenFile(path)}
          onRename={(path) => startRename(path)}
          onDelete={() => loadDir(currentPath)}
          onCreateFile={() => startCreate('file')}
          onCreateDir={() => startCreate('dir')}
          onRefresh={() => loadDir(currentPath)}
          onCollapseAll={collapseAll}
        />
      )}
    </div>
  )
}

// ── 子目录递归组件 ──

interface SubDirectoryProps {
  path: string
  filter: 'code' | 'md' | 'all'
  onOpenFile: (path: string) => void
  focusedFilePath: string | null
  toRelative: (absPath: string) => string
  refreshSignal?: number
  renaming: string | null
  renameName: string
  renameInputRef: React.RefObject<HTMLInputElement | null>
  onRenameChange: (v: string) => void
  onRenameConfirm: () => void
  onRenameCancel: () => void
  onRenameKeydown: (e: React.KeyboardEvent) => void
  onContextMenu: (e: React.MouseEvent, targetPath: string, targetType: ContextMenuTarget) => void
}

const SubDirectory = memo(function SubDirectory({
  path, filter, onOpenFile, focusedFilePath, toRelative, refreshSignal,
  renaming, renameName, renameInputRef, onRenameChange, onRenameConfirm, onRenameCancel, onRenameKeydown,
  onContextMenu,
}: SubDirectoryProps) {
  const [entries, setEntries] = useState<FileEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(new Set())

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      setLoading(true)
      try {
        const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(path)}`)
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        const data = await resp.json()
        if (!cancelled) setEntries(data.entries || [])
      } catch {
        if (!cancelled) setEntries([])
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => { cancelled = true }
  }, [path])

  // 自动刷新：每 5 秒静默刷新
  useEffect(() => {
    const timer = setInterval(async () => {
      try {
        const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(path)}`)
        if (!resp.ok) return
        const data = await resp.json()
        setEntries(data.entries || [])
      } catch { /* ignore */ }
    }, 5000)
    return () => clearInterval(timer)
  }, [path])

  useEffect(() => {
    if (!refreshSignal || refreshSignal <= 0) return
    let cancelled = false
    const load = async () => {
      try {
        const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(path)}`)
        if (!resp.ok) return
        const data = await resp.json()
        if (!cancelled) setEntries(data.entries || [])
      } catch { /* ignore */ }
    }
    load()
    return () => { cancelled = true }
  }, [refreshSignal]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleDir = (dirName: string) => {
    const fullPath = `${path}/${dirName}`
    setExpandedDirs(prev => {
      const next = new Set(prev)
      if (next.has(fullPath)) next.delete(fullPath)
      else next.add(fullPath)
      return next
    })
  }

  const handleFileClick = (entry: FileEntry) => {
    if (filter === 'code' && entry.is_markdown) return
    if (filter === 'md' && !entry.is_markdown) return
    onOpenFile(`${path}/${entry.name}`)
  }

  const isFocused = (fileRelPath: string): boolean => {
    if (!focusedFilePath) return false
    return toRelative(focusedFilePath) === fileRelPath
  }

  // 如果聚焦文件在此目录内，自动展开
  useEffect(() => {
    if (!focusedFilePath) return
    const relPath = toRelative(focusedFilePath)
    if (relPath.startsWith(path + '/')) {
      setExpandedDirs(prev => {
        if (prev.has(path)) return prev
        const next = new Set(prev)
        next.add(path)
        return next
      })
    }
  }, [focusedFilePath, path, toRelative])

  const filteredEntries = entries.filter(e => {
    if (e.type === 'directory' && HIDDEN_DIRS.has(e.name)) return false
    if (e.type === 'directory') return true
    if (filter === 'code') return !e.is_markdown
    if (filter === 'md') return e.is_markdown
    return true
  })

  const directories = filteredEntries.filter(e => e.type === 'directory')
  const files = filteredEntries.filter(e => e.type === 'file')

  if (loading) return <div className="editor-sidebar-loading">加载中...</div>

  if (filteredEntries.length === 0) return <div className="editor-sidebar-empty">空</div>

  return (
    <>
      {directories.map(entry => {
        const fullPath = `${path}/${entry.name}`
        const isExpanded = expandedDirs.has(fullPath)
        return (
          <div key={entry.name} className="editor-sidebar-item directory">
            <div
              className="editor-sidebar-entry"
              onClick={() => toggleDir(entry.name)}
              onContextMenu={(e) => onContextMenu(e, fullPath, 'directory')}
            >
              {isExpanded ? (
                <ChevronDown size={12} className="editor-sidebar-chevron" />
              ) : (
                <ChevronRight size={12} className="editor-sidebar-chevron" />
              )}
              {isExpanded ? (
                <FolderOpen size={14} className="editor-sidebar-icon folder" />
              ) : (
                <Folder size={14} className="editor-sidebar-icon folder" />
              )}
              <span className="editor-sidebar-name">{entry.name}</span>
            </div>
            {isExpanded && (
              <div className="editor-sidebar-subtree">
                <SubDirectory
                  path={fullPath}
                  filter={filter}
                  onOpenFile={onOpenFile}
                  focusedFilePath={focusedFilePath}
                  toRelative={toRelative}
                  refreshSignal={refreshSignal}
                  renaming={renaming}
                  renameName={renameName}
                  renameInputRef={renameInputRef}
                  onRenameChange={onRenameChange}
                  onRenameConfirm={onRenameConfirm}
                  onRenameCancel={onRenameCancel}
                  onRenameKeydown={onRenameKeydown}
                  onContextMenu={onContextMenu}
                />
              </div>
            )}
          </div>
        )
      })}
      {files.map(entry => {
        const fullPath = `${path}/${entry.name}`
        const LangIcon = getLanguageIcon(entry.name)
        const iconColor = getIconColor(entry.name)
        const isRenaming = renaming === fullPath
        return (
          <div key={entry.name} className="editor-sidebar-item file">
            {isRenaming ? (
              <div className="editor-sidebar-create-row">
                <FileIcon size={14} className="editor-sidebar-icon file" />
                <input
                  ref={renameInputRef}
                  className="editor-sidebar-create-input"
                  type="text"
                  value={renameName}
                  onChange={(e) => onRenameChange(e.target.value)}
                  onKeyDown={onRenameKeydown}
                  onBlur={onRenameCancel}
                />
              </div>
            ) : (
              <div
                className={`editor-sidebar-entry${isFocused(fullPath) ? ' active' : ''}`}
                onClick={() => handleFileClick(entry)}
                onContextMenu={(e) => onContextMenu(e, fullPath, 'file')}
              >
                <LangIcon size={14} className="editor-sidebar-icon file" style={{ color: iconColor }} />
                <span className="editor-sidebar-name">{entry.name}</span>
                {entry.language && (
                  <span className="editor-sidebar-lang">{entry.language}</span>
                )}
              </div>
            )}
          </div>
        )
      })}
    </>
  )
})
