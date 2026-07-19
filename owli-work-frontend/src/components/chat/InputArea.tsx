import { useRef, useEffect, useCallback, useState } from 'react'
import { SendHorizontal, Square, Paperclip, WifiOff, FileCode, X as XIcon, Terminal } from 'lucide-react'
import { FileUpload } from './FileUpload'
import type { UploadedFile, UploadError } from './FileUpload'
import type { UploadedFileInfo } from '@/lib/types'
import { useChatStore } from '@/stores/chatStore'
import { useConnectionStore, sendMessage, stopAgent } from '@/stores/wsConnection'

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

interface MentionFile {
  name: string
  path: string
  type: 'file' | 'directory'
}

// 快捷命令定义
interface SlashCommand {
  name: string
  label: string
  description: string
  /** 执行时发送的实际消息 */
  message: string
}

const SLASH_COMMANDS: SlashCommand[] = [
  { name: 'test', label: '/test', description: '运行项目测试', message: '请运行项目的测试套件，报告结果。如果有失败的测试，分析原因并尝试修复。' },
  { name: 'lint', label: '/lint', description: '运行代码检查', message: '请运行项目的 lint/代码检查工具，报告并修复发现的问题。' },
  { name: 'fix', label: '/fix', description: '修复上次错误', message: '请检查并修复之前代码修改中产生的错误，运行验证确认修复成功。' },
  { name: 'review', label: '/review', description: '审查最近修改', message: '请审查最近的代码修改（git diff），检查潜在问题、代码质量和最佳实践。' },
]

interface InputAreaProps {
  inputRef?: React.RefObject<HTMLTextAreaElement | null>
}

