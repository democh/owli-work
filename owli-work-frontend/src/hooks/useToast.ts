import { useCallback } from 'react'

let toastId = 0

interface ToastOptions {
  message: string
  type?: 'info' | 'success' | 'warning' | 'error'
  duration?: number
  /** 可选：操作按钮文案，提供时 toast 可点击联动 */
  actionLabel?: string
  /** 可选：点击操作按钮时的回调 */
  onClick?: () => void
  /** 可选：图标 SVG 字符串（内联到 toast 前方） */
  iconSvg?: string
}

/**
 * 轻量 Toast 通知系统：直接操作 DOM 注入通知节点。
 * 无需全局 state 管理，调用即显示。
 * 支持 actionLabel + onClick 实现可点击联动 toast。
 */
function showToast({ message, type = 'info', duration = 4000, actionLabel, onClick, iconSvg }: ToastOptions) {
  const container = document.getElementById('toast-container')
  if (!container) return

  const id = ++toastId
  const el = document.createElement('div')
  el.className = `toast toast-${type}${onClick ? ' toast-actionable' : ''}`
  el.setAttribute('data-toast-id', String(id))

  // 构建内部结构：[icon] [message] [action]
  if (onClick && actionLabel) {
    // 可点击 toast：结构化布局
    const contentWrap = document.createElement('div')
    contentWrap.className = 'toast-content'

    if (iconSvg) {
      const iconSpan = document.createElement('span')
      iconSpan.className = 'toast-icon'
      iconSpan.innerHTML = iconSvg
      contentWrap.appendChild(iconSpan)
    }

    const msgSpan = document.createElement('span')
    msgSpan.className = 'toast-message'
    msgSpan.textContent = message
    contentWrap.appendChild(msgSpan)

    el.appendChild(contentWrap)

    const actionBtn = document.createElement('button')
    actionBtn.className = 'toast-action-btn'
    actionBtn.textContent = actionLabel
    actionBtn.addEventListener('click', (e) => {
      e.stopPropagation()
      onClick()
      // 点击后立即关闭 toast
      el.classList.remove('toast-visible')
      setTimeout(() => el.remove(), 200)
    })
    el.appendChild(actionBtn)
  } else {
    // 简单 toast：仅文本（兼容原有用法）
    if (iconSvg) {
      const iconSpan = document.createElement('span')
      iconSpan.className = 'toast-icon'
      iconSpan.innerHTML = iconSvg
      el.appendChild(iconSpan)
    }
    const msgSpan = document.createElement('span')
    msgSpan.textContent = message
    el.appendChild(msgSpan)
  }

  container.appendChild(el)

  // 触发进入动画
  requestAnimationFrame(() => el.classList.add('toast-visible'))

  // 自动移除
  setTimeout(() => {
    el.classList.remove('toast-visible')
    el.addEventListener('transitionend', () => el.remove(), { once: true })
    // fallback: 如果 transitionend 未触发
    setTimeout(() => el.remove(), 300)
  }, duration)
}

/**
 * Toast hook：返回 toast 函数用于触发通知。
 */
export function useToast() {
  const toast = useCallback((message: string, type?: ToastOptions['type']) => {
    showToast({ message, type })
  }, [])

  return { toast }
}

export { showToast }
