import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app import db
from app.config import BASE_DIR, HOST, PORT, UPLOAD_DIR, ensure_dirs
from app.models import (
    AccountCreateRequest,
    AccountUpdateRequest,
    DraftPayload,
    DraftUpdateRequest,
    PostShortLinkRequest,
    PostVisibleUpdateRequest,
    PublishImagesRequest,
    PublishVideoRequest,
    SettingsUpdateRequest,
)
from app.services import account_service, publisher_service

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "service": "wx-video-pub"}


# ---- Accounts ----

@router.get("/accounts")
def api_list_accounts() -> Dict[str, Any]:
    return {"items": db.list_accounts(include_cookie=False)}


@router.post("/accounts")
def api_create_account(req: AccountCreateRequest) -> Dict[str, Any]:
    acc = account_service.add_or_update_account_by_cookie(
        cookie=req.cookie,
        name=req.name,
        is_default=req.is_default,
    )
    return {"account": acc}


@router.patch("/accounts/{account_id}")
def api_update_account(account_id: str, req: AccountUpdateRequest) -> Dict[str, Any]:
    existing = db.get_account(account_id)
    if not existing:
        raise HTTPException(status_code=404, detail="账号不存在")
    if req.cookie:
        acc = account_service.add_or_update_account_by_cookie(
            cookie=req.cookie,
            name=req.name or existing["name"],
            is_default=req.is_default if req.is_default is not None else existing["is_default"],
            account_id=account_id,
        )
        return {"account": acc}
    acc = db.update_account_fields(
        account_id,
        name=req.name,
        is_default=req.is_default,
    )
    return {"account": acc}


@router.delete("/accounts/{account_id}")
def api_delete_account(account_id: str) -> Dict[str, Any]:
    ok = db.delete_account(account_id)
    if not ok:
        raise HTTPException(status_code=404, detail="账号不存在")
    return {"deleted": True}


