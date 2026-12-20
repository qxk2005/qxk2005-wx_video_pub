export interface Account {
  id: string
  name: string
  finder_username: string
  nickname: string
  avatar_url: string
  is_default: boolean
  status: 'valid' | 'expired' | 'unknown'
  last_checked_at?: string | null
  created_at: string
  updated_at: string
  cookie_preview: string
}

export interface LoginSession {
  session_id: string
  mode?: 'http' | 'fast' | 'browser'
  status: 'starting' | 'waiting_scan' | 'scanned' | 'succeeded' | 'failed' | 'cancelled'
  message: string
  qr_ready?: boolean
  qr_image_url?: string
  fast_login_nickname?: string
  account?: Account | null
  error?: string | null
  created_at: string
}

export interface KeepAliveStatus {
  enabled: boolean
  interval_minutes: number
  last_run_at?: string | null
  last_summary: {
    checked: number
    valid: number
    expired: number
  }
}

export interface Draft {
  id: string
  account_id?: string | null
  media_type: 'video' | 'images'
  source: 'webui' | 'mcp'
  status: 'draft' | 'pending_approval' | 'publishing' | 'published' | 'failed' | 'rejected'
  title: string
  short_title: string
  description: string
  topics: string[]
  video_path?: string | null
  cover_path?: string | null
  image_paths: string[]
  location?: string | boolean | Record<string, unknown> | null
  schedule?: string | null
  music_id?: string | null
  wait_clip: boolean
  ai_generated: boolean
  declaration_tag_type?: number | null
  repost_source?: string | null
  original: boolean
  original_type?: number | null
  published_task_id?: string | null
  publish_result?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export interface TaskLog {
  ts: string
  level: string
  message: string
}

export interface Task {
  id: string
  account_id?: string | null
  draft_id?: string | null
  media_type: 'video' | 'images'
  source: 'webui' | 'mcp'
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  progress: number
  stage: string
  payload: Record<string, unknown>
  result?: {
    errCode?: number
    exportId?: string
    shortUrl?: string
    feedUrl?: string
    visibleType?: number
    visibleName?: string
  } | null
  error?: string | null
  logs: TaskLog[]
  created_at: string
  updated_at: string
}

export interface PostItem {
  export_id: string
  nonce_id: string
  title: string
  description: string
  media_type?: number
  cover_url: string
  create_time?: number
  visible_type?: number
  visible_name: string
  read_count: number
  like_count: number
  comment_count: number
  forward_count: number
  fav_count: number
}

export interface BgmItem {
  listen_id: string
  music_sid: string
  name: string
  singer: string
  duration?: number
  cover_url: string
}

export interface Settings {
  require_approval_for_mcp: boolean
}

export interface McpConfig {
  http_url: string
  python_executable: string
  project_dir: string
  codex_stdio_toml: string
  codex_http_toml: string
  codex_cli_add_stdio: string
  codex_cli_add_http: string
  json_config: Record<string, unknown>
}

export interface McpCallStats {
  total: number
  running: number
  succeeded: number
  failed: number
}

export interface McpCall {
  id: string
  tool_name: string
  transport: string
  status: 'running' | 'succeeded' | 'failed'
  progress: number
  stage: string
  arguments: Record<string, unknown>
  result?: unknown
  error?: string | null
  related_task_id?: string | null
  related_draft_id?: string | null
  related_task?: {
    id: string
    status: string
    progress: number
    stage: string
    error?: string | null
    short_url?: string | null
    logs: TaskLog[]
  } | null
  duration_ms?: number | null
  started_at: string
  finished_at?: string | null
  updated_at: string
}
