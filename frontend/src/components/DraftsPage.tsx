import { useEffect, useState } from 'react'
import { CheckCircle2, Trash2, XCircle, RefreshCw, Film, Image as ImageIcon, Bot, User } from 'lucide-react'
import { api } from '../api'
import type { Draft } from '../types'

interface Props {
  onNotify: (msg: string, type?: 'success' | 'error') => void
  onGoTasks: () => void
}

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  pending_approval: { label: '待人工确认', cls: 'bg-amber-100 text-amber-800' },
  draft: { label: '草稿', cls: 'bg-slate-100 text-slate-700' },
  publishing: { label: '发布中', cls: 'bg-blue-100 text-blue-700' },
  published: { label: '已发布', cls: 'bg-emerald-100 text-emerald-700' },
  failed: { label: '发布失败', cls: 'bg-rose-100 text-rose-700' },
  rejected: { label: '已驳回', cls: 'bg-slate-200 text-slate-500' },
}

export function DraftsPage({ onNotify, onGoTasks }: Props) {
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [filter, setFilter] = useState<'all' | 'pending_approval'>('all')
  const [loading, setLoading] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const res = await api.listDrafts(filter === 'pending_approval' ? 'pending_approval' : undefined)
      setDrafts(res.items || [])
    } catch (e: any) {
      onNotify(e.message || '加载草稿失败', 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [filter])

  const handlePublish = async (id: string) => {
    try {
      await api.publishDraft(id)
      onNotify('草稿已提交发布')
      onGoTasks()
    } catch (e: any) {
      onNotify(e.message || '发布草稿失败', 'error')
    }
  }

  const handleReject = async (id: string) => {
    try {
      await api.rejectDraft(id)
      onNotify('已驳回该草稿')
      load()
    } catch (e: any) {
      onNotify(e.message || '操作失败', 'error')
    }
  }

  const handleDelete = async (id: string) => {
    try {
      await api.deleteDraft(id)
      onNotify('草稿已删除')
      load()
    } catch (e: any) {
      onNotify(e.message || '删除失败', 'error')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-2">
          <button
            onClick={() => setFilter('all')}
            className={`rounded-xl px-4 py-2 text-sm font-medium ${
              filter === 'all' ? 'bg-slate-900 text-white' : 'bg-white border border-slate-200 text-slate-700'
            }`}
          >
            全部草稿
          </button>
          <button
            onClick={() => setFilter('pending_approval')}
            className={`rounded-xl px-4 py-2 text-sm font-medium ${
              filter === 'pending_approval'
                ? 'bg-amber-600 text-white'
                : 'bg-white border border-slate-200 text-slate-700'
            }`}
          >
            待人工确认 (MCP)
          </button>
        </div>
        <button
          onClick={load}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          刷新
        </button>
      </div>

      {drafts.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          暂无草稿记录
        </div>
      ) : (
        <div className="space-y-3">
          {drafts.map((d) => {
            const badge = STATUS_BADGE[d.status] || STATUS_BADGE.draft
            return (
              <div key={d.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1.5 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                        {d.media_type === 'video' ? <Film className="h-3.5 w-3.5" /> : <ImageIcon className="h-3.5 w-3.5" />}
                        {d.media_type === 'video' ? '视频' : '图文'}
                      </span>
                      <span className={`rounded-lg px-2 py-0.5 text-xs font-medium ${badge.cls}`}>{badge.label}</span>
                      <span className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">
                        {d.source === 'mcp' ? <Bot className="h-3.5 w-3.5" /> : <User className="h-3.5 w-3.5" />}
                        {d.source === 'mcp' ? 'Codex / MCP' : 'WebUI'}
                      </span>
                      {(d.declaration_tag_type === 1 || (d.declaration_tag_type == null && d.ai_generated)) && (
                        <span className="rounded-lg bg-violet-100 px-2 py-0.5 text-xs font-medium text-violet-700">
                          含AI生成内容
                        </span>
                      )}
                      {d.original && (
                        <span className="rounded-lg bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                          声明原创
                        </span>
                      )}
                      <span className="text-xs text-slate-400">#{d.id} · {d.updated_at}</span>
                    </div>
                    <h3 className="text-base font-semibold text-slate-900">
                      {d.title || d.short_title || '（无标题）'}
                    </h3>
                    {d.description && (
                      <p className="text-sm text-slate-600 whitespace-pre-wrap line-clamp-3">{d.description}</p>
                    )}
                    <div className="text-xs text-slate-500 space-y-0.5 pt-1">
                      {d.video_path && <div className="truncate">视频：{d.video_path}</div>}
                      {d.image_paths?.length > 0 && <div>图片：{d.image_paths.length} 张</div>}
                      {d.topics?.length > 0 && <div>话题：{d.topics.map((t) => `#${t}`).join(' ')}</div>}
                      {d.schedule && <div>定时：{d.schedule}</div>}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {(d.status === 'draft' || d.status === 'pending_approval' || d.status === 'failed') && (
                      <button
                        onClick={() => handlePublish(d.id)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        确认发布
                      </button>
                    )}
                    {d.status === 'pending_approval' && (
                      <button
                        onClick={() => handleReject(d.id)}
                        className="inline-flex items-center gap-1 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800 hover:bg-amber-100"
                      >
                        <XCircle className="h-4 w-4" />
                        驳回
                      </button>
                    )}
                    <button
                      onClick={() => handleDelete(d.id)}
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 className="h-4 w-4" />
                      删除
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
