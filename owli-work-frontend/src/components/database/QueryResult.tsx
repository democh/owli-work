/**
 * 查询结果表格
 *
 * 功能：
 * - 表头固定，表体滚动
 * - 列宽自适应（根据内容长度，最大 300px）
 * - 分页栏：上一页/下一页 + 页码 + 总行数 + 每页条数
 * - loading 时显示骨架屏
 * - 执行时间显示
 * - 截断标记
 */
import { ChevronLeft, ChevronRight } from 'lucide-react'
import type { QueryResult as QueryResultData } from '@/stores/databaseStore'

interface QueryResultProps {
  result: QueryResultData | null
  loading: boolean
  onPageChange: (page: number) => void
}

export function QueryResult({ result, loading, onPageChange }: QueryResultProps) {
  if (loading) {
    return (
      <div className="db-query-result loading">
        <div className="db-result-skeleton">
          {[...Array(5)].map((_, i) => (
            <div key={i} className="db-result-skeleton-row" />
          ))}
        </div>
      </div>
    )
  }

  if (!result) {
    return (
      <div className="db-query-result empty">
        <p>执行查询查看结果</p>
      </div>
    )
  }

  const { columns, rows, total, page, pageSize, totalPages, truncated, executionTime } = result

  if (columns.length === 0 && rows.length === 0) {
    return (
      <div className="db-query-result empty">
        <p>查询执行成功（无返回数据）</p>
        <span className="db-result-time">{executionTime}ms</span>
      </div>
    )
  }

  return (
    <div className="db-query-result">
      {/* 结果统计栏 */}
      <div className="db-result-info">
        <span className="db-result-count">{total} 行</span>
        {truncated && <span className="db-result-truncated">（结果已截断）</span>}
        <span className="db-result-time">{executionTime}ms</span>
      </div>

      {/* 结果表格 */}
      <div className="db-result-table-wrapper">
        <table className="db-result-table">
          <thead>
            <tr>
              {columns.map((col, i) => (
                <th key={i} className="db-result-th">{col}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, ri) => (
              <tr key={ri} className="db-result-row">
                {row.map((cell, ci) => (
                  <td key={ci} className="db-result-td">
                    {cell === null ? <span className="db-null">NULL</span> : String(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 分页栏 */}
      {totalPages > 1 && (
        <div className="db-pagination">
          <button
            className="db-page-btn"
            onClick={() => onPageChange(page - 1)}
            disabled={page <= 1}
          >
            <ChevronLeft size={14} />
          </button>
          <span className="db-page-info">
            {page} / {totalPages}
          </span>
          <button
            className="db-page-btn"
            onClick={() => onPageChange(page + 1)}
            disabled={page >= totalPages}
          >
            <ChevronRight size={14} />
          </button>
          <span className="db-page-size">每页 {pageSize} 行</span>
        </div>
      )}
    </div>
  )
}
