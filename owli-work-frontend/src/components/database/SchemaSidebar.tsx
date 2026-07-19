/**
 * 数据库结构浏览侧栏
 *
 * 类似 Navicat 左侧树：
 * - 树形结构：Tables 分组 → 表名 → 字段列表
 * - 展开/折叠
 * - 字段信息：名称 + 类型 + PK 标记 + 可空标记
 * - 点击表名生成 SELECT 查询
 * - 搜索框过滤表名
 * - 刷新按钮
 */
import { useState, useMemo, useCallback } from 'react'
import { ChevronRight, ChevronDown, Table2, Key, RefreshCw, Search, Columns3, Plus } from 'lucide-react'
import { useDatabaseStore } from '@/stores/databaseStore'
import type { TableInfo, ColumnInfo } from '@/stores/databaseStore'

interface SchemaSidebarProps {
  tables: TableInfo[]
  columns: Record<string, ColumnInfo[]>
  onTableClick: (table: string) => void
  onRefresh: () => void
  onLoadColumns: (table: string) => void
}

export function SchemaSidebar({ tables, columns, onTableClick, onRefresh, onLoadColumns }: SchemaSidebarProps) {
  const readOnly = useDatabaseStore((s) => s.readOnly)
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set())
  const [searchQuery, setSearchQuery] = useState('')

  const filteredTables = useMemo(() => {
    if (!searchQuery.trim()) return tables
    const q = searchQuery.toLowerCase()
    return tables.filter(t => t.name.toLowerCase().includes(q))
  }, [tables, searchQuery])

  const toggleTable = useCallback((tableName: string) => {
    setExpandedTables(prev => {
      const next = new Set(prev)
      if (next.has(tableName)) {
        next.delete(tableName)
      } else {
        next.add(tableName)
        // 加载列信息（如果还没缓存）
        if (!columns[tableName]) {
          onLoadColumns(tableName)
        }
      }
      return next
    })
  }, [columns, onLoadColumns])

  return (
    <div className="db-schema-sidebar">
      {/* 头部 */}
      <div className="db-schema-header">
        <span className="db-schema-title">
          <Columns3 size={14} />
          <span>数据库结构</span>
        </span>
        <div className="db-schema-header-actions">
          {!readOnly && (
            <button
              className="db-schema-new-table"
              onClick={() => useDatabaseStore.setState({ showTableDesigner: true })}
              title="新建表"
            >
              <Plus size={12} />
            </button>
          )}
          <button
            className="db-schema-refresh"
            onClick={onRefresh}
            title="刷新"
          >
            <RefreshCw size={12} />
          </button>
        </div>
      </div>

      {/* 搜索框 */}
      <div className="db-schema-search">
        <Search size={12} />
        <input
          type="text"
          value={searchQuery}
          onChange={e => setSearchQuery(e.target.value)}
          placeholder="搜索表名..."
          className="db-schema-search-input"
        />
      </div>

      {/* 表列表 */}
      <div className="db-schema-tree">
        {filteredTables.length === 0 ? (
          <div className="db-schema-empty">
            {searchQuery ? '未找到匹配的表' : '暂无表信息'}
          </div>
        ) : (
          filteredTables.map(table => (
            <div key={table.name} className="db-schema-table-group">
              {/* 表名行 */}
              <div
                className="db-schema-table"
                onClick={() => toggleTable(table.name)}
              >
                {expandedTables.has(table.name) ? (
                  <ChevronDown size={12} className="db-schema-chevron" />
                ) : (
                  <ChevronRight size={12} className="db-schema-chevron" />
                )}
                <Table2 size={12} className="db-schema-table-icon" />
                <span
                  className="db-schema-table-name"
                  onClick={(e) => {
                    e.stopPropagation()
                    onTableClick(table.name)
                  }}
                  title={`点击查询 ${table.name}`}
                >
                  {table.name}
                </span>
                {table.type === 'view' && (
                  <span className="db-schema-badge view">V</span>
                )}
              </div>

              {/* 字段列表 */}
              {expandedTables.has(table.name) && (
                <div className="db-schema-columns">
                  {columns[table.name] === undefined ? (
                    <div className="db-schema-column-loading">加载中...</div>
                  ) : columns[table.name]?.length === 0 ? (
                    <div className="db-schema-column-loading">无字段信息</div>
                  ) : (
                    columns[table.name]?.map(col => (
                      <div key={col.name} className="db-schema-column">
                        {col.primary_key && (
                          <Key size={10} className="db-schema-pk-icon" />
                        )}
                        <span className="db-schema-column-name">{col.name}</span>
                        <span className="db-schema-column-type">{col.type}</span>
                        {!col.nullable && (
                          <span className="db-schema-badge not-null">NN</span>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  )
}
