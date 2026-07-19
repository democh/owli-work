/**
 * 可滚动的 Tab 列表容器
 *
 * 当 Tab 过多超出容器宽度时，显示左右箭头按钮支持横向滚动。
 * 使用 useLayoutEffect 在每次渲染后检测滚动状态，
 * 配合 ResizeObserver 监听容器尺寸变化。
 *
 * 关键设计：
 * - 箭头按钮始终渲染，通过 opacity + pointer-events 控制显隐（避免布局抖动）
 * - scroll-tabs-inner 设置 overflow-x: auto 实现原生滚动
 * - Tab 元素需要 flex-shrink: 0 防止被压缩
 */
import { useState, useRef, useLayoutEffect, useCallback } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'

interface ScrollableTabsProps {
  children: React.ReactNode
  className?: string
}

export function ScrollableTabs({ children, className = '' }: ScrollableTabsProps) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [canScrollLeft, setCanScrollLeft] = useState(false)
  const [canScrollRight, setCanScrollRight] = useState(false)

  const updateScrollState = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const hasOverflow = el.scrollWidth > el.clientWidth + 1
    setCanScrollLeft(hasOverflow && el.scrollLeft > 1)
    setCanScrollRight(hasOverflow && el.scrollLeft < el.scrollWidth - el.clientWidth - 1)
  }, [])

  // 每次渲染后检测滚动状态（捕获 children 变化）
  useLayoutEffect(() => {
    updateScrollState()
  })

  // ResizeObserver 监听容器尺寸变化
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el) return

    const ro = new ResizeObserver(updateScrollState)
    ro.observe(el)
    el.addEventListener('scroll', updateScrollState, { passive: true })

    return () => {
      ro.disconnect()
      el.removeEventListener('scroll', updateScrollState)
    }
  }, [updateScrollState])

  const scroll = (direction: 'left' | 'right') => {
    const el = scrollRef.current
    if (!el) return
    const amount = el.clientWidth * 0.7
    el.scrollBy({
      left: direction === 'left' ? -amount : amount,
      behavior: 'smooth',
    })
  }

  return (
    <div className={`scrollable-tabs ${className}`}>
      <button
        className={`scroll-tabs-arrow left ${canScrollLeft ? 'visible' : ''}`}
        onClick={() => scroll('left')}
        title="向左滚动"
        tabIndex={canScrollLeft ? 0 : -1}
      >
        <ChevronLeft size={14} />
      </button>
      <div className="scroll-tabs-inner" ref={scrollRef}>
        {children}
      </div>
      <button
        className={`scroll-tabs-arrow right ${canScrollRight ? 'visible' : ''}`}
        onClick={() => scroll('right')}
        title="向右滚动"
        tabIndex={canScrollRight ? 0 : -1}
      >
        <ChevronRight size={14} />
      </button>
    </div>
  )
}
