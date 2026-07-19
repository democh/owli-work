/**
 * 文件浏览器弹窗
 *
 * 功能：
 * - 目录树导航（调用 /api/file/list）
 * - 文件列表（图标区分文件/目录）
 * - 路径输入框（支持手动输入）
 * - 双击文件打开
 * - 确定/取消按钮
 */
import { useState, useEffect, useCallback } from 'react'
import { Folder, File as FileIcon, ChevronRight, ArrowLeft, X } from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

interface FileEntry {
  name: string
  type: 'directory' | 'file'
  size: number
  modified: number
  language?: string
  is_markdown?: boolean
}

interface FileBrowserProps {
  onOpen: (path: string) => void
  onClose: () => void
  filter?: 'code' | 'md' | 'all'  // 文件类型筛选
}

export function FileBrowser({ onOpen, onClose, filter = 'all' }: FileBrowserProps) {
  const [currentPath, setCurrentPath] = useState('')
  const [entries, setEntries] = useState<FileEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedFile, setSelectedFile] = useState<string | null>(null)
  const [pathInput, setPathInput] = useState('')

  // 加载目录内容
  const loadDir = useCallback(async (dirPath: string) => {
    setLoading(true)
    try {
      const resp = await fetch(`${API_BASE}/api/file/list?path=${encodeURIComponent(dirPath)}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      setEntries(data.entries || [])
      setCurrentPath(data.path || '')
      setPathInput(data.path || '')
      setSelectedFile(null)
    } catch {
      setEntries([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadDir('')
  }, [loadDir])

  // 导航到子目录
  const navigateTo = (dirName: string) => {
    const newPath = currentPath ? `${currentPath}/${dirName}` : dirName
    loadDir(newPath)
  }

  // 返回上级目录
  const goUp = () => {
    if (!currentPath) return
    const parts = currentPath.split('/')
    parts.pop()
    loadDir(parts.join('/'))
  }

  // 双击文件打开
  const handleFileDoubleClick = (entry: FileEntry) => {
    if (entry.type !== 'file') return
    // 筛选检查
    if (filter === 'code' && entry.is_markdown) return
    if (filter === 'md' && !entry.is_markdown) return
    const fullPath = currentPath ? `${currentPath}/${entry.name}` : entry.name
    onOpen(fullPath)
    onClose()
  }

  // 确定按钮
  const handleConfirm = () => {
    if (selectedFile) {
      // 检查是否为目录
      const entry = entries.find(e => e.name === selectedFile)
      if (entry?.type === 'directory') {
        navigateTo(selectedFile)
        return
      }
      const fullPath = currentPath ? `${currentPath}/${selectedFile}` : selectedFile
      onOpen(fullPath)
      onClose()
      return
    }
    const inputPath = pathInput.trim()
    if (!inputPath) return
    // 若输入的就是当前所在目录本身（导航后 pathInput 会同步为当前目录），
    // 说明未选择具体文件，不能把目录当作文件打开
    if (inputPath === currentPath) return
    // 检查输入路径末段是否为当前列表中的目录
    const fileName = inputPath.split('/').pop() || inputPath
    const entry = entries.find(e => e.name === fileName)
    if (entry?.type === 'directory') {
      navigateTo(fileName)
      return
    }
    onOpen(inputPath)
    onClose()
  }

  // 过滤显示的文件
  const filteredEntries = entries.filter(e => {
    if (e.type === 'directory') return true
    if (filter === 'code') return !e.is_markdown
    if (filter === 'md') return e.is_markdown
    return true
  })

  const directories = filteredEntries.filter(e => e.type === 'directory')
  const files = filteredEntries.filter(e => e.type === 'file')

  return (
    <div className="file-browser-overlay" onClick={onClose}>
      <div className="file-browser-modal" onClick={e => e.stopPropagation()}>
        {/* 头部 */}
        <div className="file-browser-header">
          <h3>打开文件</h3>
          <button className="file-browser-close" onClick={onClose} title="关闭">
            <X size={16} />
          </button>
        </div>

        {/* 路径导航栏 */}
        <div className="file-browser-navbar">
          <button
            className="file-browser-nav-btn"
            onClick={goUp}
            disabled={!currentPath}
            title="返回上级目录"
          >
            <ArrowLeft size={14} />
          </button>
          <div className="file-browser-breadcrumb">
            <span
              className="file-browser-crumb"
              onClick={() => loadDir('')}
            >
              workspace
            </span>
            {currentPath && currentPath.split('/').map((part, i, arr) => (
              <span key={i} className="file-browser-crumb-item">
                <ChevronRight size={12} />
                <span
                  className="file-browser-crumb"
                  onClick={() => loadDir(arr.slice(0, i + 1).join('/'))}
                >
                  {part}
                </span>
              </span>
            ))}
          </div>
        </div>

        {/* 路径输入框 */}
        <div className="file-browser-path-input">
          <input
            type="text"
            value={pathInput}
            onChange={e => setPathInput(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') {
                if (pathInput.trim()) {
                  // 判断是文件还是目录
                  loadDir(pathInput.trim())
                }
              }
            }}
            placeholder="输入路径或浏览目录..."
          />
        </div>

        {/* 文件列表 */}
        <div className="file-browser-list">
          {loading ? (
            <div className="file-browser-loading">加载中...</div>
          ) : filteredEntries.length === 0 ? (
            <div className="file-browser-empty">空目录</div>
          ) : (
            <>
              {directories.map(entry => (
                <div
                  key={entry.name}
                  className="file-browser-entry directory"
                  onClick={() => navigateTo(entry.name)}
                  style={{ cursor: 'pointer' }}
                >
                  <Folder size={16} className="file-browser-icon" />
                  <span className="file-browser-name">{entry.name}</span>
                </div>
              ))}
              {files.map(entry => (
                <div
                  key={entry.name}
                  className={`file-browser-entry file ${selectedFile === entry.name ? 'selected' : ''}`}
                  onClick={() => setSelectedFile(entry.name)}
                  onDoubleClick={() => handleFileDoubleClick(entry)}
                >
                  <FileIcon size={16} className="file-browser-icon" />
                  <span className="file-browser-name">{entry.name}</span>
                  {entry.language && (
                    <span className="file-browser-lang">{entry.language}</span>
                  )}
                </div>
              ))}
            </>
          )}
        </div>

        {/* 底部按钮 */}
        <div className="file-browser-footer">
          <button className="file-browser-btn cancel" onClick={onClose}>
            取消
          </button>
          <button
            className="file-browser-btn confirm"
            onClick={handleConfirm}
            disabled={!selectedFile && (!pathInput.trim() || pathInput.trim() === currentPath)}
          >
            打开
          </button>
        </div>
      </div>
    </div>
  )
}
