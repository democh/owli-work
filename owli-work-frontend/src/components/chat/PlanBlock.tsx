import { useState } from 'react'
import { Map, Circle, Loader2, CheckCircle2, Shuffle, ChevronRight } from 'lucide-react'

export type PlanStepStatus = 'pending' | 'active' | 'done' | 'replan'

interface PlanBlockProps {
  steps: string[]
  stepStatuses?: PlanStepStatus[]
  stepResults?: string[]     // 每步结果摘要
}

const statusIcon: Record<PlanStepStatus, React.ReactNode> = {
  active: <Loader2 size={14} style={{ color: 'hsl(210 100% 45%)' }} className="animate-spin" />,
  done: <CheckCircle2 size={14} style={{ color: 'hsl(var(--success))' }} />,
  replan: <Shuffle size={14} style={{ color: 'hsl(38 92% 50%)' }} />,
  pending: <Circle size={14} style={{ color: 'hsl(var(--muted-foreground))' }} />,
}

export function PlanBlock({ steps, stepStatuses, stepResults }: PlanBlockProps) {
  const [expanded, setExpanded] = useState(true)
  const [expandedStep, setExpandedStep] = useState<number | null>(null)
  const statuses = stepStatuses || steps.map((_, i) => i === 0 ? 'active' as const : 'pending' as const)

  return (
    <div className={`plan-block${expanded ? ' expanded' : ''}`}>
      <div className="plan-block-header" onClick={() => setExpanded(!expanded)}>
        <span className="plan-icon"><Map size={16} /></span>
        <span>执行计划 ({steps.length} 步)</span>
        <span className="plan-chevron"><ChevronRight size={12} /></span>
      </div>
      <div className="plan-block-body">
        {steps.map((s, i) => {
          const result = stepResults?.[i]
          const hasResult = result && result.length > 0
          const isStepExpanded = expandedStep === i
          return (
            <div key={i}>
              <div
                className="plan-step"
                onClick={() => hasResult && setExpandedStep(isStepExpanded ? null : i)}
                style={{ cursor: hasResult ? 'pointer' : 'default' }}
              >
                <span className="plan-step-icon">{statusIcon[statuses[i] || 'pending']}</span>
                <span className="plan-step-text">{s}</span>
              </div>
              {isStepExpanded && hasResult && (
                <div className="plan-step-result">{result}</div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
