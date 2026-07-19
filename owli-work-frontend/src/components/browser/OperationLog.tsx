import type { RecordedOperation } from '@/stores/browserStore'

interface OperationLogProps {
  operations: RecordedOperation[]
}

const ACTION_LABELS: Record<string, string> = {
  navigate: '导航',
  click: '点击',
  fill: '输入',
  press_key: '按键',
  scroll: '滚动',
  screenshot: '截图',
  click_coordinates: '坐标点击',
}

export function OperationLog({ operations }: OperationLogProps) {
  if (operations.length === 0) {
    return (
      <div className="operation-log-empty">
        <p>暂无操作记录</p>
        <p className="text-sm opacity-60">浏览器操作将在此实时显示</p>
      </div>
    )
  }

  return (
    <div className="operation-log">
      {operations.map((op, i) => (
        <div key={`${op.timestamp}-${i}`} className="operation-log-item">
          <div className="operation-log-index">{i + 1}</div>
          <div className="operation-log-body">
            <span className="operation-log-action">
              {ACTION_LABELS[op.action] || op.action}
            </span>
            {op.detail && (
              <span className="operation-log-detail">{op.detail}</span>
            )}
          </div>
          <div className="operation-log-time">
            {new Date(op.timestamp).toLocaleTimeString('zh-CN', {
              hour: '2-digit',
              minute: '2-digit',
              second: '2-digit',
            })}
          </div>
        </div>
      ))}
    </div>
  )
}
