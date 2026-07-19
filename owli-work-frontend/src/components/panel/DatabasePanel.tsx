/**
 * 数据库查询面板容器
 */
import { useState, useCallback, useRef } from 'react'
import { useDatabaseStore } from '@/stores/databaseStore'
import { DBConnectForm } from '../database/DBConnectForm'
import { SQLEditor } from '../database/SQLEditor'
import { QueryResult } from '../database/QueryResult'
import { SchemaSidebar } from '../database/SchemaSidebar'
import { SQLiteManager } from '../database/SQLiteManager'
import { ConnectionHistory } from '../database/ConnectionHistory'
import { TableDesigner } from '../database/TableDesigner'
import { ScrollableTabs } from '../ui/ScrollableTabs'
import { Plus, X as XIcon, Database, Lock, Unlock, RefreshCw, Table2 } from 'lucide-react'
import type { TableInfo, ColumnInfo } from '@/stores/databaseStore'

const EMPTY_TABLES: TableInfo[] = []
const EMPTY_COLUMNS: Record<string, ColumnInfo[]> = {}

function disableUserSelect() { document.body.style.userSelect = 'none'; document.body.style.cursor = 'col-resize' }
function disableUserSelectRow() { document.body.style.userSelect = 'none'; document.body.style.cursor = 'row-resize' }
function restoreUserSelect() { document.body.style.userSelect = ''; document.body.style.cursor = '' }

