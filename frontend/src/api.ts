import type {
  Account,
  BgmItem,
  Draft,
  KeepAliveStatus,
  LoginSession,
  McpCall,
  McpCallStats,
  McpConfig,
  PostItem,
  Settings,
  Task,
} from './types'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      ...(options?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(options?.headers || {}),
    },
    ...options,
  })
  const text = await res.text()
  let data: any = {}
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = { detail: text }
    }
  }
  if (!res.ok) {
    throw new Error(data?.detail || data?.message || `请求失败 (${res.status})`)
  }
  return data as T
}

export const api = {
  // Accounts
  listAccounts: () => request<{ items: Account[] }>('/api/accounts'),
  createAccount: (body: { cookie: string; name?: string; is_default?: boolean }) =>
    request<{ account: Account }>('/api/accounts', { method: 'POST', body: JSON.stringify(body) }),
  updateAccount: (id: string, body: { name?: string; cookie?: string; is_default?: boolean }) =>
    request<{ account: Account }>(`/api/accounts/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteAccount: (id: string) => request<{ deleted: boolean }>(`/api/accounts/${id}`, { method: 'DELETE' }),
  checkAccount: (id: string) =>
    request<{ valid: boolean; account: Account; message: string }>(`/api/accounts/${id}/check`, {
      method: 'POST',
    }),
  startQrLogin: (params?: { account_id?: string; name?: string; is_default?: boolean; mode?: 'http' | 'fast' | 'browser' }) => {
    const qs = new URLSearchParams()
    if (params?.account_id) qs.set('account_id', params.account_id)
    if (params?.name) qs.set('name', params.name)
    if (params?.is_default) qs.set('is_default', 'true')
    if (params?.mode) qs.set('mode', params.mode)
    return request<{ session: LoginSession }>(`/api/accounts/login/start?${qs.toString()}`, {
      method: 'POST',
    })
  },
  getQrLogin: (sessionId: string) => request<{ session: LoginSession }>(`/api/accounts/login/${sessionId}`),
  cancelQrLogin: (sessionId: string) =>
    request<{ cancelled: boolean }>(`/api/accounts/login/${sessionId}/cancel`, { method: 'POST' }),
  getKeepAliveStatus: () => request<{ keepalive: KeepAliveStatus }>('/api/keepalive/status'),
  runKeepAlive: () => request<{ keepalive: KeepAliveStatus }>('/api/keepalive/run', { method: 'POST' }),

  // Upload
  uploadFile: async (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{ filename: string; original_name: string; path: string; url: string; size: number }>(
      '/api/uploads',
      { method: 'POST', body: fd },
    )
  },

  // Publish
  publishVideo: (body: Record<string, unknown>) =>
    request<{ intercepted: boolean; mode: string; task?: Task; draft?: Draft; message?: string }>(
      '/api/publish/video',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  publishImages: (body: Record<string, unknown>) =>
    request<{ intercepted: boolean; mode: string; task?: Task; draft?: Draft; message?: string }>(
      '/api/publish/images',
      { method: 'POST', body: JSON.stringify(body) },
    ),

  // Drafts
  listDrafts: (status?: string) =>
    request<{ items: Draft[] }>(`/api/drafts${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  createDraft: (body: Record<string, unknown>) =>
    request<{ draft: Draft }>('/api/drafts', { method: 'POST', body: JSON.stringify(body) }),
  deleteDraft: (id: string) => request<{ deleted: boolean }>(`/api/drafts/${id}`, { method: 'DELETE' }),
  publishDraft: (id: string) =>
    request<{ intercepted: boolean; task?: Task; draft?: Draft; message?: string }>(
      `/api/drafts/${id}/publish`,
      { method: 'POST' },
    ),
  rejectDraft: (id: string) => request<{ draft: Draft }>(`/api/drafts/${id}/reject`, { method: 'POST' }),

  // Tasks
  listTasks: () => request<{ items: Task[] }>('/api/tasks'),

  // Posts
  listPosts: (params: { account_id?: string; page_size?: number; current_page?: number }) => {
    const qs = new URLSearchParams()
    if (params.account_id) qs.set('account_id', params.account_id)
    if (params.page_size) qs.set('page_size', String(params.page_size))
    if (params.current_page) qs.set('current_page', String(params.current_page))
    return request<{
      account_id: string
      account_name: string
      total_count: number
      current_page: number
      page_size: number
      items: PostItem[]
    }>(`/api/posts?${qs.toString()}`)
  },
  updatePostVisible: (body: { account_id?: string; export_id: string; visible_type: 1 | 2 | 3 }) =>
    request<{ visible_type: number; visible_name: string }>('/api/posts/visible', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  getPostShortLink: (body: { account_id?: string; export_id: string; nonce_id: string }) =>
    request<{ short_url: string }>('/api/posts/short-link', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Tools
  searchLocations: (query: string, accountId?: string) => {
    const qs = new URLSearchParams({ query })
    if (accountId) qs.set('account_id', accountId)
    return request<{ items: Array<Record<string, any>> }>(`/api/tools/locations?${qs.toString()}`)
  },
  searchBgm: (query: string, accountId?: string) => {
    const qs = new URLSearchParams({ query })
    if (accountId) qs.set('account_id', accountId)
    return request<{ items: BgmItem[] }>(`/api/tools/bgm?${qs.toString()}`)
  },
  getDeclarations: (accountId?: string) => {
    const qs = new URLSearchParams()
    if (accountId) qs.set('account_id', accountId)
    const s = qs.toString()
    return request<{
      default_ai_generated: boolean
      content_declarations: Array<{ tag_type: number; tag_name: string; preview_name: string }>
      original_categories: Array<{ original_type: number; display_name: string; support_media_types: number[] }>
    }>(`/api/tools/declarations${s ? `?${s}` : ''}`)
  },

  // Settings & MCP
  getSettings: () => request<{ settings: Settings }>('/api/settings'),
  updateSettings: (body: Partial<Settings>) =>
    request<{ settings: Settings }>('/api/settings', { method: 'PATCH', body: JSON.stringify(body) }),
  getMcpConfig: () => request<McpConfig>('/api/mcp-config'),

  // MCP Call History & Progress
  listMcpCalls: (params?: { status?: string; tool_name?: string; limit?: number }) => {
    const qs = new URLSearchParams()
    if (params?.status) qs.set('status', params.status)
    if (params?.tool_name) qs.set('tool_name', params.tool_name)
    if (params?.limit) qs.set('limit', String(params.limit))
    const queryStr = qs.toString()
    return request<{ items: McpCall[]; stats: McpCallStats }>(
      `/api/mcp-calls${queryStr ? `?${queryStr}` : ''}`,
    )
  },
  clearMcpCalls: () => request<{ deleted: number }>('/api/mcp-calls', { method: 'DELETE' }),
}
