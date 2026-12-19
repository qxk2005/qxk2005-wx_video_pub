import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.config import DB_PATH, ensure_dirs


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                finder_username TEXT DEFAULT '',
                nickname TEXT DEFAULT '',
                avatar_url TEXT DEFAULT '',
                cookie TEXT NOT NULL,
                is_default INTEGER DEFAULT 0,
                status TEXT DEFAULT 'unknown',
                last_checked_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS drafts (
                id TEXT PRIMARY KEY,
                account_id TEXT,
                media_type TEXT NOT NULL,
                source TEXT DEFAULT 'webui',
                status TEXT DEFAULT 'draft',
                title TEXT DEFAULT '',
                short_title TEXT DEFAULT '',
                description TEXT DEFAULT '',
                topics_json TEXT DEFAULT '[]',
                video_path TEXT,
                cover_path TEXT,
                image_paths_json TEXT DEFAULT '[]',
                location_json TEXT,
                schedule TEXT,
                music_id TEXT,
                wait_clip INTEGER DEFAULT 1,
                published_task_id TEXT,
                publish_result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                account_id TEXT,
                draft_id TEXT,
                media_type TEXT NOT NULL,
                source TEXT DEFAULT 'webui',
                status TEXT NOT NULL,
                progress INTEGER DEFAULT 0,
                stage TEXT DEFAULT '',
                payload_json TEXT DEFAULT '{}',
                result_json TEXT,
                error TEXT,
                logs_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS mcp_calls (
                id TEXT PRIMARY KEY,
                tool_name TEXT NOT NULL,
                transport TEXT DEFAULT 'http',
                status TEXT NOT NULL,
                progress INTEGER DEFAULT 0,
                stage TEXT DEFAULT '',
                arguments_json TEXT DEFAULT '{}',
                result_json TEXT,
                error TEXT,
                related_task_id TEXT,
                related_draft_id TEXT,
                duration_ms INTEGER,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_mcp_calls_started_at ON mcp_calls(started_at DESC);
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('require_approval_for_mcp', 'false')"
        )

        # 平滑迁移 drafts 表新增的声明字段（兼容已有数据库）
        existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(drafts)").fetchall()}
        migrations = [
            ("ai_generated", "INTEGER DEFAULT 1"),
            ("declaration_tag_type", "INTEGER"),
            ("repost_source", "TEXT"),
            ("original", "INTEGER DEFAULT 0"),
            ("original_type", "INTEGER"),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE drafts ADD COLUMN {col_name} {col_def}")


def _cookie_preview(cookie: str) -> str:
    if not cookie:
        return ""
    if len(cookie) <= 24:
        return cookie[:6] + "..."
    return f"{cookie[:12]}...{cookie[-8:]}"


def _row_to_account(row: sqlite3.Row, include_cookie: bool = False) -> Dict[str, Any]:
    data = {
        "id": row["id"],
        "name": row["name"],
        "finder_username": row["finder_username"] or "",
        "nickname": row["nickname"] or "",
        "avatar_url": row["avatar_url"] or "",
        "is_default": bool(row["is_default"]),
        "status": row["status"] or "unknown",
        "last_checked_at": row["last_checked_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "cookie_preview": _cookie_preview(row["cookie"] or ""),
    }
    if include_cookie:
        data["cookie"] = row["cookie"]
    return data


def list_accounts(include_cookie: bool = False) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM accounts ORDER BY is_default DESC, updated_at DESC"
        ).fetchall()
    return [_row_to_account(r, include_cookie=include_cookie) for r in rows]


def get_account(account_id: Optional[str] = None, include_cookie: bool = False) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        if account_id:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM accounts ORDER BY is_default DESC, updated_at DESC LIMIT 1"
            ).fetchone()
    return _row_to_account(row, include_cookie=include_cookie) if row else None


def find_account_by_finder_username(finder_username: str) -> Optional[Dict[str, Any]]:
    if not finder_username:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM accounts WHERE finder_username = ? LIMIT 1",
            (finder_username,),
        ).fetchone()
    return _row_to_account(row, include_cookie=True) if row else None


