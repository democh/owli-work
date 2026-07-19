/**
 * 文件树右键上下文菜单
 *
 * 功能：
 * - 文件项：打开、重命名、删除、复制路径
 * - 目录项：新建文件、新建文件夹、重命名、删除、折叠全部
 * - 空白区域：新建文件、新建文件夹、刷新
 *
 * 使用方式：
 * <FileTreeContextMenu
 *   x={...} y={...}
 *   targetPath="src/main.ts"
 *   targetType="file" | "directory" | "empty"
 *   onClose={() => ...}
 *   onOpen={(path) => ...}
 *   onRename={(oldPath, newName) => ...}
 *   onDelete={(path) => ...}
 *   onCreateFile={(parentDir) => ...}
 *   onCreateDir={(parentDir) => ...}
 *   onRefresh={() => ...}
 * />
 */
import { useEffect, useRef } from 'react'
import {
  FilePlus,
  FolderPlus,
  Pencil,
  Trash2,
  Copy,
  RefreshCw,
  ChevronDown,
  FileCode,
} from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

export type ContextMenuTarget = 'file' | 'directory' | 'empty'

export interface FileTreeContextMenuProps {
  x: number
  y: number
  targetPath: string
  targetType: ContextMenuTarget
  onClose: () => void
  onOpen?: (path: string) => void
  onRename?: (path: string) => void
  onDelete?: (path: string) => void
  onCreateFile?: (parentDir: string) => void
  onCreateDir?: (parentDir: string) => void
  onRefresh?: () => void
  onCollapseAll?: () => void
}

interface MenuItem {
  label: string
  icon: typeof FileCode
  onClick: () => void
  danger?: boolean
}

export function FileTreeContextMenu({
  x,
  y,
  targetPath,
  targetType,
  onClose,
  onOpen,
  onRename,
  onDelete,
  onCreateFile,
  onCreateDir,
  onRefresh,
  onCollapseAll,
}: FileTreeContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null)

  // 点击外部或 ESC 关闭
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        onClose()
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [onClose])

  // 复制路径到剪贴板
  const copyPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path)
    } catch {
      // 静默失败
    }
    onClose()
  }

  // 删除文件或目录
  const handleDelete = async () => {
    if (targetType === 'directory') {
      // 目录删除需二次确认
      const confirmed = window.confirm(`确认删除目录 "${targetPath}" 及其所有内容？`)
      if (!confirmed) {
        onClose()
        return
      }
    }
    try {
      const resp = await fetch(`${API_BASE}/api/file/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: targetPath }),
      })
      if (resp.ok) {
        onDelete?.(targetPath)
      }
    } catch {
      // 静默失败
    }
    onClose()
  }

  // 构建菜单项
  let items: MenuItem[] = []

  if (targetType === 'file') {
    items = [
      { label: '打开', icon: FileCode, onClick: () => { onOpen?.(targetPath); onClose() } },
      { label: '重命名', icon: Pencil, onClick: () => { onRename?.(targetPath); onClose() } },
      { label: '复制路径', icon: Copy, onClick: () => copyPath(targetPath) },
      { label: '删除', icon: Trash2, onClick: handleDelete, danger: true },
    ]
  } else if (targetType === 'directory') {
    items = [
      { label: '新建文件', icon: FilePlus, onClick: () => { onCreateFile?.(targetPath); onClose() } },
      { label: '新建文件夹', icon: FolderPlus, onClick: () => { onCreateDir?.(targetPath); onClose() } },
      { label: '重命名', icon: Pencil, onClick: () => { onRename?.(targetPath); onClose() } },
      { label: '复制路径', icon: Copy, onClick: () => copyPath(targetPath) },
    ]
    if (onCollapseAll) {
      items.push({ label: '折叠子项', icon: ChevronDown, onClick: () => { onCollapseAll(); onClose() } })
    }
    items.push({ label: '删除', icon: Trash2, onClick: handleDelete, danger: true })
  } else {
    // 空白区域
    const parentDir = targetPath || ''
    items = [
      { label: '新建文件', icon: FilePlus, onClick: () => { onCreateFile?.(parentDir); onClose() } },
      { label: '新建文件夹', icon: FolderPlus, onClick: () => { onCreateDir?.(parentDir); onClose() } },
      { label: '刷新', icon: RefreshCw, onClick: () => { onRefresh?.(); onClose() } },
    ]
  }

  // 边界检测：确保菜单不超出视口
  const adjustedX = Math.min(x, window.innerWidth - 200)
  const adjustedY = Math.min(y, window.innerHeight - items.length * 32 - 16)

  return (
    <div
      ref={menuRef}
      className="file-tree-context-menu"
      style={{ position: 'fixed', left: adjustedX, top: adjustedY, zIndex: 10000 }}
    >
      {items.map((item, i) => (
        <div
          key={i}
          className={`file-tree-context-menu-item${item.danger ? ' danger' : ''}`}
          onClick={(e) => {
            e.stopPropagation()
            item.onClick()
          }}
        >
          <item.icon size={13} />
          <span>{item.label}</span>
        </div>
      ))}
    </div>
  )
}
