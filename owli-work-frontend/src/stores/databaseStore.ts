/**
 * 数据库状态 Store
 *
 * 管理多数据库连接、SQL 查询执行、Schema 浏览状态。
 * 替代原 useDatabase.ts，消除 columnsCacheRef/connectionsRef。
 */
import { create } from 'zustand'
import { subscribePanelEvent } from '@/hooks/usePanelBus'

// ── 类型定义 ──

export type DBType = 'mysql' | 'postgresql' | 'sqlite'

export interface DBConnection {
  id: string
  dbType: DBType
  host: string
  port: number
  username: string
  database: string
  alive: boolean
}

export interface TableInfo {
  name: string
  type: 'table' | 'view'
  comment: string
}

export interface ColumnInfo {
  name: string
  type: string
  nullable: boolean
  primary_key: boolean
  default: string
  comment: string
}

export interface QueryResult {
  columns: string[]
  rows: unknown[][]
  total: number
  page: number
  pageSize: number
  totalPages: number
  truncated: boolean
  executionTime: number
}

export interface SQLiteDBInfo {
  name: string
  path: string
  size: number
  tables: number
  modified: string
}

export interface SavedConnection {
  id: string
  name: string
  db_type: DBType
  host: string
  port: number
  username: string
  database: string
  password: string
  saved_at: string
}

export interface ColumnDef {
  name: string
  type: string
  primary_key: boolean
  autoincrement: boolean
  nullable: boolean
  default: string
  unique: boolean
}

export interface TableDetail {
  table: string
  columns: ColumnInfo[]
  indexes: Array<{ name: string; columns: string[]; unique: boolean }>
  foreign_keys: Array<{ name: string; constrained_columns: string[]; referred_table: string; referred_columns: string[] }>
  create_sql: string
}

interface DBState {
  connections: DBConnection[]
  activeConnectionId: string | null
  queryResults: Record<string, QueryResult | null>
  tablesCache: Record<string, TableInfo[]>
  columnsCache: Record<string, Record<string, ColumnInfo[]>>
  sqlEditorContent: Record<string, string>
  loading: boolean
  queryLoading: boolean
  readOnly: boolean
  error: string | null
  // SQLite 管理
  sqliteDatabases: SQLiteDBInfo[]
  sqliteLoading: boolean
  // 连接历史
  savedConnections: SavedConnection[]
  // 建表向导
  showTableDesigner: boolean
  // actions
  connect: (config: {
    dbType: DBType
    host: string
    port: number
    username: string
    password: string
    database: string
  }) => Promise<void>
  disconnect: (connectionId: string) => Promise<void>
  executeQuery: (sql: string, page?: number, pageSize?: number) => Promise<void>
  loadTables: (connectionId: string) => Promise<void>
  loadColumns: (connectionId: string, table: string, silent?: boolean) => Promise<void>
  prefetchColumns: (connectionId: string) => Promise<void>
  switchConnection: (connectionId: string) => void
  updateSQL: (connectionId: string, sql: string) => void
  toggleReadOnly: () => void
  clearError: () => void
  // SQLite 管理
  listSqliteDatabases: () => Promise<void>
  createSqliteDatabase: (name: string) => Promise<string | null>
  deleteSqliteDatabase: (name: string) => Promise<void>
  // 建表
  createTable: (tableName: string, columns: ColumnDef[]) => Promise<boolean>
  loadTableDetail: (connectionId: string, table: string) => Promise<TableDetail | null>
  toggleTableDesigner: () => void
  // 连接历史
  loadSavedConnections: () => Promise<void>
  deleteSavedConnection: (id: string) => Promise<void>
  reconnect: (savedConn: SavedConnection, password?: string) => Promise<void>
}

// ── 工具函数 ──

const API_BASE = import.meta.env.VITE_API_URL || `http://${window.location.hostname}:8000`

/** 检测 SQL 是否为 DDL 语句（CREATE/DROP/ALTER/TRUNCATE/RENAME，可能改变表结构） */
function isDDLStatement(sql: string): boolean {
  const stripped = sql.trim().replace(/^--.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '').trim()
  return /^(CREATE|DROP|ALTER|TRUNCATE|RENAME)\s/i.test(stripped)
}

