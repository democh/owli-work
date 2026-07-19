/**
 * 交付文件列表容器
 *
 * 将同一 assistant turn 中连续的 file blocks 聚合为带标题栏的列表容器。
 * 每个文件作为行项复用 FileCard 组件渲染（含预览/下载能力）。
 */
import { Package } from 'lucide-react'
import type { FileBlockData } from '@/lib/types'
import { FileCard } from './FileCard'

interface FileDeliverListProps {
  files: FileBlockData[]
}

export function FileDeliverList({ files }: FileDeliverListProps) {
  if (files.length === 0) return null

  return (
    <div className="file-deliver-list">
      <div className="file-deliver-header">
        <Package size={14} />
        <span>交付文件 ({files.length})</span>
      </div>
      <div className="file-deliver-items">
        {files.map((f, i) => (
          <FileCard
            key={`file-${i}`}
            filename={f.filename ?? ''}
            path={f.path ?? ''}
            size={f.size ?? 0}
            description={f.description}
          />
        ))}
      </div>
    </div>
  )
}