def upsert_account(
    *,
    account_id: Optional[str] = None,
    name: str,
    cookie: str,
    finder_username: str = "",
    nickname: str = "",
    avatar_url: str = "",
    is_default: bool = False,
    status: str = "unknown",
    last_checked_at: Optional[str] = None,
) -> Dict[str, Any]:
    ts = now_iso()
    with get_conn() as conn:
        existing_count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        if existing_count == 0:
            is_default = True
        if is_default:
            conn.execute("UPDATE accounts SET is_default = 0")

        if account_id:
            conn.execute(
                """
                UPDATE accounts
                SET name = ?, cookie = ?, finder_username = ?, nickname = ?, avatar_url = ?,
                    is_default = CASE WHEN ? = 1 THEN 1 ELSE is_default END,
                    status = ?, last_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name,
                    cookie,
                    finder_username,
                    nickname,
                    avatar_url,
                    1 if is_default else 0,
                    status,
                    last_checked_at,
                    ts,
                    account_id,
                ),
            )
            aid = account_id
        else:
            aid = new_id()
            conn.execute(
                """
                INSERT INTO accounts (
                    id, name, finder_username, nickname, avatar_url, cookie,
                    is_default, status, last_checked_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    name,
                    finder_username,
                    nickname,
                    avatar_url,
                    cookie,
                    1 if is_default else 0,
                    status,
                    last_checked_at,
                    ts,
                    ts,
                ),
            )
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (aid,)).fetchone()
    return _row_to_account(row)