// ── Store ──

export const useDatabaseStore = create<DBState>((set, get) => ({
  connections: [],
  activeConnectionId: null,
  queryResults: {},
  tablesCache: {},
  columnsCache: {},
  sqlEditorContent: {},
  loading: false,
  queryLoading: false,
  readOnly: true,
  error: null,
  sqliteDatabases: [],
  sqliteLoading: false,
  savedConnections: [],
  showTableDesigner: false,

  connect: async (config) => {
    set({ loading: true })
    try {
      const resp = await fetch(`${API_BASE}/api/db/connect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          db_type: config.dbType,
          host: config.host,
          port: config.port,
          username: config.username,
          password: config.password,
          database: config.database,
        }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      set((s) => {
        const exists = s.connections.find((c) => c.id === data.connection_id)
        if (exists) {
          return { activeConnectionId: data.connection_id, loading: false, error: null }
        }
        return {
          connections: [...s.connections, {
            id: data.connection_id,
            dbType: config.dbType,
            host: config.host,
            port: config.port,
            username: config.username,
            database: config.database,
            alive: true,
          }],
          activeConnectionId: data.connection_id,
          tablesCache: { ...s.tablesCache, [data.connection_id]: data.tables || [] },
          sqlEditorContent: { ...s.sqlEditorContent, [data.connection_id]: '' },
          queryResults: { ...s.queryResults, [data.connection_id]: null },
          loading: false,
          error: null,
        }
      })
      // 后台预取所有表字段，用户展开表时可秒显
      setTimeout(() => get().prefetchColumns(data.connection_id), 0)
    } catch (e) {
      set({ error: `连接失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
    }
  },

  disconnect: async (connectionId) => {
    try {
      await fetch(`${API_BASE}/api/db/disconnect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ connection_id: connectionId }),
      })
    } catch { /* ignore */ }
    set((s) => {
      const connections = s.connections.filter((c) => c.id !== connectionId)
      let activeId = s.activeConnectionId
      if (activeId === connectionId) {
        activeId = connections.length > 0 ? connections[connections.length - 1].id : null
      }
      const { [connectionId]: _t, ...restTables } = s.tablesCache
      const { [connectionId]: _q, ...restResults } = s.queryResults
      const { [connectionId]: _s2, ...restSql } = s.sqlEditorContent
      return {
        connections,
        activeConnectionId: activeId,
        tablesCache: restTables,
        queryResults: restResults,
        sqlEditorContent: restSql,
      }
    })
  },

  executeQuery: async (sql, page = 1, pageSize = 100) => {
    const connId = get().activeConnectionId
    if (!connId) return

    set({ queryLoading: true })
    try {
      const resp = await fetch(`${API_BASE}/api/db/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          connection_id: connId,
          sql,
          page,
          page_size: pageSize,
          read_only: get().readOnly,
        }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      set((s) => ({
        queryResults: {
          ...s.queryResults,
          [connId]: {
            columns: data.columns || [],
            rows: data.rows || [],
            total: data.total || 0,
            page: data.page || 1,
            pageSize: data.page_size || 100,
            totalPages: data.total_pages || 1,
            truncated: data.truncated || false,
            executionTime: data.execution_time || 0,
          },
        },
        queryLoading: false,
        error: null,
      }))
      // DDL 语句（CREATE/DROP/ALTER/TRUNCATE/RENAME）执行成功后刷新数据库结构
      if (isDDLStatement(sql)) {
        set((s) => ({ columnsCache: { ...s.columnsCache, [connId]: {} } }))
        get().loadTables(connId)
      }
    } catch (e) {
      set({ error: `查询失败: ${e instanceof Error ? e.message : String(e)}`, queryLoading: false })
    }
  },

  loadTables: async (connectionId) => {
    try {
      const resp = await fetch(`${API_BASE}/api/db/tables?connection_id=${encodeURIComponent(connectionId)}`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      const newTables = data.tables || []
      const newTableNames = new Set(newTables.map((t: { name: string }) => t.name))
      set((s) => {
        // 清除已不存在的表的列缓存，避免显示过时结构
        const oldCols = s.columnsCache[connectionId] || {}
        const prunedCols: Record<string, ColumnInfo[]> = {}
        for (const [name, cols] of Object.entries(oldCols)) {
          if (newTableNames.has(name)) prunedCols[name] = cols
        }
        return {
          tablesCache: { ...s.tablesCache, [connectionId]: newTables },
          columnsCache: { ...s.columnsCache, [connectionId]: prunedCols },
        }
      })
      // 表列表刷新后后台预取字段
      setTimeout(() => get().prefetchColumns(connectionId), 0)
    } catch (e) {
      set({ error: `加载表列表失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  loadColumns: async (connectionId, table, silent = false) => {
    // 用 get() 读取最新缓存，无需 ref
    if (get().columnsCache[connectionId]?.[table]) return

    try {
      const resp = await fetch(
        `${API_BASE}/api/db/columns?connection_id=${encodeURIComponent(connectionId)}&table=${encodeURIComponent(table)}`,
      )
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set((s) => ({
        columnsCache: {
          ...s.columnsCache,
          [connectionId]: {
            ...s.columnsCache[connectionId],
            [table]: data.columns || [],
          },
        },
      }))
    } catch (e) {
      if (!silent) set({ error: `加载列信息失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  prefetchColumns: async (connectionId) => {
    // 后台分批并发预取表字段，命中缓存自动跳过；批大小匹配后端连接池
    const tables = get().tablesCache[connectionId] || []
    const targets = tables.slice(0, 100)
    const BATCH = 5
    for (let i = 0; i < targets.length; i += BATCH) {
      const batch = targets.slice(i, i + BATCH)
      await Promise.all(batch.map((t) => get().loadColumns(connectionId, t.name, true)))
    }
  },

  switchConnection: (connectionId) => {
    set({ activeConnectionId: connectionId })
  },

  updateSQL: (connectionId, sql) => {
    set((s) => ({
      sqlEditorContent: { ...s.sqlEditorContent, [connectionId]: sql },
    }))
  },

  toggleReadOnly: () => {
    set((s) => ({ readOnly: !s.readOnly }))
  },

  clearError: () => {
    set({ error: null })
  },

  // ── SQLite 管理 ──

  listSqliteDatabases: async () => {
    set({ sqliteLoading: true })
    try {
      const resp = await fetch(`${API_BASE}/api/db/sqlite/list`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set({ sqliteDatabases: data.databases || [], sqliteLoading: false })
    } catch (e) {
      set({ error: `加载 SQLite 列表失败: ${e instanceof Error ? e.message : String(e)}`, sqliteLoading: false })
    }
  },

  createSqliteDatabase: async (name) => {
    set({ loading: true })
    try {
      const resp = await fetch(`${API_BASE}/api/db/sqlite/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      const data = await resp.json()
      // 自动连接新创建的数据库
      await get().connect({
        dbType: 'sqlite',
        host: '',
        port: 0,
        username: '',
        password: '',
        database: data.path,
      })
      // 刷新 SQLite 列表
      setTimeout(() => get().listSqliteDatabases(), 0)
      set({ loading: false })
      return data.path
    } catch (e) {
      set({ error: `创建数据库失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
      return null
    }
  },

  deleteSqliteDatabase: async (name) => {
    try {
      await fetch(`${API_BASE}/api/db/sqlite/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      })
      // 刷新列表
      get().listSqliteDatabases()
    } catch (e) {
      set({ error: `删除数据库失败: ${e instanceof Error ? e.message : String(e)}` })
    }
  },

  // ── 建表 ──

  createTable: async (tableName, columns) => {
    const connId = get().activeConnectionId
    if (!connId) {
      set({ error: '没有活跃的数据库连接' })
      return false
    }
    set({ loading: true })
    try {
      const resp = await fetch(`${API_BASE}/api/db/table/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          connection_id: connId,
          table_name: tableName,
          columns,
        }),
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: resp.statusText }))
        throw new Error(err.detail || `HTTP ${resp.status}`)
      }
      set({ loading: false, showTableDesigner: false })
      // 刷新表列表
      get().loadTables(connId)
      return true
    } catch (e) {
      set({ error: `建表失败: ${e instanceof Error ? e.message : String(e)}`, loading: false })
      return false
    }
  },

  loadTableDetail: async (connectionId, table) => {
    try {
      const resp = await fetch(
        `${API_BASE}/api/db/describe?connection_id=${encodeURIComponent(connectionId)}&table=${encodeURIComponent(table)}`,
      )
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      return data as TableDetail
    } catch {
      return null
    }
  },

  toggleTableDesigner: () => {
    set((s) => ({ showTableDesigner: !s.showTableDesigner }))
  },

  // ── 连接历史 ──

  loadSavedConnections: async () => {
    try {
      const resp = await fetch(`${API_BASE}/api/db/connections/list`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      set({ savedConnections: data.connections || [] })
    } catch {
      // 静默失败
    }
  },

  deleteSavedConnection: async (id) => {
    try {
      await fetch(`${API_BASE}/api/db/connections/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id }),
      })
      set((s) => ({
        savedConnections: s.savedConnections.filter((c) => c.id !== id),
      }))
    } catch {
      // ignore
    }
  },

  reconnect: async (savedConn, password) => {
    await get().connect({
      dbType: savedConn.db_type,
      host: savedConn.host,
      port: savedConn.port,
      username: savedConn.username,
      password: password || savedConn.password || '',
      database: savedConn.database,
    })
  },
}))

// ── PanelBus 订阅（模块级注册一次）──

/** 从后端刷新连接列表，并可选地切换到指定连接。 */
function refreshConnections(preferId?: string) {
  fetch(`${API_BASE}/api/db/connections`)
    .then((r) => r.json())
    .then((data) => {
      const connections: DBConnection[] = (data.connections || []).map((c: Record<string, unknown>) => ({
        id: c.connection_id as string,
        dbType: c.db_type as DBType,
        host: c.host as string,
        port: c.port as number,
        username: c.username as string,
        database: c.database as string,
        alive: c.alive as boolean,
      }))
      const activeConn = (data.connections || []).find((c: Record<string, unknown>) => c.active)
      useDatabaseStore.setState((s) => {
        const targetId =
          preferId
          ?? (activeConn as { connection_id?: string } | undefined)?.connection_id
          ?? s.activeConnectionId
        // 目标连接的表结构未缓存时后台加载，保证 Schema 侧栏同步
        if (targetId && !s.tablesCache[targetId]) {
          setTimeout(() => useDatabaseStore.getState().loadTables(targetId), 0)
        }
        return { connections, activeConnectionId: targetId ?? s.activeConnectionId }
      })
    })
    .catch(() => {})
}

subscribePanelEvent('db', (ev) => {
  const connId = ev.panelId
  if (ev.type === 'panel_open') {
    // Agent 连接了数据库：刷新连接列表并切换到该连接
    refreshConnections(connId)
    // 同时刷新连接历史
    useDatabaseStore.getState().loadSavedConnections()
    return
  }
  if (ev.type === 'panel_update' && connId) {
    const meta = ev.meta as { sql?: string; type?: string } | undefined
    // Agent 建表后刷新表列表
    if (meta?.type === 'db_table_created') {
      refreshConnections(connId)
      useDatabaseStore.getState().loadTables(connId)
      return
    }
    // Agent 执行了 SQL：切换连接、回填编辑器并执行，实现与页面视图联动
    const sql = meta?.sql
    refreshConnections(connId)
    if (sql) {
      useDatabaseStore.setState({ activeConnectionId: connId })
      useDatabaseStore.getState().updateSQL(connId, sql)
      useDatabaseStore.getState().executeQuery(sql, 1, 100)
    }
  }
})
