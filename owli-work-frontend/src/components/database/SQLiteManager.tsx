/**
 * SQLite 数据库管理器
 *
 * 功能：
 * - 列表展示 workspace/databases/ 下所有 .db 文件
 * - 新建数据库（输入名称 -> 创建 + 自动连接）
 * - 连接已有数据库
 * - 删除数据库
 * - 刷新列表
 */
import { useState, useEffect, useCallback } from 'react'
import { Database, Plus, Trash2, RefreshCw, HardDrive, Loader2 } from 'lucide-react'
import { useDatabaseStore } from '@/stores/databaseStore'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatDate(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) +
      ' ' + d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } catch {
    return ''
  }
}

export function SQLiteManager() {
  const sqliteDatabases = useDatabaseStore((s) => s.sqliteDatabases)
  const sqliteLoading = useDatabaseStore((s) => s.sqliteLoading)
  const loading = useDatabaseStore((s) => s.loading)
  const listSqliteDatabases = useDatabaseStore((s) => s.listSqliteDatabases)
  const createSqliteDatabase = useDatabaseStore((s) => s.createSqliteDatabase)
  const deleteSqliteDatabase = useDatabaseStore((s) => s.deleteSqliteDatabase)
  const connect = useDatabaseStore((s) => s.connect)
  const [showCreateInput, setShowCreateInput] = useState(false)
  const [newDbName, setNewDbName] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null)

  useEffect(() => {
    listSqliteDatabases()
  }, [listSqliteDatabases])

  const handleCreate = useCallback(async () => {
    const name = newDbName.trim()
    if (!name) return
    const path = await createSqliteDatabase(name)
    if (path) {
      setNewDbName('')
      setShowCreateInput(false)
    }
  }, [newDbName, createSqliteDatabase])

  const handleConnect = useCallback(async (path: string) => {
    await connect({
      dbType: 'sqlite',
      host: '',
      port: 0,
      username: '',
      password: '',
      database: path,
    })
  }, [connect])

  const handleDelete = useCallback((name: string) => {
    setDeleteTarget(name)
  }, [])

  const confirmDelete = useCallback(async () => {
    if (deleteTarget) {
      await deleteSqliteDatabase(deleteTarget)
    }
    setDeleteTarget(null)
  }, [deleteTarget, deleteSqliteDatabase])

  return (
    <div className="sqlite-manager">
      <div className="sqlite-manager-header">
        <span className="sqlite-manager-title">
          <HardDrive size={14} />
          <span>SQLite 数据库</span>
        </span>
        <div className="sqlite-manager-actions">
          <button
            className="sqlite-manager-btn"
            onClick={() => listSqliteDatabases()}
            title="刷新"
            disabled={sqliteLoading}
          >
            <RefreshCw size={12} className={sqliteLoading ? 'spin' : ''} />
          </button>
          <button
            className="sqlite-manager-btn primary"
            onClick={() => setShowCreateInput(!showCreateInput)}
            title="新建数据库"
          >
            <Plus size={12} />
            <span>新建</span>
          </button>
        </div>
      </div>

      {showCreateInput && (
        <div className="sqlite-create-input">
          <input
            type="text"
            value={newDbName}
            onChange={(e) => setNewDbName(e.target.value)}
            placeholder="数据库名称（如 mydata）"
            className="sqlite-create-name-input"
            autoFocus
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleCreate()
              if (e.key === 'Escape') { setShowCreateInput(false); setNewDbName('') }
            }}
          />
          <button
            className="sqlite-create-confirm"
            onClick={handleCreate}
            disabled={loading || !newDbName.trim()}
          >
            {loading ? <Loader2 size={12} className="spin" /> : '创建'}
          </button>
        </div>
      )}

      <div className="sqlite-manager-list">
        {sqliteDatabases.length === 0 ? (
          <div className="sqlite-manager-empty">
            {sqliteLoading ? '加载中...' : '暂无 SQLite 数据库，点击"新建"创建'}
          </div>
        ) : (
          sqliteDatabases.map((db) => (
            <div key={db.path} className="sqlite-db-card">
              <div className="sqlite-db-card-icon">
                <Database size={16} />
              </div>
              <div className="sqlite-db-card-info">
                <div className="sqlite-db-card-name">{db.name}</div>
                <div className="sqlite-db-card-meta">
                  <span>{formatSize(db.size)}</span>
                  <span>{db.tables} 表</span>
                  <span>{formatDate(db.modified)}</span>
                </div>
              </div>
              <div className="sqlite-db-card-actions">
                <button
                  className="sqlite-db-card-btn connect"
                  onClick={() => handleConnect(db.path)}
                  title="连接"
                >
                  连接
                </button>
                <button
                  className="sqlite-db-card-btn delete"
                  onClick={() => handleDelete(db.name)}
                  title="删除"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      <ConfirmDialog
        open={!!deleteTarget}
        message={`确定删除数据库 ${deleteTarget ?? ''}？此操作不可恢复。`}
        onConfirm={confirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  )
}
