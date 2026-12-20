import { useEffect, useState } from 'react'
import {
  RefreshCw,
  Trash2,
  CheckCircle2,
  AlertCircle,
  Loader2,
  ChevronDown,
  ChevronUp,
  Copy,
  Terminal,
  Globe,
  ExternalLink,
  Pause,
  Play,
} from 'lucide-react'
import { api } from '../api'
import type { McpCall, McpCallStats } from '../types'

interface Props {
  onNotify: (msg: string, type?: 'success' | 'error') => void
  onGoDrafts: () => void
  onGoTasks: () => void
}

const TOOL_LABELS: Record<string, string> = {
  list_accounts: '查询账号列表',
  check_account_status: '校验账号登录态',
  start_login_qr: '发起纯HTTP扫码登录',
  start_fast_login: 'Mac微信免扫码一键登录',
  check_login_status: '查询登录状态',
  cancel_login_qr: '取消登录会话',
  publish_video: '发布视频',
  publish_images: '发布图文',
  create_draft: '创建草稿',
  list_drafts: '查询草稿箱',
  publish_draft: '发布草稿',
  delete_draft: '删除草稿',
  list_posts: '查询已发作品',
  update_post_visibility: '修改作品可见范围',
  get_post_short_link: '获取作品短链',
  list_tasks: '查询任务列表',
  get_task_status: '查询任务进度',
  search_location: '搜索地理位置',
  search_bgm: '搜索图文配乐',
  get_declaration_options: '查询内容与原创声明选项',
}