export function InputArea({ inputRef }: InputAreaProps) {
  const internalRef = useRef<HTMLTextAreaElement>(null)
  const textareaRef = inputRef ?? internalRef
  const busy = useChatStore((s) => s.busy)
  const status = useConnectionStore((s) => s.status)
  const connected = status === 'connected'

  // Bug-fix: 防止重复发送消息（React StrictMode 或快速点击）
  const isSendingRef = useRef(false)

  const [showUpload, setShowUpload] = useState(false)
  const [uploadedFiles, setUploadedFiles] = useState<UploadedFile[]>([])

  // @文件引用状态
  const [mentionQuery, setMentionQuery] = useState<string | null>(null)
  const [mentionResults, setMentionResults] = useState<MentionFile[]>([])
  const [mentionIndex, setMentionIndex] = useState(0)
  const [mentionedFiles, setMentionedFiles] = useState<MentionFile[]>([])
  const mentionRangeRef = useRef<{ start: number; end: number } | null>(null)

  // /快捷命令状态
  const [slashQuery, setSlashQuery] = useState<string | null>(null)
  const [slashResults, setSlashResults] = useState<SlashCommand[]>([])
  const [slashIndex, setSlashIndex] = useState(0)

  const autoResize = useCallback(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 200) + 'px'
  }, [])

  useEffect(() => {
    autoResize()
  }, [autoResize])

  const handleSend = useCallback(async () => {
    // 忙碌时点击按钮 = 停止（优先检查，不受 textarea 内容影响）
    if (busy) {
      stopAgent()
      return
    }
    
    // Bug-fix: 防止重复发送
    if (isSendingRef.current) return
    isSendingRef.current = true
    
    const el = textareaRef.current
    if (!el) {
      isSendingRef.current = false
      return
    }
    const text = el.value.trim()
    if (!text || !connected) {
      isSendingRef.current = false
      return
    }
    // 将上传文件转换为 UploadedFileInfo 并随消息发送
    const files: UploadedFileInfo[] | undefined = uploadedFiles.length > 0
      ? uploadedFiles.map(f => ({
          filename: f.filename,
          path: f.path,
          size: f.size,
          type: f.type,
          markdown: f.markdown,
        }))
      : undefined

    // @文件引用：获取引用文件内容并附加到消息上下文
    let finalText = text

    if (mentionedFiles.length > 0) {
      const fileContents: string[] = []
      for (const file of mentionedFiles) {
        try {
          const res = await fetch(`${API_BASE}/api/file/read?path=${encodeURIComponent(file.path)}`)
          if (res.ok) {
            const data = await res.json()
            const content = data.content || ''
            const truncated = content.length > 5000 ? content.slice(0, 5000) + '\n... (内容过长，已截断)' : content
            fileContents.push(`--- 引用文件: ${file.path} ---\n\n\`\`\`\n${truncated}\n\`\`\``)
          }
        } catch {
          fileContents.push(`--- 引用文件: ${file.path} (读取失败) ---`)
        }
      }
      if (fileContents.length > 0) {
        finalText = `${text}\n\n<file_context>\n${fileContents.join('\n\n')}\n</file_context>`
      }
    }

    sendMessage(finalText, files)
    el.value = ''
    setUploadedFiles([])
    setMentionedFiles([])
    autoResize()
    
    // Bug-fix: 延迟重置标志，等待 busy 状态更新
    setTimeout(() => {
      isSendingRef.current = false
    }, 500)
  }, [busy, connected, textareaRef, autoResize, uploadedFiles, mentionedFiles])

  // @文件引用：检测输入中的 @ 符号
  const handleInputChange = useCallback(async () => {
    autoResize()
    const el = textareaRef.current
    if (!el) return
    const text = el.value
    const cursorPos = el.selectionStart

    // 检查光标前是否有未完成的 @引用
    const beforeCursor = text.slice(0, cursorPos)
    const atMatch = beforeCursor.match(/@(\S*)$/)
    if (atMatch) {
      const query = atMatch[1]
      setMentionQuery(query)
      mentionRangeRef.current = {
        start: cursorPos - atMatch[0].length,
        end: cursorPos,
      }
      // 搜索文件
      try {
        const res = await fetch(`${API_BASE}/api/file/list?path=`)
        if (res.ok) {
          const data = await res.json()
          const entries: MentionFile[] = (data.entries || [])
            .filter((e: { name: string; type: string }) => e.type === 'file')
            .map((e: { name: string; path?: string; type: string }) => ({
              name: e.name,
              path: e.path || e.name,
              type: e.type as 'file' | 'directory',
            }))
          const filtered = query
            ? entries.filter((e) => e.name.toLowerCase().includes(query.toLowerCase()))
            : entries
          setMentionResults(filtered.slice(0, 10))
          setMentionIndex(0)
        }
      } catch {
        setMentionResults([])
      }
    } else {
      setMentionQuery(null)
      setMentionResults([])
      mentionRangeRef.current = null
    }

    // / 快捷命令检测（仅在输入开头为 / 时触发）
    if (text.startsWith('/') && cursorPos === text.length) {
      const query = text.slice(1).toLowerCase()
      const matched = SLASH_COMMANDS.filter((c) =>
        c.name.startsWith(query) || c.label.includes(query)
      )
      setSlashQuery(query)
      setSlashResults(matched)
      setSlashIndex(0)
    } else {
      setSlashQuery(null)
      setSlashResults([])
    }
  }, [autoResize, textareaRef])

  // 选择文件引用
  const selectMention = useCallback((file: MentionFile) => {
    const el = textareaRef.current
    if (!el || !mentionRangeRef.current) return
    const { start, end } = mentionRangeRef.current
    const before = el.value.slice(0, start)
    const after = el.value.slice(end)
    el.value = before + `@${file.name}` + after
    el.selectionStart = el.selectionEnd = start + file.name.length + 1
    setMentionedFiles(prev => prev.find(f => f.path === file.path) ? prev : [...prev, file])
    setMentionQuery(null)
    setMentionResults([])
    mentionRangeRef.current = null
    autoResize()
    el.focus()
  }, [textareaRef, autoResize])

  // 移除已引用文件
  const removeMention = useCallback((path: string) => {
    setMentionedFiles(prev => prev.filter(f => f.path !== path))
  }, [])

  // 执行快捷命令
  const executeSlashCommand = useCallback((cmd: SlashCommand) => {
    const el = textareaRef.current
    if (!el) return
    el.value = ''
    setSlashQuery(null)
    setSlashResults([])
    autoResize()
    sendMessage(cmd.message)
  }, [textareaRef, autoResize])

  const handleKeyDown = useCallback((e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // /快捷命令键盘导航
    if (slashQuery !== null && slashResults.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setSlashIndex(i => (i + 1) % slashResults.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setSlashIndex(i => (i - 1 + slashResults.length) % slashResults.length)
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        executeSlashCommand(slashResults[slashIndex])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setSlashQuery(null)
        setSlashResults([])
        return
      }
    }
    // @文件引用键盘导航
    if (mentionQuery !== null && mentionResults.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setMentionIndex(i => (i + 1) % mentionResults.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setMentionIndex(i => (i - 1 + mentionResults.length) % mentionResults.length)
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        selectMention(mentionResults[mentionIndex])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setMentionQuery(null)
        setMentionResults([])
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }, [handleSend, mentionQuery, mentionResults, mentionIndex, selectMention, slashQuery, slashResults, slashIndex, executeSlashCommand])

  const handleFilesUploaded = useCallback((files: UploadedFile[], errors: UploadError[]) => {
    setUploadedFiles(prev => [...prev, ...files])
    if (errors.length === 0) {
      setShowUpload(false)
    }
  }, [])

  return (
    <div className="input-area">
      {/* Opt-8: 断连状态提示 */}
      {status === 'disconnected' && (
        <div className="connection-banner disconnected" role="status">
          <WifiOff size={14} />
          <span>连接已断开，正在重连...</span>
        </div>
      )}
      {status === 'error' && (
        <div className="connection-banner error" role="alert">
          <WifiOff size={14} />
          <span>连接异常，请检查网络后刷新页面</span>
        </div>
      )}
      <div className="input-container">
        {/* 已引用文件列表 */}
        {mentionedFiles.length > 0 && (
          <div className="mentioned-files-bar">
            {mentionedFiles.map((file, i) => (
              <span key={i} className="mentioned-file-tag">
                <FileCode size={11} />
                {file.name}
                <button onClick={() => removeMention(file.path)}>
                  <XIcon size={10} />
                </button>
              </span>
            ))}
          </div>
        )}
        {/* 已上传文件列表 */}
        {uploadedFiles.length > 0 && (
          <div className="uploaded-files-bar">
            {uploadedFiles.map((file, i) => (
              <span key={i} className="uploaded-file-tag">
                {file.filename}
                <button onClick={() => setUploadedFiles(prev => prev.filter((_, idx) => idx !== i))}>
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        <div className="input-wrapper">
          <button
            className="upload-btn"
            onClick={() => setShowUpload(true)}
            disabled={busy}
            title="上传文件"
          >
            <Paperclip size={18} />
          </button>
          <div className="input-box">
            <textarea
              ref={textareaRef}
              placeholder='输入消息... (Enter 发送 · Shift+Enter 换行 · @ 引用文件)'
              rows={1}
              disabled={busy}
              onInput={() => { handleInputChange() }}
              onKeyDown={handleKeyDown}
            />
            {/* @文件引用弹窗 */}
            {mentionQuery !== null && mentionResults.length > 0 && (
              <div className="mention-popup">
                {mentionResults.map((file, i) => (
                  <div
                    key={file.path}
                    className={`mention-item ${i === mentionIndex ? 'active' : ''}`}
                    onMouseEnter={() => setMentionIndex(i)}
                    onClick={() => selectMention(file)}
                  >
                    <FileCode size={12} />
                    <span>{file.name}</span>
                  </div>
                ))}
              </div>
            )}
            {/* /快捷命令弹窗 */}
            {slashQuery !== null && slashResults.length > 0 && (
              <div className="mention-popup slash-popup">
                {slashResults.map((cmd, i) => (
                  <div
                    key={cmd.name}
                    className={`mention-item ${i === slashIndex ? 'active' : ''}`}
                    onMouseEnter={() => setSlashIndex(i)}
                    onClick={() => executeSlashCommand(cmd)}
                  >
                    <Terminal size={12} />
                    <span className="slash-cmd-name">{cmd.label}</span>
                    <span className="slash-cmd-desc">{cmd.description}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
          <button
            className={`btn btn-primary${busy ? ' btn-stop-mode' : ''}`}
            style={{ minHeight: 42 }}
            disabled={!busy && !connected}
            onClick={handleSend}
          >
            {busy ? <Square size={14} /> : <SendHorizontal size={14} />}
            <span>{busy ? '停止' : '发送'}</span>
          </button>
        </div>
      </div>

      {showUpload && (
        <FileUpload
          onUploadComplete={handleFilesUploaded}
          onClose={() => setShowUpload(false)}
        />
      )}
    </div>
  )
}
