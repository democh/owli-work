/**
 * 请求体编辑器
 *
 * 支持 none / json / form / text / raw 类型切换。
 * JSON 模式提供格式化按钮；form 模式复用 KeyValueEditor。
 */
import { useMemo } from 'react'
import { Code2 } from 'lucide-react'
import type { RequestBody } from '@/stores/apiStore'
import { KeyValueEditor } from './KeyValueEditor'

interface BodyEditorProps {
  body: RequestBody
  onChange: (body: RequestBody) => void
}

export function BodyEditor({ body, onChange }: BodyEditorProps) {
  const bodyType = body.type || 'none'

  const formEntries = useMemo(() => {
    if (bodyType !== 'form') return {}
    try {
      return JSON.parse(body.content || '{}')
    } catch {
      return {}
    }
  }, [bodyType, body.content])

  const handleTypeChange = (type: RequestBody['type']) => {
    if (type === 'none') {
      onChange({ type: 'none', content: '' })
    } else if (type === 'json') {
      onChange({ type: 'json', content: body.content || '{\n  \n}' })
    } else if (type === 'form') {
      onChange({ type: 'form', content: body.content || '{}' })
    } else if (type === 'text') {
      onChange({ type: 'text', content: body.content || '' })
    } else if (type === 'raw') {
      onChange({ type: 'raw', content: body.content || '' })
    }
  }

  const handleFormatJson = () => {
    try {
      const parsed = JSON.parse(body.content)
      onChange({ ...body, content: JSON.stringify(parsed, null, 2) })
    } catch {
      // 格式化失败则不处理
    }
  }

  return (
    <div className="api-body-editor">
      <div className="api-body-types">
        {(['none', 'json', 'form', 'text', 'raw'] as const).map((t) => (
          <button
            key={t}
            className={`api-body-type-btn ${bodyType === t ? 'active' : ''}`}
            onClick={() => handleTypeChange(t)}
          >
            {t === 'none' ? '无' : t === 'json' ? 'JSON' : t === 'form' ? '表单' : t === 'text' ? '文本' : '原始'}
          </button>
        ))}
        {bodyType === 'json' && (
          <button className="api-body-format-btn" onClick={handleFormatJson} title="格式化 JSON">
            <Code2 size={12} />
            <span>格式化</span>
          </button>
        )}
      </div>

      {bodyType === 'none' && (
        <div className="api-body-none">此请求没有请求体</div>
      )}

      {bodyType === 'json' && (
        <textarea
          className="api-body-textarea api-body-json"
          value={body.content}
          onChange={(e) => onChange({ ...body, content: e.target.value })}
          placeholder='{\n  "key": "value"\n}'
          spellCheck={false}
        />
      )}

      {bodyType === 'form' && (
        <KeyValueEditor
          data={formEntries}
          onChange={(data) => onChange({ ...body, content: JSON.stringify(data) })}
          keyPlaceholder="字段名"
          valuePlaceholder="值"
        />
      )}

      {bodyType === 'text' && (
        <textarea
          className="api-body-textarea"
          value={body.content}
          onChange={(e) => onChange({ ...body, content: e.target.value })}
          placeholder="请求体文本内容"
          spellCheck={false}
        />
      )}

      {bodyType === 'raw' && (
        <textarea
          className="api-body-textarea"
          value={body.content}
          onChange={(e) => onChange({ ...body, content: e.target.value })}
          placeholder="原始请求体内容"
          spellCheck={false}
        />
      )}
    </div>
  )
}