def update_account_fields(account_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    allowed = {
        "name",
        "cookie",
        "finder_username",
        "nickname",
        "avatar_url",
        "is_default",
        "status",
        "last_checked_at",
    }
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return get_account(account_id)
    updates["updated_at"] = now_iso()
    with get_conn() as conn:
        if updates.get("is_default"):
            conn.execute("UPDATE accounts SET is_default = 0")
            updates["is_default"] = 1
        elif "is_default" in updates:
            updates["is_default"] = 0
        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        values = list(updates.values()) + [account_id]
        conn.execute(f"UPDATE accounts SET {set_clause} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return _row_to_account(row) if row else None


def delete_account(account_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT is_default FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            return False
        was_default = bool(row["is_default"])
        conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        if was_default:
            next_row = conn.execute(
                "SELECT id FROM accounts ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if next_row:
                conn.execute("UPDATE accounts SET is_default = 1 WHERE id = ?", (next_row["id"],))
    return True


# ---- Drafts ----

def _row_to_draft(row: sqlite3.Row) -> Dict[str, Any]:
    keys = set(row.keys())
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "media_type": row["media_type"],
        "source": row["source"],
        "status": row["status"],
        "title": row["title"] or "",
        "short_title": row["short_title"] or "",
        "description": row["description"] or "",
        "topics": json.loads(row["topics_json"] or "[]"),
        "video_path": row["video_path"],
        "cover_path": row["cover_path"],
        "image_paths": json.loads(row["image_paths_json"] or "[]"),
        "location": json.loads(row["location_json"]) if row["location_json"] else None,
        "schedule": row["schedule"],
        "music_id": row["music_id"],
        "wait_clip": bool(row["wait_clip"]),
        "ai_generated": bool(row["ai_generated"]) if "ai_generated" in keys and row["ai_generated"] is not None else True,
        "declaration_tag_type": row["declaration_tag_type"] if "declaration_tag_type" in keys else None,
        "repost_source": row["repost_source"] if "repost_source" in keys else None,
        "original": bool(row["original"]) if "original" in keys and row["original"] is not None else False,
        "original_type": row["original_type"] if "original_type" in keys else None,
        "published_task_id": row["published_task_id"],
        "publish_result": json.loads(row["publish_result_json"]) if row["publish_result_json"] else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_draft(data: Dict[str, Any]) -> Dict[str, Any]:
    did = new_id()
    ts = now_iso()
    loc_json = json.dumps(data.get("location"), ensure_ascii=False) if data.get("location") is not None else None
    schedule = str(data["schedule"]) if data.get("schedule") is not None and str(data["schedule"]).strip() != "" else None
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO drafts (
                id, account_id, media_type, source, status, title, short_title,
                description, topics_json, video_path, cover_path, image_paths_json,
                location_json, schedule, music_id, wait_clip,
                ai_generated, declaration_tag_type, repost_source, original, original_type,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                did,
                data.get("account_id"),
                data["media_type"],
                data.get("source", "webui"),
                data.get("status", "draft"),
                data.get("title", ""),
                data.get("short_title", ""),
                data.get("description", ""),
                json.dumps(data.get("topics") or [], ensure_ascii=False),
                data.get("video_path"),
                data.get("cover_path"),
                json.dumps(data.get("image_paths") or [], ensure_ascii=False),
                loc_json,
                schedule,
                data.get("music_id"),
                1 if data.get("wait_clip", True) else 0,
                1 if data.get("ai_generated", True) else 0,
                data.get("declaration_tag_type"),
                data.get("repost_source"),
                1 if data.get("original", False) else 0,
                data.get("original_type"),
                ts,
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM drafts WHERE id = ?", (did,)).fetchone()
    return _row_to_draft(row)


def list_drafts(status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM drafts WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM drafts ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [_row_to_draft(r) for r in rows]


def get_draft(draft_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    return _row_to_draft(row) if row else None


def update_draft(draft_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    col_map: Dict[str, Any] = {}
    simple_cols = {
        "account_id",
        "title",
        "short_title",
        "description",
        "video_path",
        "cover_path",
        "music_id",
        "status",
        "published_task_id",
        "declaration_tag_type",
        "repost_source",
        "original_type",
    }
    for k, v in patch.items():
        if k in simple_cols:
            col_map[k] = v
        elif k == "topics":
            col_map["topics_json"] = json.dumps(v or [], ensure_ascii=False)
        elif k == "image_paths":
            col_map["image_paths_json"] = json.dumps(v or [], ensure_ascii=False)
        elif k == "location":
            col_map["location_json"] = json.dumps(v, ensure_ascii=False) if v is not None else None
        elif k == "schedule":
            col_map["schedule"] = str(v) if v is not None and str(v).strip() != "" else None
        elif k == "wait_clip":
            col_map["wait_clip"] = 1 if v else 0
        elif k == "ai_generated":
            col_map["ai_generated"] = 1 if v else 0
        elif k == "original":
            col_map["original"] = 1 if v else 0
        elif k == "publish_result":
            col_map["publish_result_json"] = json.dumps(v, ensure_ascii=False) if v is not None else None

    if not col_map:
        return get_draft(draft_id)
    col_map["updated_at"] = now_iso()
    with get_conn() as conn:
        set_clause = ", ".join(f"{k} = ?" for k in col_map.keys())
        values = list(col_map.values()) + [draft_id]
        conn.execute(f"UPDATE drafts SET {set_clause} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    return _row_to_draft(row) if row else None


def delete_draft(draft_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM drafts WHERE id = ?", (draft_id,))
    return cur.rowcount > 0


# ---- Tasks ----

def _row_to_task(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "draft_id": row["draft_id"],
        "media_type": row["media_type"],
        "source": row["source"],
        "status": row["status"],
        "progress": row["progress"],
        "stage": row["stage"] or "",
        "payload": json.loads(row["payload_json"] or "{}"),
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error": row["error"],
        "logs": json.loads(row["logs_json"] or "[]"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_task(
    *,
    account_id: Optional[str],
    draft_id: Optional[str],
    media_type: str,
    source: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    tid = new_id()
    ts = now_iso()
    init_logs = [{"ts": ts, "level": "INFO", "message": "任务已创建，等待执行"}]
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO tasks (
                id, account_id, draft_id, media_type, source, status,
                progress, stage, payload_json, logs_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'queued', 0, '排队中', ?, ?, ?, ?)
            """,
            (
                tid,
                account_id,
                draft_id,
                media_type,
                source,
                json.dumps(payload, ensure_ascii=False),
                json.dumps(init_logs, ensure_ascii=False),
                ts,
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
    return _row_to_task(row)


def update_task(
    task_id: str,
    *,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    stage: Optional[str] = None,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    log_message: Optional[str] = None,
    log_level: str = "INFO",
) -> Optional[Dict[str, Any]]:
    ts = now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        logs = json.loads(row["logs_json"] or "[]")
        if log_message:
            logs.append({"ts": ts, "level": log_level, "message": log_message})
            if len(logs) > 200:
                logs = logs[-200:]

        new_status = status if status is not None else row["status"]
        new_progress = progress if progress is not None else row["progress"]
        new_stage = stage if stage is not None else row["stage"]
        new_result = json.dumps(result, ensure_ascii=False) if result is not None else row["result_json"]
        new_error = error if error is not None else row["error"]

        conn.execute(
            """
            UPDATE tasks
            SET status = ?, progress = ?, stage = ?, result_json = ?,
                error = ?, logs_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                new_progress,
                new_stage,
                new_result,
                new_error,
                json.dumps(logs, ensure_ascii=False),
                ts,
                task_id,
            ),
        )
        updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(updated)


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(row) if row else None


def list_tasks(limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [_row_to_task(r) for r in rows]


# ---- Settings ----

def get_settings() -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    raw = {r["key"]: r["value"] for r in rows}
    return {
        "require_approval_for_mcp": raw.get("require_approval_for_mcp", "false").lower() == "true",
    }


def update_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    with get_conn() as conn:
        if "require_approval_for_mcp" in patch and patch["require_approval_for_mcp"] is not None:
            val = "true" if patch["require_approval_for_mcp"] else "false"
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('require_approval_for_mcp', ?)",
                (val,),
            )
    return get_settings()


# ---- MCP Calls ----

def _row_to_mcp_call(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "tool_name": row["tool_name"],
        "transport": row["transport"] or "http",
        "status": row["status"],
        "progress": row["progress"] or 0,
        "stage": row["stage"] or "",
        "arguments": json.loads(row["arguments_json"] or "{}"),
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error": row["error"],
        "related_task_id": row["related_task_id"],
        "related_draft_id": row["related_draft_id"],
        "duration_ms": row["duration_ms"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "updated_at": row["updated_at"],
    }


def create_mcp_call(
    *,
    tool_name: str,
    transport: str = "http",
    arguments: Optional[Dict[str, Any]] = None,
    stage: str = "正在调用",
) -> Dict[str, Any]:
    cid = new_id()
    ts = now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO mcp_calls (
                id, tool_name, transport, status, progress, stage,
                arguments_json, started_at, updated_at
            ) VALUES (?, ?, ?, 'running', 10, ?, ?, ?, ?)
            """,
            (
                cid,
                tool_name,
                transport,
                stage,
                json.dumps(arguments or {}, ensure_ascii=False, default=str),
                ts,
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM mcp_calls WHERE id = ?", (cid,)).fetchone()
    return _row_to_mcp_call(row)


def update_mcp_call(
    call_id: str,
    *,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    stage: Optional[str] = None,
    result: Optional[Any] = None,
    error: Optional[str] = None,
    related_task_id: Optional[str] = None,
    related_draft_id: Optional[str] = None,
    duration_ms: Optional[int] = None,
    finished_at: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    ts = now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM mcp_calls WHERE id = ?", (call_id,)).fetchone()
        if not row:
            return None
        new_status = status if status is not None else row["status"]
        new_progress = progress if progress is not None else row["progress"]
        new_stage = stage if stage is not None else row["stage"]
        new_result = (
            json.dumps(result, ensure_ascii=False, default=str)
            if result is not None
            else row["result_json"]
        )
        new_error = error if error is not None else row["error"]
        new_task_id = related_task_id if related_task_id is not None else row["related_task_id"]
        new_draft_id = related_draft_id if related_draft_id is not None else row["related_draft_id"]
        new_duration = duration_ms if duration_ms is not None else row["duration_ms"]
        new_finished = finished_at if finished_at is not None else row["finished_at"]

        conn.execute(
            """
            UPDATE mcp_calls
            SET status = ?, progress = ?, stage = ?, result_json = ?, error = ?,
                related_task_id = ?, related_draft_id = ?, duration_ms = ?,
                finished_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                new_progress,
                new_stage,
                new_result,
                new_error,
                new_task_id,
                new_draft_id,
                new_duration,
                new_finished,
                ts,
                call_id,
            ),
        )
        updated = conn.execute("SELECT * FROM mcp_calls WHERE id = ?", (call_id,)).fetchone()
    return _row_to_mcp_call(updated)


def get_mcp_call(call_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM mcp_calls WHERE id = ?", (call_id,)).fetchone()
    return _row_to_mcp_call(row) if row else None


def list_mcp_calls(
    *,
    status: Optional[str] = None,
    tool_name: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    with get_conn() as conn:
        where: List[str] = []
        params: List[Any] = []
        if status:
            where.append("status = ?")
            params.append(status)
        if tool_name:
            where.append("tool_name = ?")
            params.append(tool_name)
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        rows = conn.execute(
            f"SELECT * FROM mcp_calls {where_sql} ORDER BY started_at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()

        stats_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM mcp_calls GROUP BY status"
        ).fetchall()
        stats = {"total": 0, "running": 0, "succeeded": 0, "failed": 0}
        for sr in stats_rows:
            st = sr["status"]
            cnt = int(sr["cnt"])
            stats["total"] += cnt
            if st in stats:
                stats[st] = cnt

    return {
        "items": [_row_to_mcp_call(r) for r in rows],
        "stats": stats,
    }


def clear_finished_mcp_calls() -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM mcp_calls WHERE status != 'running'")
    return cur.rowcount

