import { useEffect, useRef } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import '@xterm/xterm/css/xterm.css'

interface TerminalViewProps {
  sessionId: string
  visible: boolean
  onInput: (data: string) => void
  onResize: (cols: number, rows: number) => void
  registerOutput: (sessionId: string, handler: (data: string) => void) => () => void
}

export function TerminalView({ sessionId, visible, onInput, onResize, registerOutput }: TerminalViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const termRef = useRef<Terminal | null>(null)
  const fitRef = useRef<FitAddon | null>(null)
  const initializedRef = useRef(false)
  const bufferRef = useRef<string[]>([])

  // 稳定引用
  const onInputRef = useRef(onInput)
  onInputRef.current = onInput
  const onResizeRef = useRef(onResize)
  onResizeRef.current = onResize

  // 注册输出回调：终端未创建时缓冲，创建后直接写入
  useEffect(() => {
    const unregister = registerOutput(sessionId, (data: string) => {
      if (termRef.current) {
        termRef.current.write(data)
      } else {
        bufferRef.current.push(data)
      }
    })
    return unregister
  }, [sessionId, registerOutput])

  // ResizeObserver：容器尺寸变化时自动 fit（挂载时设置，独立于终端创建）
  useEffect(() => {
    if (!containerRef.current) return
    const ro = new ResizeObserver(() => {
      if (fitRef.current && containerRef.current?.offsetParent) {
        try {
          fitRef.current.fit()
        } catch {
          // ignore
        }
      }
    })
    ro.observe(containerRef.current)
    return () => ro.disconnect()
  }, [])

  // 懒初始化：终端首次可见时才创建 xterm.js（避免 display:none 下渲染异常）
  useEffect(() => {
    if (!visible || initializedRef.current || !containerRef.current || !sessionId) return
    initializedRef.current = true

    const term = new Terminal({
      cursorBlink: true,
      cursorStyle: 'block',
      fontSize: 14,
      fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', Menlo, Monaco, monospace",
      lineHeight: 1.2,
      theme: {
        background: '#1e1e1e',
        foreground: '#d4d4d4',
        cursor: '#d4d4d4',
        selectionBackground: '#264f78',
        black: '#000000',
        red: '#cd3131',
        green: '#0dbc79',
        yellow: '#e5e510',
        blue: '#2472c8',
        magenta: '#bc3fbc',
        cyan: '#11a8cd',
        white: '#e5e5e5',
        brightBlack: '#666666',
        brightRed: '#f14c4c',
        brightGreen: '#23d18b',
        brightYellow: '#f5f543',
        brightBlue: '#3b8eea',
        brightMagenta: '#d670d6',
        brightCyan: '#29b8db',
        brightWhite: '#ffffff',
      },
      allowTransparency: true,
      convertEol: false,
    })

    const fitAddon = new FitAddon()
    const webLinksAddon = new WebLinksAddon()

    term.loadAddon(fitAddon)
    term.loadAddon(webLinksAddon)
    term.open(containerRef.current)

    termRef.current = term
    fitRef.current = fitAddon

    // 键盘输入 -> WebSocket
    term.onData((data) => onInputRef.current(data))

    // 终端尺寸变化 -> 通知后端
    term.onResize(({ cols, rows }) => {
      onResizeRef.current(cols, rows)
    })

    // 写入缓冲的输出（在终端创建前收到的 PTY 数据）
    if (bufferRef.current.length > 0) {
      for (const data of bufferRef.current) {
        term.write(data)
      }
      bufferRef.current = []
    }

    // 首次 fit + 同步初始尺寸
    requestAnimationFrame(() => {
      try {
        fitAddon.fit()
      } catch {
        // ignore
      }
      onResizeRef.current(term.cols, term.rows)
      term.focus()
    })
  }, [visible, sessionId])

  // 切换 Tab 时重新 fit + refresh + focus
  useEffect(() => {
    if (visible && initializedRef.current && fitRef.current) {
      const timer = setTimeout(() => {
        try {
          fitRef.current?.fit()
          if (termRef.current) {
            onResizeRef.current(termRef.current.cols, termRef.current.rows)
            termRef.current.refresh(0, termRef.current.rows - 1)
            termRef.current.focus()
          }
        } catch {
          // ignore
        }
      }, 50)
      return () => clearTimeout(timer)
    }
  }, [visible])

  // 组件卸载或切换 session 时清理旧终端
  useEffect(() => {
    return () => {
      termRef.current?.dispose()
      termRef.current = null
      fitRef.current = null
      initializedRef.current = false
    }
  }, [sessionId])

  if (!sessionId) return null

  return (
    <div className="ssh-terminal-container" ref={containerRef} />
  )
}
