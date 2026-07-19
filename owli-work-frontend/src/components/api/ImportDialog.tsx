/**
 * OpenAPI 导入对话框
 *
 * 支持粘贴 OpenAPI/Swagger JSON 或 YAML 文档，解析并导入为请求列表。
 */
import { useState } from 'react'
import { Upload, X, FileText, Loader2 } from 'lucide-react'
import { useApiStore } from '@/stores/apiStore'

export function ImportDialog() {
  const showImportDialog = useApiStore((s) => s.showImportDialog)
  const setShowImportDialog = useApiStore((s) => s.setShowImportDialog)
  const importOpenAPI = useApiStore((s) => s.importOpenAPI)
  const activeProject = useApiStore((s) => s.activeProject)

  const [content, setContent] = useState('')
  const [format, setFormat] = useState<'auto' | 'json' | 'yaml'>('auto')
  const [importing, setImporting] = useState(false)
  const [result, setResult] = useState<{ count: number } | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (!showImportDialog) return null

  const handleImport = async () => {
    if (!content.trim()) {
      setError('请粘贴 OpenAPI 文档内容')
      return
    }
    setImporting(true)
    setError(null)
    setResult(null)
    try {
      const count = await importOpenAPI(content, format)
      setResult({ count })
      if (count > 0) {
        setTimeout(() => {
          setShowImportDialog(false)
          setContent('')
          setResult(null)
        }, 1500)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setImporting(false)
    }
  }

  const handleClose = () => {
    setShowImportDialog(false)
    setContent('')
    setResult(null)
    setError(null)
  }

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const text = reader.result as string
      setContent(text)
      // 根据文件扩展名自动判断格式
      if (file.name.endsWith('.yaml') || file.name.endsWith('.yml')) {
        setFormat('yaml')
      } else if (file.name.endsWith('.json')) {
        setFormat('json')
      }
    }
    reader.readAsText(file)
  }

  return (
    <div className="api-import-overlay" onClick={handleClose}>
      <div className="api-import-dialog" onClick={(e) => e.stopPropagation()}>
        <div className="api-import-header">
          <div className="api-import-title">
            <Upload size={16} />
            <span>导入 OpenAPI 文档</span>
          </div>
          <button className="api-import-close" onClick={handleClose}>
            <X size={16} />
          </button>
        </div>

        <div className="api-import-body">
          {!activeProject ? (
            <div className="api-import-no-project">请先选择一个项目</div>
          ) : (
            <>
              <div className="api-import-info">
                导入到项目：<strong>{activeProject.name}</strong>
              </div>

              <div className="api-import-format">
                <label>格式：</label>
                <select value={format} onChange={(e) => setFormat(e.target.value as typeof format)}>
                  <option value="auto">自动检测</option>
                  <option value="json">JSON</option>
                  <option value="yaml">YAML</option>
                </select>
                <label className="api-import-file-label">
                  <FileText size={13} />
                  <span>从文件导入</span>
                  <input type="file" accept=".json,.yaml,.yml" onChange={handleFileUpload} style={{ display: 'none' }} />
                </label>
              </div>

              <textarea
                className="api-import-textarea"
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder='粘贴 OpenAPI/Swagger 文档内容...\n\n{\n  "openapi": "3.0.0",\n  "paths": {...}\n}'
                spellCheck={false}
              />

              {error && (
                <div className="api-import-error">{error}</div>
              )}
              {result && (
                <div className="api-import-success">
                  成功导入 {result.count} 个请求
                </div>
              )}
            </>
          )}
        </div>

        <div className="api-import-footer">
          <button className="api-import-cancel" onClick={handleClose}>取消</button>
          <button
            className="api-import-confirm"
            onClick={handleImport}
            disabled={importing || !content.trim() || !activeProject}
          >
            {importing ? <Loader2 size={13} className="api-spin" /> : <Upload size={13} />}
            {importing ? '导入中...' : '导入'}
          </button>
        </div>
      </div>
    </div>
  )
}
