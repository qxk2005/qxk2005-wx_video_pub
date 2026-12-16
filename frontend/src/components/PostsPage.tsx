import { useEffect, useState } from 'react'
import { Link2, RefreshCw, Eye, Heart, MessageCircle, Share2, ChevronLeft, ChevronRight } from 'lucide-react'
import { api } from '../api'
import type { PostItem } from '../types'

interface Props {
  selectedAccountId: string
  onNotify: (msg: string, type?: 'success' | 'error') => void
}

export function PostsPage({ selectedAccountId, onNotify }: Props) {
  const [items, setItems] = useState<PostItem[]>([])
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [shortLinks, setShortLinks] = useState<Record<string, string>>({})

  const load = async (targetPage = page) => {
    setLoading(true)
    setError('')
    try {
      const res = await api.listPosts({
        account_id: selectedAccountId || undefined,
        current_page: targetPage,
        page_size: 10,
      })
      setItems(res.items || [])
      setTotal(res.total_count || 0)
    } catch (e: any) {
      setError(e.message || '拉取作品列表失败')
      setItems([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load(page)
  }, [selectedAccountId, page])

  const handleVisibleChange = async (post: PostItem, visibleType: 1 | 2 | 3) => {
    try {
      const res = await api.updatePostVisible({
        account_id: selectedAccountId || undefined,
        export_id: post.export_id,
        visible_type: visibleType,
      })
      onNotify(`已更新可见范围为：${res.visible_name}`)
      setItems((prev) =>
        prev.map((p) =>
          p.export_id === post.export_id
            ? { ...p, visible_type: visibleType, visible_name: res.visible_name }
            : p,
        ),
      )
    } catch (e: any) {
      onNotify(e.message || '修改可见范围失败', 'error')
    }
  }

  const handleGetShortLink = async (post: PostItem) => {
    try {
      const res = await api.getPostShortLink({
        account_id: selectedAccountId || undefined,
        export_id: post.export_id,
        nonce_id: post.nonce_id,
      })
      setShortLinks((prev) => ({ ...prev, [post.export_id]: res.short_url }))
      await navigator.clipboard.writeText(res.short_url).catch(() => {})
      onNotify(`已获取并复制短链：${res.short_url}`)
    } catch (e: any) {
      onNotify(e.message || '获取短链失败', 'error')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="text-sm text-slate-600">共 {total} 条作品（第 {page} 页）</div>
        <button
          onClick={() => load(page)}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          刷新作品
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>
      )}

      {!loading && items.length === 0 && !error ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          暂无作品，请确认已登录视频号账号
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((post) => (
            <div
              key={post.export_id}
              className="flex flex-col sm:flex-row gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              {post.cover_url ? (
                <img
                  src={post.cover_url}
                  alt="cover"
                  className="h-28 w-24 rounded-xl object-cover bg-slate-100 shrink-0"
                />
              ) : (
                <div className="h-28 w-24 rounded-xl bg-slate-100 shrink-0" />
              )}

              <div className="flex-1 min-w-0 space-y-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900 truncate">
                    {post.title || post.description || '（无标题）'}
                  </h3>
                  {post.description && post.title && (
                    <p className="text-xs text-slate-500 line-clamp-2 mt-0.5">{post.description}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500">
                  <span className="inline-flex items-center gap-1">
                    <Eye className="h-3.5 w-3.5" /> {post.read_count}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Heart className="h-3.5 w-3.5" /> {post.like_count}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <MessageCircle className="h-3.5 w-3.5" /> {post.comment_count}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Share2 className="h-3.5 w-3.5" /> {post.forward_count}
                  </span>
                  {post.create_time && (
                    <span>{new Date(post.create_time * 1000).toLocaleString()}</span>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <select
                    value={post.visible_type ?? 1}
                    onChange={(e) => handleVisibleChange(post, Number(e.target.value) as 1 | 2 | 3)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 focus:border-emerald-500 focus:outline-none"
                  >
                    <option value={1}>公开可见</option>
                    <option value={2}>仅粉丝可见</option>
                    <option value={3}>仅自己可见</option>
                  </select>

                  <button
                    onClick={() => handleGetShortLink(post)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                  >
                    <Link2 className="h-3.5 w-3.5" />
                    获取短链
                  </button>

                  {shortLinks[post.export_id] && (
                    <a
                      href={shortLinks[post.export_id]}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-emerald-600 underline truncate max-w-xs"
                    >
                      {shortLinks[post.export_id]}
                    </a>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        <button
          disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 disabled:opacity-40"
        >
          <ChevronLeft className="h-4 w-4" /> 上一页
        </button>
        <button
          disabled={items.length < 10}
          onClick={() => setPage((p) => p + 1)}
          className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700 disabled:opacity-40"
        >
          下一页 <ChevronRight className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}