function formatDuration(ms?: number | null): string {
  if (ms == null) return '执行中...'
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

export function McpCallsPage({ onNotify, onGoDrafts, onGoTasks }: Props) {
  const [items, setItems] = useState<McpCall[]>([])
  const [stats, setStats] = useState<McpCallStats>({ total: 0, running: 0, succeeded: 0, failed: 0 })
  const [statusFilter, setStatusFilter] = useState<string>('')
  const [toolFilter, setToolFilter] = useState<string>('')
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [loading, setLoading] = useState(false)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const res = await api.listMcpCalls({
        status: statusFilter || undefined,
        tool_name: toolFilter || undefined,
        limit: 100,
      })
      setItems(res.items || [])
      setStats(res.stats || { total: 0, running: 0, succeeded: 0, failed: 0 })
    } catch (e: any) {
      if (!silent) onNotify(e.message || '加载 MCP 调用记录失败', 'error')
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => {
    load(false)
  }, [statusFilter, toolFilter])

  useEffect(() => {
    if (!autoRefresh) return
    const timer = setInterval(() => {
      load(true)
    }, 2000)
    return () => clearInterval(timer)
  }, [autoRefresh, statusFilter, toolFilter])

  const handleClear = async () => {
    try {
      const res = await api.clearMcpCalls()
      onNotify(`已清空 ${res.deleted} 条已完成的历史记录`)
      load(false)
    } catch (e: any) {
      onNotify(e.message || '清空失败', 'error')
    }
  }

  const copyJson = (obj: unknown, label: string) => {
    const text = typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2)
    navigator.clipboard.writeText(text).then(() => onNotify(`已复制${label}`))
  }

  return (
    <div className="space-y-5">
      {/* 统计卡片 */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500">总调用次数</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{stats.total}</div>
        </div>
        <div className="rounded-2xl border border-blue-200 bg-blue-50/50 p-4 shadow-sm">
          <div className="flex items-center gap-1.5 text-xs text-blue-700">
            {stats.running > 0 && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            正在执行
          </div>
          <div className="mt-1 text-2xl font-bold text-blue-700">{stats.running}</div>
        </div>
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50/50 p-4 shadow-sm">
          <div className="text-xs text-emerald-700">成功</div>
          <div className="mt-1 text-2xl font-bold text-emerald-700">{stats.succeeded}</div>
        </div>
        <div className="rounded-2xl border border-rose-200 bg-rose-50/50 p-4 shadow-sm">
          <div className="text-xs text-rose-700">失败</div>
          <div className="mt-1 text-2xl font-bold text-rose-700">{stats.failed}</div>
        </div>
      </div>

      {/* 筛选与控制栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
          >
            <option value="">全部状态</option>
            <option value="running">正在执行</option>
            <option value="succeeded">成功</option>
            <option value="failed">失败</option>
          </select>

          <select
            value={toolFilter}
            onChange={(e) => setToolFilter(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
          >
            <option value="">全部工具</option>
            {Object.entries(TOOL_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v} ({k})
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setAutoRefresh((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium ${
              autoRefresh
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-slate-200 bg-white text-slate-600'
            }`}
          >
            {autoRefresh ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            {autoRefresh ? '实时监控中 (2s)' : '已暂停自动刷新'}
          </button>

          <button
            onClick={() => load(false)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </button>

          <button
            onClick={handleClear}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600"
          >
            <Trash2 className="h-3.5 w-3.5" />
            清空已完成
          </button>
        </div>
      </div>

      {/* 调用列表 */}
      {items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          暂无 MCP 调用记录。当 Codex 通过 stdio 或 HTTP 调用本服务任意工具时，这里会实时展示进度、入参与结果。
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => {
            const isOpen = !!expanded[item.id]
            const task = item.related_task
            const isRunning = item.status === 'running' || task?.status === 'running' || task?.status === 'queued'
            const progress = task ? task.progress : item.progress
            const stage = task && isRunning ? task.stage : item.stage

            return (
              <div
                key={item.id}
                className={`rounded-2xl border bg-white p-4 shadow-sm space-y-3 ${
                  isRunning ? 'border-blue-300 ring-1 ring-blue-100' : 'border-slate-200'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    {isRunning ? (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700">
                        <Loader2 className="h-3.5 w-3.5 animate-spin" /> 执行中
                      </span>
                    ) : item.status === 'succeeded' ? (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-700">
                        <CheckCircle2 className="h-3.5 w-3.5" /> 成功
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-700">
                        <AlertCircle className="h-3.5 w-3.5" /> 失败
                      </span>
                    )}

                    <span className="text-sm font-semibold text-slate-900">
                      {TOOL_LABELS[item.tool_name] || item.tool_name}
                    </span>
                    <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                      {item.tool_name}
                    </code>

                    <span className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
                      {item.transport === 'stdio' ? (
                        <Terminal className="h-3 w-3" />
                      ) : (
                        <Globe className="h-3 w-3" />
                      )}
                      {item.transport}
                    </span>
                  </div>

                  <div className="flex items-center gap-3 text-xs text-slate-500">
                    <span>{stage}</span>
                    <span className="font-mono">{formatDuration(item.duration_ms)}</span>
                    <span className="text-slate-400">{item.started_at}</span>
                    <button
                      onClick={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                      className="inline-flex items-center gap-1 text-slate-700 hover:text-slate-950 font-medium"
                    >
                      详情 {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                {/* 进度条（执行中或关联发布任务时始终展示） */}
                {(isRunning || task) && (
                  <div className="space-y-1">
                    <div className="flex items-center justify-between text-xs text-slate-500">
                      <span>{stage || '处理中'}</span>
                      <span>{progress}%</span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full transition-all duration-300 ${
                          item.status === 'failed' || task?.status === 'failed'
                            ? 'bg-rose-500'
                            : isRunning
                              ? 'bg-blue-500'
                              : 'bg-emerald-500'
                        }`}
                        style={{ width: `${Math.max(5, progress)}%` }}
                      />
                    </div>
                  </div>
                )}

                {/* 快捷关联提示：草稿拦截 / 发布任务短链 */}
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  {item.related_draft_id && (
                    <button
                      onClick={onGoDrafts}
                      className="inline-flex items-center gap-1 rounded-lg bg-amber-50 border border-amber-200 px-2.5 py-1 text-amber-800 hover:bg-amber-100"
                    >
                      关联草稿 #{item.related_draft_id} <ExternalLink className="h-3 w-3" />
                    </button>
                  )}
                  {item.related_task_id && (
                    <button
                      onClick={onGoTasks}
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-slate-700 hover:bg-slate-200"
                    >
                      关联任务 #{item.related_task_id} <ExternalLink className="h-3 w-3" />
                    </button>
                  )}
                  {task?.short_url && (
                    <a
                      href={task.short_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-emerald-700 underline"
                    >
                      作品短链：{task.short_url}
                    </a>
                  )}
                </div>

                {item.error && (
                  <div className="rounded-xl bg-rose-50 px-3 py-2 text-xs text-rose-700 break-all">
                    错误：{item.error}
                  </div>
                )}

                {/* 展开详情：入参、结果、关联任务实时日志 */}
                {isOpen && (
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-xs font-medium text-slate-600">调用入参 (Arguments)</span>
                        <button
                          onClick={() => copyJson(item.arguments, '入参')}
                          className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800"
                        >
                          <Copy className="h-3 w-3" /> 复制
                        </button>
                      </div>
                      <pre className="rounded-xl bg-slate-900 p-3 text-xs font-mono text-slate-100 max-h-52 overflow-auto">
                        {JSON.stringify(item.arguments, null, 2)}
                      </pre>
                    </div>

                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-xs font-medium text-slate-600">返回结果 (Result)</span>
                        {item.result != null && (
                          <button
                            onClick={() => copyJson(item.result, '返回结果')}
                            className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800"
                          >
                            <Copy className="h-3 w-3" /> 复制
                          </button>
                        )}
                      </div>
                      <pre className="rounded-xl bg-slate-900 p-3 text-xs font-mono text-slate-100 max-h-52 overflow-auto">
                        {item.result != null ? JSON.stringify(item.result, null, 2) : '（暂无返回结果）'}
                      </pre>
                    </div>

                    {task && task.logs && task.logs.length > 0 && (
                      <div className="lg:col-span-2">
                        <div className="text-xs font-medium text-slate-600 mb-1">关联发布任务实时日志</div>
                        <div className="rounded-xl bg-slate-950 p-3 text-xs font-mono text-slate-200 max-h-48 overflow-auto space-y-1">
                          {task.logs.map((log, idx) => (
                            <div key={idx} className={log.level === 'ERROR' ? 'text-rose-400' : 'text-slate-200'}>
                              <span className="text-slate-500">[{log.ts}]</span> {log.message}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
