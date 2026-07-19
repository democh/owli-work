/**
 * 代码块组件：语法高亮 + 复制按钮 + 远程执行。
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { Loader2, Play, Check, Copy, X, CheckCircle2, XCircle } from 'lucide-react'
import { hljs, API_BASE } from './shared'

// 可执行语言映射（highlight.js 语言名 -> 后端语言名）
const RUNNABLE_LANGS: Record<string, string> = {
  python: 'python', py: 'python',
  javascript: 'javascript', js: 'javascript',
  typescript: 'typescript', ts: 'typescript',
  go: 'go',
  rust: 'rust', rs: 'rust',
  java: 'java',
  c: 'c', cpp: 'cpp', 'c++': 'cpp', cxx: 'cpp',
  csharp: 'csharp', 'c#': 'csharp', cs: 'csharp',
  bash: 'bash', sh: 'bash', shell: 'bash', zsh: 'bash',
  ruby: 'ruby', rb: 'ruby',
  php: 'php',
  swift: 'swift',
  kotlin: 'kotlin', kt: 'kotlin',
  lua: 'lua',
  dart: 'dart',
  scala: 'scala',
  groovy: 'groovy',
  powershell: 'powershell', ps1: 'powershell', pwsh: 'powershell',
  sql: 'sql',
}

// 缓存可用运行时
let _cachedRuntimes: string[] | null = null
async function fetchRuntimes(): Promise<string[]> {
  if (_cachedRuntimes) return _cachedRuntimes
  try {
    const resp = await fetch(`${API_BASE}/api/runtimes`)
    const json = await resp.json()
    _cachedRuntimes = (json.runtimes || []).map((r: { language: string }) => r.language)
    return _cachedRuntimes!
  } catch {
    return []
  }
}

interface RunResult {
  success: boolean
  stdout: string
  stderr: string
  exit_code: number
  error: string
}

export function CodeBlock({
  language,
  code,
}: {
  language: string
  code: string
}) {
  const [copied, setCopied] = useState(false)
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState<RunResult | null>(null)
  const [canRun, setCanRun] = useState(false)
  const codeRef = useRef<HTMLElement>(null)

  // 检测是否可执行
  useEffect(() => {
    const backendLang = RUNNABLE_LANGS[language?.toLowerCase() ?? '']
    if (!backendLang) { setCanRun(false); return }
    fetchRuntimes().then((runtimes) => {
      setCanRun(runtimes.includes(backendLang))
    })
  }, [language])

  // 高亮
  useEffect(() => {
    if (codeRef.current && language && hljs.getLanguage(language)) {
      try {
        hljs.highlightElement(codeRef.current)
      } catch {
        // 高亮失败时保留原始文本
      }
    }
  }, [code, language])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      const ta = document.createElement('textarea')
      ta.value = code
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }, [code])

  const handleRun = useCallback(async () => {
    const backendLang = RUNNABLE_LANGS[language?.toLowerCase() ?? '']
    if (!backendLang) return
    setRunning(true)
    setResult(null)
    try {
      const resp = await fetch(`${API_BASE}/api/run-code`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ language: backendLang, code }),
      })
      const json = await resp.json() as RunResult
      setResult(json)
    } catch (e) {
      setResult({ success: false, stdout: '', stderr: '', exit_code: -1, error: String(e) })
    } finally {
      setRunning(false)
    }
  }, [language, code])

  const langClass = language ? `language-${language}` : ''

  return (
    <div className="code-block-wrapper">
      <div className="code-block-header">
        {language && <span className="code-block-lang">{language}</span>}
        <div className="code-block-actions">
          {canRun && (
            <button
              className={`code-block-run${running ? ' running' : ''}`}
              onClick={handleRun}
              disabled={running}
              title="执行代码"
            >
              {running ? (
                <>
                  <Loader2 size={14} className="spin" />
                  <span>执行中</span>
                </>
              ) : (
                <>
                  <Play size={14} />
                  <span>运行</span>
                </>
              )}
            </button>
          )}
          <button
            className="code-block-copy"
            onClick={handleCopy}
            title={copied ? '已复制' : '复制代码'}
          >
            {copied ? (
              <>
                <Check size={14} />
                <span>已复制</span>
              </>
            ) : (
              <>
                <Copy size={14} />
                <span>复制</span>
              </>
            )}
          </button>
        </div>
      </div>
      <pre>
        <code ref={codeRef} className={langClass}>
          {code}
        </code>
      </pre>
      {result && (
        <div className={`code-run-result${result.success ? '' : ' error'}`}>
          <div className="code-run-result-header">
            <span className={`code-run-status${result.success ? ' success' : ' fail'}`}>
              {result.success ? <><CheckCircle2 size={14} /> 执行成功</> : <><XCircle size={14} /> 退出码: {result.exit_code}</>}
            </span>
            <button className="code-run-result-close" onClick={() => setResult(null)}><X size={14} /></button>
          </div>
          {result.error && <div className="code-run-error">{result.error}</div>}
          {result.stdout && <pre className="code-run-stdout">{result.stdout}</pre>}
          {result.stderr && <pre className="code-run-stderr">{result.stderr}</pre>}
        </div>
      )}
    </div>
  )
}
