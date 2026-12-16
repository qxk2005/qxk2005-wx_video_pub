import { useEffect, useState } from 'react'
import { Send, FileText, Video, Activity, Settings as SettingsIcon, ShieldCheck, Radio } from 'lucide-react'
import { api } from './api'
import type { Account, Settings } from './types'
import { PublishPage } from './components/PublishPage'
import { DraftsPage } from './components/DraftsPage'
import { PostsPage } from './components/PostsPage'
import { TasksPage } from './components/TasksPage'
import { McpCallsPage } from './components/McpCallsPage'
import { SettingsPage } from './components/SettingsPage'

type TabKey = 'publish' | 'drafts' | 'posts' | 'tasks' | 'mcp' | 'settings'

const NAV_ITEMS: Array<{ key: TabKey; label: string; icon: any }> = [
  { key: 'publish', label: '发布中心', icon: Send },
  { key: 'drafts', label: '草稿与审核', icon: FileText },
  { key: 'posts', label: '已发作品', icon: Video },
  { key: 'tasks', label: '发布任务', icon: Activity },
  { key: 'mcp', label: 'MCP 监控', icon: Radio },
  { key: 'settings', label: '账号与 MCP', icon: SettingsIcon },
]

export default function App() {
  const [tab, setTab] = useState<TabKey>('publish')
  const [accounts, setAccounts] = useState<Account[]>([])
  const [selectedAccountId, setSelectedAccountId] = useState<string>('')
  const [settings, setSettings] = useState<Settings>({ require_approval_for_mcp: false })
  const [runningMcpCount, setRunningMcpCount] = useState(0)
  const [toast, setToast] = useState<{ msg: string; type: 'success' | 'error' } | null>(null)

  const notify = (msg: string, type: 'success' | 'error' = 'success') => {
    setToast({ msg, type })
    setTimeout(() => {
      setToast((prev) => (prev?.msg === msg ? null : prev))
    }, 3500)
  }

  const loadAccounts = async () => {
    try {
      const res = await api.listAccounts()
      const items = res.items || []
      setAccounts(items)
      if (items.length > 0 && !items.some((a) => a.id === selectedAccountId)) {
        const def = items.find((a) => a.is_default) || items[0]
        setSelectedAccountId(def.id)
      }
    } catch {
      // ignore initial error
    }
  }

  const loadSettings = async () => {
    try {
      const res = await api.getSettings()
      setSettings(res.settings)
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    loadAccounts()
    loadSettings()
    const pollMcp = () => {
      api
        .listMcpCalls({ status: 'running', limit: 10 })
        .then((res) => setRunningMcpCount(res.stats?.running || 0))
        .catch(() => {})
    }
    pollMcp()
    const timer = setInterval(pollMcp, 3000)
    return () => clearInterval(timer)
  }, [])

  const handleUpdateSettings = async (patch: Partial<Settings>) => {
    try {
      const res = await api.updateSettings(patch)
      setSettings(res.settings)
      notify(
        res.settings.require_approval_for_mcp
          ? '已开启 MCP 安全确认模式'
          : '已关闭 MCP 安全确认模式（允许直接发布）',
      )
    } catch (e: any) {
      notify(e.message || '更新设置失败', 'error')
    }
  }

  const currentTabTitle = NAV_ITEMS.find((n) => n.key === tab)?.label || ''

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* 左侧导航 */}
      <aside className="w-60 shrink-0 border-r border-slate-200 bg-white flex flex-col">
        <div className="px-5 py-5 border-b border-slate-100">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-600 text-white font-bold text-sm shadow-sm">
              视
            </div>
            <div>
              <div className="text-sm font-bold text-slate-900">视频号助手</div>
              <div className="text-[11px] text-slate-400">WebUI + Codex MCP</div>
            </div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const active = tab === item.key
            return (
              <button
                key={item.key}
                onClick={() => setTab(item.key)}
                className={`w-full flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                  active
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{item.label}</span>
                {item.key === 'mcp' && runningMcpCount > 0 && (
                  <span className="ml-auto inline-flex items-center justify-center rounded-full bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white animate-pulse">
                    {runningMcpCount}
                  </span>
                )}
              </button>
            )
          })}
        </nav>

        <div className="p-4 border-t border-slate-100 text-xs text-slate-400">
          本地服务 · 127.0.0.1
        </div>
      </aside>

      {/* 主内容区 */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 border-b border-slate-200 bg-white px-6 flex items-center justify-between gap-4">
          <h1 className="text-lg font-semibold text-slate-900">{currentTabTitle}</h1>

          <div className="flex items-center gap-3">
            {settings.require_approval_for_mcp && (
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-3 py-1 text-xs font-medium text-amber-800">
                <ShieldCheck className="h-3.5 w-3.5" />
                MCP 需人工确认
              </span>
            )}

            <select
              value={selectedAccountId}
              onChange={(e) => setSelectedAccountId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
            >
              {accounts.length === 0 ? (
                <option value="">未登录账号</option>
              ) : (
                accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.nickname || a.name} {a.is_default ? '(默认)' : ''}
                  </option>
                ))
              )}
            </select>
          </div>
        </header>

        <main className="flex-1 p-6 overflow-y-auto">
          {tab === 'publish' && (
            <PublishPage
              accounts={accounts}
              selectedAccountId={selectedAccountId}
              onNotify={notify}
              onGoTasks={() => setTab('tasks')}
              onGoDrafts={() => setTab('drafts')}
            />
          )}
          {tab === 'drafts' && (
            <DraftsPage onNotify={notify} onGoTasks={() => setTab('tasks')} />
          )}
          {tab === 'posts' && (
            <PostsPage selectedAccountId={selectedAccountId} onNotify={notify} />
          )}
          {tab === 'tasks' && <TasksPage onNotify={notify} />}
          {tab === 'mcp' && (
            <McpCallsPage
              onNotify={notify}
              onGoDrafts={() => setTab('drafts')}
              onGoTasks={() => setTab('tasks')}
            />
          )}
          {tab === 'settings' && (
            <SettingsPage
              accounts={accounts}
              settings={settings}
              onReloadAccounts={loadAccounts}
              onUpdateSettings={handleUpdateSettings}
              onNotify={notify}
            />
          )}
        </main>
      </div>

      {/* Toast */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 rounded-xl px-4 py-3 text-sm font-medium text-white shadow-lg ${
            toast.type === 'error' ? 'bg-rose-600' : 'bg-slate-900'
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  )
}