@router.post("/accounts/{account_id}/check")
def api_check_account(account_id: str) -> Dict[str, Any]:
    try:
        return account_service.check_account_status(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/accounts/login/start")
def api_start_qr_login(
    account_id: Optional[str] = None,
    name: Optional[str] = None,
    is_default: bool = False,
    headless: bool = True,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    session = account_service.login_manager.start_session(
        account_id=account_id,
        name=name,
        is_default=is_default,
        headless=headless,
        mode=mode,
    )
    return {"session": session}


@router.get("/accounts/login/{session_id}")
def api_get_qr_login(session_id: str) -> Dict[str, Any]:
    session = account_service.login_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="登录会话不存在")
    return {"session": session}


@router.get("/accounts/login/{session_id}/qr")
def api_get_qr_login_image(session_id: str) -> FileResponse:
    qr_path = account_service.login_manager.get_qr_image_path(session_id)
    if not qr_path:
        raise HTTPException(status_code=404, detail="二维码尚未就绪或会话不存在")
    return FileResponse(str(qr_path), media_type="image/png")


@router.post("/accounts/login/{session_id}/cancel")
def api_cancel_qr_login(session_id: str) -> Dict[str, Any]:
    ok = account_service.login_manager.cancel_session(session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="登录会话不存在")
    return {"cancelled": True}


@router.get("/accounts/fast-login/available")
def api_fast_login_available() -> Dict[str, Any]:
    probe = account_service.probe_mac_fast_login()
    return {
        "available": bool(probe),
        "nickname": (probe or {}).get("nickname", ""),
        "port": (probe or {}).get("port"),
    }


@router.get("/keepalive/status")
def api_keepalive_status() -> Dict[str, Any]:
    return {"keepalive": account_service.keepalive_manager.get_status()}


@router.post("/keepalive/run")
def api_keepalive_run() -> Dict[str, Any]:
    return {"keepalive": account_service.keepalive_manager.run_once()}


# ---- Uploads ----

@router.post("/uploads")
async def api_upload_file(file: UploadFile = File(...)) -> Dict[str, Any]:
    ensure_dirs()
    orig_name = Path(file.filename or "file.bin").name
    ext = Path(orig_name).suffix.lower() or ".bin"
    saved_name = f"{uuid.uuid4().hex[:12]}{ext}"
    dest = UPLOAD_DIR / saved_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    size = dest.stat().st_size
    return {
        "filename": saved_name,
        "original_name": orig_name,
        "path": str(dest),
        "url": f"/api/uploads/{saved_name}",
        "size": size,
    }


@router.get("/uploads/{filename}")
def api_serve_upload(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = (UPLOAD_DIR / safe_name).resolve()
    if not str(target).startswith(str(UPLOAD_DIR.resolve())) or not target.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(str(target))


# ---- Publish ----

@router.post("/publish/video")
def api_publish_video(req: PublishVideoRequest) -> Dict[str, Any]:
    try:
        return publisher_service.submit_video_publish(
            video_path=req.video_path,
            description=req.description,
            short_title=req.short_title,
            topics=req.topics,
            cover_path=req.cover_path,
            location=req.location,
            schedule=req.schedule,
            wait_clip=req.wait_clip,
            ai_generated=req.ai_generated,
            declaration_tag_type=req.declaration_tag_type,
            repost_source=req.repost_source,
            original=req.original,
            original_type=req.original_type,
            account_id=req.account_id,
            draft_id=req.draft_id,
            source=req.source,
            wait=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/publish/images")
def api_publish_images(req: PublishImagesRequest) -> Dict[str, Any]:
    try:
        return publisher_service.submit_images_publish(
            image_paths=req.image_paths,
            title=req.title,
            description=req.description,
            topics=req.topics,
            location=req.location,
            schedule=req.schedule,
            music_id=req.music_id,
            ai_generated=req.ai_generated,
            declaration_tag_type=req.declaration_tag_type,
            repost_source=req.repost_source,
            original=req.original,
            original_type=req.original_type,
            account_id=req.account_id,
            draft_id=req.draft_id,
            source=req.source,
            wait=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---- Drafts ----

@router.get("/drafts")
def api_list_drafts(status: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    return {"items": db.list_drafts(status=status, limit=limit)}


@router.post("/drafts")
def api_create_draft(req: DraftPayload) -> Dict[str, Any]:
    draft = db.create_draft(req.model_dump())
    return {"draft": draft}


@router.get("/drafts/{draft_id}")
def api_get_draft(draft_id: str) -> Dict[str, Any]:
    draft = db.get_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"draft": draft}


@router.patch("/drafts/{draft_id}")
def api_update_draft(draft_id: str, req: DraftUpdateRequest) -> Dict[str, Any]:
    patch = req.model_dump(exclude_unset=True)
    draft = db.update_draft(draft_id, patch)
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"draft": draft}


@router.delete("/drafts/{draft_id}")
def api_delete_draft(draft_id: str) -> Dict[str, Any]:
    ok = db.delete_draft(draft_id)
    if not ok:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"deleted": True}


@router.post("/drafts/{draft_id}/publish")
def api_publish_draft(draft_id: str) -> Dict[str, Any]:
    try:
        return publisher_service.publish_draft(draft_id, source="webui", wait=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/drafts/{draft_id}/reject")
def api_reject_draft(draft_id: str) -> Dict[str, Any]:
    draft = db.update_draft(draft_id, {"status": "rejected"})
    if not draft:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"draft": draft}


# ---- Tasks ----

@router.get("/tasks")
def api_list_tasks(status: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
    return {"items": db.list_tasks(limit=limit, status=status)}


@router.get("/tasks/{task_id}")
def api_get_task(task_id: str) -> Dict[str, Any]:
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"task": task}


# ---- MCP Calls History & Progress ----

@router.get("/mcp-calls")
def api_list_mcp_calls(
    status: Optional[str] = None,
    tool_name: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
) -> Dict[str, Any]:
    data = db.list_mcp_calls(status=status, tool_name=tool_name, limit=limit)
    # 附带关联任务的实时进度与最近日志，方便前端直接透明展示
    for item in data["items"]:
        tid = item.get("related_task_id")
        if tid:
            task = db.get_task(tid)
            if task:
                item["related_task"] = {
                    "id": task["id"],
                    "status": task["status"],
                    "progress": task["progress"],
                    "stage": task["stage"],
                    "error": task["error"],
                    "short_url": (task.get("result") or {}).get("shortUrl"),
                    "logs": task.get("logs") or [],
                }
                # 如果 MCP 调用本身已返回（如 wait_result=False 异步提交），但后台任务仍在运行，同步反映任务进度
                if task["status"] in ("queued", "running"):
                    item["progress"] = task["progress"]
                    item["stage"] = task["stage"]
    return data


@router.get("/mcp-calls/{call_id}")
def api_get_mcp_call(call_id: str) -> Dict[str, Any]:
    item = db.get_mcp_call(call_id)
    if not item:
        raise HTTPException(status_code=404, detail="MCP 调用记录不存在")
    if item.get("related_task_id"):
        item["related_task"] = db.get_task(item["related_task_id"])
    return {"call": item}


@router.delete("/mcp-calls")
def api_clear_mcp_calls() -> Dict[str, Any]:
    deleted = db.clear_finished_mcp_calls()
    return {"deleted": deleted}


# ---- Posts ----

@router.get("/posts")
def api_list_posts(
    account_id: Optional[str] = None,
    page_size: int = Query(10, ge=1, le=50),
    current_page: int = Query(1, ge=1),
    userpage_type: int = 3,
) -> Dict[str, Any]:
    try:
        return publisher_service.list_posts(
            account_id=account_id,
            page_size=page_size,
            current_page=current_page,
            userpage_type=userpage_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/posts/visible")
def api_update_post_visible(req: PostVisibleUpdateRequest) -> Dict[str, Any]:
    try:
        return publisher_service.update_post_visible(
            export_id=req.export_id,
            visible_type=req.visible_type,
            account_id=req.account_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/posts/short-link")
def api_get_post_short_link(req: PostShortLinkRequest) -> Dict[str, Any]:
    try:
        return publisher_service.get_post_short_link(
            export_id=req.export_id,
            nonce_id=req.nonce_id,
            account_id=req.account_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---- Helper Tools ----

@router.get("/tools/locations")
def api_search_locations(query: str, account_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        return publisher_service.search_location(query=query, account_id=account_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/tools/bgm")
def api_search_bgm(
    query: str = "",
    type_: int = 104,
    page_size: int = 20,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        return publisher_service.search_bgm(
            query=query,
            type_=type_,
            page_size=page_size,
            account_id=account_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/tools/declarations")
def api_get_declarations(account_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        return publisher_service.get_declaration_options(account_id=account_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---- Settings & MCP Config ----

@router.get("/settings")
def api_get_settings() -> Dict[str, Any]:
    return {"settings": db.get_settings()}


@router.patch("/settings")
def api_update_settings(req: SettingsUpdateRequest) -> Dict[str, Any]:
    return {"settings": db.update_settings(req.model_dump(exclude_unset=True))}


@router.get("/mcp-config")
def api_get_mcp_config() -> Dict[str, Any]:
    venv_python = BASE_DIR / ".venv" / "bin" / "python"
    python_exec = str(venv_python) if venv_python.exists() else sys.executable
    http_url = f"http://{HOST}:{PORT}/mcp"

    codex_stdio_toml = f"""[mcp_servers.wx_video_pub]
command = "{python_exec}"
args = ["-m", "app.mcp_stdio"]
cwd = "{BASE_DIR}"
"""

    codex_http_toml = f"""[mcp_servers.wx_video_pub]
url = "{http_url}"
"""

    claude_json = {
        "mcpServers": {
            "wx-video-pub": {
                "command": python_exec,
                "args": ["-m", "app.mcp_stdio"],
                "cwd": str(BASE_DIR),
            }
        }
    }

    return {
        "http_url": http_url,
        "python_executable": python_exec,
        "project_dir": str(BASE_DIR),
        "codex_stdio_toml": codex_stdio_toml,
        "codex_http_toml": codex_http_toml,
        "codex_cli_add_stdio": f'codex mcp add wx_video_pub -- "{python_exec}" -m app.mcp_stdio',
        "codex_cli_add_http": f'codex mcp add wx_video_pub --url "{http_url}"',
        "json_config": claude_json,
    }