export function DatabasePanel() {
  const connections = useDatabaseStore((s) => s.connections)
  const activeConnectionId = useDatabaseStore((s) => s.activeConnectionId)
  const loading = useDatabaseStore((s) => s.loading)
  const queryLoading = useDatabaseStore((s) => s.queryLoading)
  const readOnly = useDatabaseStore((s) => s.readOnly)
  const error = useDatabaseStore((s) => s.error)
  const activeConnection = connections.find(c => c.id === activeConnectionId) || null
  const activeQueryResult = useDatabaseStore((s) => (activeConnectionId ? s.queryResults[activeConnectionId] : null)) ?? null
  const activeTablesRaw = useDatabaseStore((s) => (activeConnectionId ? s.tablesCache[activeConnectionId] : undefined))
  const activeTables = activeTablesRaw ?? EMPTY_TABLES
  const activeColumnsRaw = useDatabaseStore((s) => (activeConnectionId ? s.columnsCache[activeConnectionId] : undefined))
  const activeColumns = activeColumnsRaw ?? EMPTY_COLUMNS
  const activeSQL = useDatabaseStore((s) => (activeConnectionId ? s.sqlEditorContent[activeConnectionId] : undefined)) ?? ''
  const hasConnections = connections.length > 0
  const [showConnectForm, setShowConnectForm] = useState(false)
  const [sidebarWidth, setSidebarWidth] = useState(240)
  const [splitRatio, setSplitRatio] = useState(0.5)
  const containerRef = useRef<HTMLDivElement>(null)
  const splitRef = useRef<HTMLDivElement>(null)
  const showTableDesigner = useDatabaseStore((s) => s.showTableDesigner)

  const handleSidebarDrag = useCallback((e: React.MouseEvent) => {
    e.preventDefault(); const container = containerRef.current; if (!container) return
    const startX = e.clientX; const startWidth = sidebarWidth; disableUserSelect()
    const handleMove = (ev: MouseEvent) => { if (!container) return; setSidebarWidth(Math.max(150, Math.min(500, startWidth + ev.clientX - startX))) }
    const handleUp = () => { document.removeEventListener('mousemove', handleMove); document.removeEventListener('mouseup', handleUp); restoreUserSelect() }
    document.addEventListener('mousemove', handleMove); document.addEventListener('mouseup', handleUp)
  }, [sidebarWidth])

  const handleSplitDrag = useCallback((e: React.MouseEvent) => {
    e.preventDefault(); const container = splitRef.current; if (!container) return
    const startY = e.clientY; const startHeight = container.getBoundingClientRect().height * splitRatio; disableUserSelectRow()
    const handleMove = (ev: MouseEvent) => { if (!container) return; const h = container.getBoundingClientRect().height; setSplitRatio(Math.max(0.15, Math.min(0.85, (startHeight + ev.clientY - startY) / h))) }
    const handleUp = () => { document.removeEventListener('mousemove', handleMove); document.removeEventListener('mouseup', handleUp); restoreUserSelect() }
    document.addEventListener('mousemove', handleMove); document.addEventListener('mouseup', handleUp)
  }, [splitRatio])

  const handleTableClick = useCallback((tableName: string) => {
    if (activeConnectionId) useDatabaseStore.getState().updateSQL(activeConnectionId, `SELECT * FROM ${tableName} LIMIT 100;`)
  }, [activeConnectionId])

  return (
    <div className="db-panel">
      <div className="editor-tabs-bar">
        <ScrollableTabs>
          {connections.map(conn => (
            <div key={conn.id} className={`editor-tab ${conn.id === activeConnectionId ? 'active' : ''}`}
              onClick={() => useDatabaseStore.getState().switchConnection(conn.id)} title={`${conn.dbType}://${conn.host}:${conn.port}/${conn.database}`}>
              <Database size={12} /><span className="editor-tab-label">{conn.dbType}@{conn.host || 'local'}</span>
              <button className="editor-tab-close" onClick={(e) => { e.stopPropagation(); useDatabaseStore.getState().disconnect(conn.id) }} title="断开连接"><XIcon size={10} /></button>
            </div>
          ))}
        </ScrollableTabs>
        <button className="editor-tab-new" onClick={() => setShowConnectForm(true)} title="新建连接"><Plus size={14} /></button>
      </div>
      {hasConnections && activeConnection && (
        <div className="editor-toolbar">
          <span className="editor-toolbar-path" title={activeConnection.database}>{activeConnection.dbType}://{activeConnection.host}:{activeConnection.port}/{activeConnection.database}</span>
          <div className="editor-toolbar-right">
            <button className="editor-toolbar-btn" onClick={() => useDatabaseStore.getState().toggleReadOnly()} title={readOnly ? '当前只读' : '当前可写'}>
              {readOnly ? <Lock size={14} /> : <Unlock size={14} />}<span>{readOnly ? '只读' : '可写'}</span>
            </button>
            {!readOnly && (
              <button className="editor-toolbar-btn" onClick={() => useDatabaseStore.setState({ showTableDesigner: true })} title="新建表">
                <Table2 size={14} /><span>新建表</span>
              </button>
            )}
            <button className="editor-toolbar-btn" onClick={() => activeConnectionId && useDatabaseStore.getState().loadTables(activeConnectionId)} title="刷新"><RefreshCw size={14} /><span>刷新</span></button>
          </div>
        </div>
      )}
      {showConnectForm ? (
        <DBConnectForm loading={loading} error={error} onConnect={(c) => { useDatabaseStore.getState().connect(c); setShowConnectForm(false) }} onClearError={() => useDatabaseStore.getState().clearError()} onCancel={hasConnections ? () => setShowConnectForm(false) : undefined} />
      ) : hasConnections && activeConnection ? (
        <div className="db-main-content" ref={containerRef}>
          <div className="db-sidebar-wrapper" style={{ width: sidebarWidth }}>
            <SchemaSidebar tables={activeTables} columns={activeColumns}
              onTableClick={handleTableClick} onRefresh={() => activeConnectionId && useDatabaseStore.getState().loadTables(activeConnectionId)}
              onLoadColumns={(t) => activeConnectionId && useDatabaseStore.getState().loadColumns(activeConnectionId, t)} />
          </div>
          <div className="db-sidebar-drag" onMouseDown={handleSidebarDrag} />
          <div className="db-right-area">
            <div className="db-split-container" ref={splitRef}>
              <div className="db-sql-section" style={{ height: `${splitRatio * 100}%` }}>
                <SQLEditor value={activeSQL} onChange={(sql) => activeConnectionId && useDatabaseStore.getState().updateSQL(activeConnectionId, sql)}
                  onExecute={() => useDatabaseStore.getState().executeQuery(activeSQL, 1, 100)} loading={queryLoading} />
              </div>
              <div className="db-split-handle" onMouseDown={handleSplitDrag} />
              <div className="db-result-section" style={{ height: `${(1 - splitRatio) * 100}%` }}>
                <QueryResult result={activeQueryResult} loading={queryLoading} onPageChange={(p) => useDatabaseStore.getState().executeQuery(activeSQL, p, 100)} />
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="db-no-connection-view">
          <div className="db-no-connection-sidebar">
            <div className="db-no-connection-sidebar-section">
              <ConnectionHistory />
            </div>
            <div className="db-no-connection-sidebar-section">
              <SQLiteManager />
            </div>
          </div>
          <div className="db-no-connection-main">
            <DBConnectForm loading={loading} error={error} onConnect={(c) => useDatabaseStore.getState().connect(c)} onClearError={() => useDatabaseStore.getState().clearError()} />
          </div>
        </div>
      )}
      {showTableDesigner && (
        <TableDesigner onClose={() => useDatabaseStore.setState({ showTableDesigner: false })} />
      )}
      {error && hasConnections && (
        <div className="editor-panel-error"><span>{error}</span><button onClick={() => useDatabaseStore.getState().clearError()} className="editor-error-dismiss" title="关闭"><XIcon size={12} /></button></div>
      )}
    </div>
  )
}
