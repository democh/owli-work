/**
 * 文件交付卡片（对话流内）
 *
 * 渲染 Agent 通过 ShareFileTool 交付的文件：
 * 图标 + 文件名 + 类型徽章 + 大小/描述 + 预览按钮 + 下载按钮。
 * 点击预览按钮在右侧面板打开文件预览（Code/MD 编辑器视图）。
 */
import { Download, Eye } from 'lucide-react'
import { getFileIcon, getFileType, formatFileSize, isPreviewable } from '@/lib/fileUtils'
import { useEditorStore } from '@/stores/editorStore'

interface FileCardProps {
  filename: string
  path: string
  size: number
  description?: string
}

export function FileCard({ filename, path, size, description }: FileCardProps) {
  const ft = getFileType(filename)
  const sizeStr = formatFileSize(size)
  const downloadUrl = `${import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`}/api/download?path=${encodeURIComponent(path)}`
  const previewable = isPreviewable(filename)

  const handlePreview = () => {
    if (!path) return
    const editorType = /\.(md|markdown)$/i.test(filename) ? 'md' : 'code'
    useEditorStore.getState().openFileForAgent(path, editorType)
  }

  return (
    <div className="file-card-wrapper">
      <div className="file-card">
        <div className="file-card-icon">
          {getFileIcon(filename, 36)}
        </div>
        <div className="file-card-info">
          <div className="file-card-name">
            {filename}
            <span className="file-card-badge" style={{ background: ft.color }}>{ft.label}</span>
          </div>
          <div className="file-card-meta">
            {sizeStr}
            {description ? (sizeStr ? ' · ' : '') + description : ''}
          </div>
        </div>
        <div className="file-card-actions">
          {previewable && (
            <button
              className="file-card-preview"
              onClick={handlePreview}
              title="在右侧面板预览"
            >
              <Eye size={14} />
              预览
            </button>
          )}
          <a
            className="file-card-download"
            href={downloadUrl}
            download={filename}
          >
            <Download size={14} />
            下载
          </a>
        </div>
      </div>
    </div>
  )
}
