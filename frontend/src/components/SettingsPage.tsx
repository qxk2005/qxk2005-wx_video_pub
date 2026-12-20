import { useEffect, useState } from 'react'
import {
  QrCode,
  KeyRound,
  Trash2,
  CheckCircle2,
  ShieldAlert,
  Copy,
  RefreshCw,
  Star,
  Loader2,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { Account, KeepAliveStatus, LoginSession, McpConfig, Settings } from '../types'

interface Props {
  accounts: Account[]
  settings: Settings
  onReloadAccounts: () => Promise<void>
  onUpdateSettings: (next: Partial<Settings>) => Promise<void>
  onNotify: (msg: string, type?: 'success' | 'error') => void
}

export function SettingsPage({
  accounts,
  settings,
  onReloadAccounts,
  onUpdateSettings,
  onNotify,
}: Props) {
  const [mcpConfig, setMcpConfig] = useState<McpConfig | null>(null)
  const [keepAlive, setKeepAlive] = useState<KeepAliveStatus | null>(null)
  const [runningKeepAlive, setRunningKeepAlive] = useState(false)
  const [showCookieForm, setShowCookieForm] = useState(false)
  const [cookieName, setCookieName] = useState('')
  const [cookieInput, setCookieInput] = useState('')
  const [checkingId, setCheckingId] = useState<string | null>(null)

  // 登录会话
  const [loginSession, setLoginSession] = useState<LoginSession | null>(null)

  useEffect(() => {
    api.getMcpConfig().then(setMcpConfig).catch(() => {})
    api
      .getKeepAliveStatus()
      .then((res) => setKeepAlive(res.keepalive))
      .catch(() => {})
  }, [])

  const handleRunKeepAlive = async () => {
    setRunningKeepAlive(true)
    try {
      const res = await api.runKeepAlive()
      setKeepAlive(res.keepalive)
      await onReloadAccounts()
      onNotify(
        `保活检测完成：有效 ${res.keepalive.last_summary.valid}，失效 ${res.keepalive.last_summary.expired}`,
      )
    } catch (e: any) {
      onNotify(e.message || '保活检测失败', 'error')
    } finally {
      setRunningKeepAlive(false)
    }
  }

  // 轮询扫码登录状态
  useEffect(() => {
    if (!loginSession) return
    if (
      loginSession.status !== 'starting' &&
      loginSession.status !== 'waiting_scan' &&
      loginSession.status !== 'scanned'
    ) {
      return
    }

    const timer = setInterval(async () => {
      try {
        const res = await api.getQrLogin(loginSession.session_id)
        setLoginSession(res.session)
        if (res.session.status === 'succeeded') {
          onNotify(res.session.message || '扫码登录成功')
          await onReloadAccounts()
        } else if (res.session.status === 'failed') {
          onNotify(res.session.error || '扫码登录失败', 'error')
        }
      } catch {
        clearInterval(timer)
      }
    }, 1200)

    return () => clearInterval(timer)
  }, [loginSession?.session_id, loginSession?.status])

  const handleStartQrLogin = async (accountId?: string, mode: 'http' | 'fast' | 'browser' = 'http') => {
    try {
      const res = await api.startQrLogin({ account_id: accountId, mode })
      setLoginSession(res.session)
    } catch (e: any) {
      onNotify(e.message || '启动登录失败', 'error')
    }
  }

  const handleCancelQrLogin = async () => {
    if (!loginSession) return
    try {
      await api.cancelQrLogin(loginSession.session_id)
    } catch {
      // ignore
    }
    setLoginSession(null)
  }

  const handleAddCookie = async () => {
    if (!cookieInput.trim()) {
      onNotify('请粘贴 Cookie 内容', 'error')
      return
    }
    try {
      const res = await api.createAccount({
        cookie: cookieInput.trim(),
        name: cookieName.trim() || undefined,
      })
      onNotify(`账号已保存：${res.account.nickname || res.account.name}`)
      setCookieInput('')
      setCookieName('')
      setShowCookieForm(false)
      await onReloadAccounts()
    } catch (e: any) {
      onNotify(e.message || '添加账号失败', 'error')
    }
  }

  const handleCheckAccount = async (id: string) => {
    setCheckingId(id)
    try {
      const res = await api.checkAccount(id)
      onNotify(res.message, res.valid ? 'success' : 'error')
      await onReloadAccounts()
    } catch (e: any) {
      onNotify(e.message || '检测失败', 'error')
    } finally {
      setCheckingId(null)
    }
  }

  const handleSetDefault = async (id: string) => {
    try {
      await api.updateAccount(id, { is_default: true })
      onNotify('已设为默认账号')
      await onReloadAccounts()
    } catch (e: any) {
      onNotify(e.message || '设置失败', 'error')
    }
  }

  const handleDeleteAccount = async (id: string) => {
    try {
      await api.deleteAccount(id)
      onNotify('账号已删除')
      await onReloadAccounts()
    } catch (e: any) {
      onNotify(e.message || '删除失败', 'error')
    }
  }

  const copyText = (text: string, label: string) => {
    navigator.clipboard.writeText(text).then(() => onNotify(`已复制${label}`))
  }

  return (
    <div className="max-w-4xl space-y-6">
      {/* 多账号管理 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">视频号账号管理</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              支持多账号管理，默认使用纯 HTTP 官方扫码协议（秒出码、无需弹出浏览器），也保留浏览器弹窗与手动 Cookie 备用方式。
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => handleStartQrLogin(undefined, 'http')}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-emerald-700"
            >
              <QrCode className="h-4 w-4" />
              微信扫码登录
            </button>
            <button
              onClick={() => handleStartQrLogin(undefined, 'fast')}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-100"
            >
              Mac 微信一键登录
            </button>
            <button
              onClick={() => handleStartQrLogin(undefined, 'browser')}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              浏览器登录
            </button>
            <button
              onClick={() => setShowCookieForm((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <KeyRound className="h-4 w-4" />
              手动填 Cookie
            </button>
          </div>
        </div>

        {/* 自动定时保活状态条 */}
        {keepAlive && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 border border-slate-200 px-3.5 py-2 text-xs text-slate-600">
            <div>
              后台登录态自动保活：
              <span className="font-medium text-slate-800">
                {keepAlive.enabled ? `已开启（每 ${keepAlive.interval_minutes} 分钟自动续期检测）` : '已关闭'}
              </span>
              {keepAlive.last_run_at && (
                <span className="ml-2 text-slate-400">
                  上次执行：{keepAlive.last_run_at}（有效 {keepAlive.last_summary.valid} / 失效{' '}
                  {keepAlive.last_summary.expired}）
                </span>
              )}
            </div>
            <button
              onClick={handleRunKeepAlive}
              disabled={runningKeepAlive}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-100 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${runningKeepAlive ? 'animate-spin' : ''}`} />
              立即保活
            </button>
          </div>
        )}

        {/* 扫码状态与内嵌二维码面板 */}
        {loginSession && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 space-y-3">
            <div className="flex items-center justify-between gap-3 text-sm text-emerald-900">
              <div className="flex items-center gap-2.5">
                {(loginSession.status === 'starting' ||
                  loginSession.status === 'waiting_scan' ||
                  loginSession.status === 'scanned') && (
                  <Loader2 className="h-4 w-4 animate-spin text-emerald-600 shrink-0" />
                )}
                <span className="font-medium">{loginSession.message}</span>
              </div>
              <button
                onClick={handleCancelQrLogin}
                className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 text-xs text-slate-600 border border-slate-200 hover:bg-slate-50 shrink-0"
              >
                <X className="h-3.5 w-3.5" />
                {loginSession.status === 'waiting_scan' ||
                loginSession.status === 'starting' ||
                loginSession.status === 'scanned'
                  ? '取消'
                  : '关闭'}
              </button>
            </div>

            {loginSession.qr_ready &&
              loginSession.qr_image_url &&
              (loginSession.status === 'waiting_scan' || loginSession.status === 'scanned') && (
                <div className="flex flex-col sm:flex-row items-center gap-4 rounded-xl bg-white p-4 border border-emerald-100">
                  <img
                    src={loginSession.qr_image_url}
                    alt="微信视频号登录二维码"
                    className="h-48 w-48 rounded-lg border border-slate-200 object-contain"
                  />
                  <div className="text-xs text-slate-600 space-y-1.5">
                    <div className="text-sm font-semibold text-slate-900">请使用手机微信扫一扫</div>
                    <div>
                      当前状态：
                      <span className="font-medium text-emerald-700">
                        {loginSession.status === 'scanned' ? '已扫码，请在手机上点击「确认登录」' : '等待扫码...'}
                      </span>
                    </div>
                    <div className="text-slate-400">会话 ID：{loginSession.session_id}</div>
                  </div>
                </div>
              )}
          </div>
        )}

        {/* 手动粘贴 Cookie 表单 */}
        {showCookieForm && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
            <input
              value={cookieName}
              onChange={(e) => setCookieName(e.target.value)}
              placeholder="账号备注名称（可选，留空自动取视频号昵称）"
              className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
            />
            <textarea
              value={cookieInput}
              onChange={(e) => setCookieInput(e.target.value)}
              rows={3}
              placeholder="粘贴从 channels.weixin.qq.com 复制的 Cookie（需包含 sessionid、wxuin）"
              className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-mono focus:border-emerald-500 focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShowCookieForm(false)}
                className="rounded-xl border border-slate-200 bg-white px-3.5 py-1.5 text-xs text-slate-600"
              >
                取消
              </button>
              <button
                onClick={handleAddCookie}
                className="rounded-xl bg-slate-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                校验并保存
              </button>
            </div>
          </div>
        )}

        {/* 账号列表 */}
        {accounts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
            还没有添加视频号账号，请点击右上角「微信扫码登录」开始使用。
          </div>
        ) : (
          <div className="space-y-2.5">
            {accounts.map((acc) => (
              <div
                key={acc.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3.5"
              >
                <div className="flex items-center gap-3 min-w-0">
                  {acc.avatar_url ? (
                    <img src={acc.avatar_url} alt="" className="h-10 w-10 rounded-full object-cover bg-slate-100" />
                  ) : (
                    <div className="flex h-10 w-10 items-center justify-center rounded-full bg-emerald-100 text-sm font-semibold text-emerald-700">
                      {(acc.nickname || acc.name).slice(0, 1)}
                    </div>
                  )}
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-slate-900 truncate">
                        {acc.nickname || acc.name}
                      </span>
                      {acc.is_default && (
                        <span className="rounded-md bg-emerald-100 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700">
                          默认
                        </span>
                      )}
                      <span
                        className={`rounded-md px-1.5 py-0.5 text-[11px] font-medium ${
                          acc.status === 'valid'
                            ? 'bg-emerald-50 text-emerald-700'
                            : acc.status === 'expired'
                              ? 'bg-rose-50 text-rose-700'
                              : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {acc.status === 'valid' ? '有效' : acc.status === 'expired' ? '已失效' : '未检测'}
                      </span>
                    </div>
                    <div className="text-xs text-slate-400 truncate">
                      ID: {acc.id} {acc.finder_username ? `· ${acc.finder_username}` : ''}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => handleCheckAccount(acc.id)}
                    disabled={checkingId === acc.id}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${checkingId === acc.id ? 'animate-spin' : ''}`} />
                    检测
                  </button>
                  <button
                    onClick={() => handleStartQrLogin(acc.id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                  >
                    <QrCode className="h-3.5 w-3.5" />
                    重登
                  </button>
                  {!acc.is_default && (
                    <button
                      onClick={() => handleSetDefault(acc.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                    >
                      <Star className="h-3.5 w-3.5" />
                      默认
                    </button>
                  )}
                  <button
                    onClick={() => handleDeleteAccount(acc.id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-rose-600 hover:bg-rose-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 安全策略 */}
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <ShieldAlert className="h-5 w-5 text-amber-600 mt-0.5 shrink-0" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">MCP 发布前需人工确认（安全模式）</h2>
              <p className="text-xs text-slate-500 mt-0.5">
                开启后，当 Codex 调用 <code>publish_video</code> / <code>publish_images</code>{' '}
                时，不会直接公开发布，而是自动保存为「待人工确认」草稿，由你在草稿箱审核并点击发布。
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() =>
              onUpdateSettings({ require_approval_for_mcp: !settings.require_approval_for_mcp })
            }
            className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full transition-colors ${
              settings.require_approval_for_mcp ? 'bg-emerald-600' : 'bg-slate-300'
            }`}
          >
            <span
              className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition mt-0.5 ${
                settings.require_approval_for_mcp ? 'translate-x-5' : 'translate-x-0.5'
              }`}
            />
          </button>
        </div>
      </section>

      {/* Codex MCP 接入配置 */}
      {mcpConfig && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">ChatGPT Codex MCP 接入配置</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              支持 <strong>stdio 模式</strong>（推荐，Codex 自动拉起，无需常驻 WebUI）和{' '}
              <strong>Streamable HTTP 模式</strong>（连接当前 WebUI 的 <code>/mcp</code> 端点）。两者共享同一数据库。
            </p>
          </div>

          <div className="space-y-3">
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-xs font-medium text-slate-700">
                  方式一：Codex 配置文件 <code>~/.codex/config.toml</code>（stdio 推荐）
                </span>
                <button
                  onClick={() => copyText(mcpConfig.codex_stdio_toml, ' stdio 配置')}
                  className="inline-flex items-center gap-1 text-xs text-emerald-600 hover:text-emerald-700"
                >
                  <Copy className="h-3.5 w-3.5" /> 复制
                </button>
              </div>
              <pre className="rounded-xl bg-slate-900 p-3.5 text-xs text-slate-100 overflow-x-auto">
                {mcpConfig.codex_stdio_toml}
              </pre>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-xs font-medium text-slate-700">
                  方式二：Streamable HTTP 端点（需先启动本 WebUI 服务）
                </span>
                <button
                  onClick={() => copyText(mcpConfig.codex_http_toml, ' HTTP 配置')}
                  className="inline-flex items-center gap-1 text-xs text-emerald-600 hover:text-emerald-700"
                >
                  <Copy className="h-3.5 w-3.5" /> 复制
                </button>
              </div>
              <pre className="rounded-xl bg-slate-900 p-3.5 text-xs text-slate-100 overflow-x-auto">
                {mcpConfig.codex_http_toml}
              </pre>
            </div>

            <div className="flex items-center gap-2 text-xs text-emerald-700 bg-emerald-50 rounded-xl px-3.5 py-2.5">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                命令行快捷添加（stdio）：<code className="font-mono">{mcpConfig.codex_cli_add_stdio}</code>
              </span>
              <button
                onClick={() => copyText(mcpConfig.codex_cli_add_stdio, ' CLI 命令')}
                className="ml-auto shrink-0 underline"
              >
                复制命令
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
