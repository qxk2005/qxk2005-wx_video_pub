import { useEffect, useState } from 'react'
import { RefreshCw, CheckCircle2, AlertCircle, Loader2, Clock, Copy, ChevronDown, ChevronUp } from 'lucide-react'
import { api } from '../api'
import type { Task } from '../types'

interface Props {
  onNotify: (msg: string, type?: 'success' | 'error') => void
}

export function TasksPage({ onNotify }: Props) {
  const [tasks, setTasks] = useState<Task[]>([])
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [loading, setLoading] = useState(false)

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const res = await api.listTasks()
      setTasks(res.items || [])
    } catch (e: any) {
      if (!silent) onNotify(e.message || '获取任务列表失败', 'error')
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      load(true)
    }, 2500)
    return () => clearInterval(timer)
  }, [])

  const copyText = (text: string) => {
    navigator.clipboard.writeText(text).then(() => onNotify('已复制到剪贴板'))
  }

  const renderStatus = (status: Task['status']) => {
    switch (status) {
      case 'succeeded':
        return (
          <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-700">
            <CheckCircle2 className="h-3.5 w-3.5" /> 成功
          </span>
        )
      case 'failed':
        return (
          <span className="inline-flex items-center gap-1 rounded-lg bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-700">
            <AlertCircle className="h-3.5 w-3.5" /> 失败
          </span>
        )
      case 'running':
        return (
          <span className="inline-flex items-center gap-1 rounded-lg bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> 执行中
          </span>
        )
      default:
        return (
          <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">
            <Clock className="h-3.5 w-3.5" /> 排队中
          </span>
        )
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="text-sm text-slate-500">每 2.5 秒自动刷新任务状态</div>
        <button
          onClick={() => load(false)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      {tasks.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          暂无发布任务记录
        </div>
      ) : (
        <div className="space-y-3">
          {tasks.map((t) => {
            const isOpen = !!expanded[t.id]
            const title =
              (t.payload?.title as string) ||
              (t.payload?.short_title as string) ||
              (t.payload?.description as string) ||
              `任务 #${t.id}`
            return (
              <div key={t.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    {renderStatus(t.status)}
                    <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                      {t.media_type === 'video' ? '视频' : '图文'}
                    </span>
                    <span className="rounded-lg bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">
                      {t.source === 'mcp' ? 'MCP' : 'WebUI'}
                    </span>
                    <span className="text-sm font-medium text-slate-900 truncate max-w-md">{title}</span>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-slate-400">
                    <span>{t.stage}</span>
                    <span>{t.created_at}</span>
                    <button
                      onClick={() => setExpanded((prev) => ({ ...prev, [t.id]: !prev[t.id] }))}
                      className="inline-flex items-center gap-1 text-slate-600 hover:text-slate-900"
                    >
                      日志 {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                {/* 进度条 */}
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full transition-all duration-300 ${
                      t.status === 'failed'
                        ? 'bg-rose-500'
                        : t.status === 'succeeded'
                          ? 'bg-emerald-500'
                          : 'bg-blue-500'
                    }`}
                    style={{ width: `${Math.max(5, t.progress)}%` }}
                  />
                </div>

                {t.result?.shortUrl && (
                  <div className="flex items-center gap-2 rounded-xl bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                    <span>作品短链：</span>
                    <a href={t.result.shortUrl} target="_blank" rel="noreferrer" className="underline font-medium">
                      {t.result.shortUrl}
                    </a>
                    <button onClick={() => copyText(t.result!.shortUrl!)} className="ml-auto hover:text-emerald-950">
                      <Copy className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                {t.error && (
                  <div className="rounded-xl bg-rose-50 px-3 py-2 text-xs text-rose-700 break-all">
                    错误：{t.error}
                  </div>
                )}

                {isOpen && (
                  <div className="rounded-xl bg-slate-900 p-3 text-xs font-mono text-slate-200 max-h-56 overflow-y-auto space-y-1">
                    {t.logs.map((log, i) => (
                      <div key={i} className={log.level === 'ERROR' ? 'text-rose-400' : 'text-slate-200'}>
                        <span className="text-slate-500">[{log.ts}]</span> {log.message}
                      </div>
                    ))}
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
