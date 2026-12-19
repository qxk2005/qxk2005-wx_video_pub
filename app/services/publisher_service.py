import logging
import threading
import time
from typing import Any, Dict, List, Optional, Union

from channels_publisher import (
    ChannelsPublisher,
    logger as channels_logger,
)

from app import db

VISIBLE_NAMES = {
    1: "公开",
    2: "仅粉丝可见",
    3: "仅自己可见",
}

_mcp_call_ctx = threading.local()


def set_current_mcp_call_id(call_id: Optional[str]) -> None:
    _mcp_call_ctx.call_id = call_id


def get_current_mcp_call_id() -> Optional[str]:
    return getattr(_mcp_call_ctx, "call_id", None)


class _TaskLogHandler(logging.Handler):
    """捕获 channels_publisher 日志并同步更新当前任务的进度与日志。"""

    def __init__(self, task_id: str, thread_id: int, mcp_call_id: Optional[str] = None) -> None:
        super().__init__()
        self.task_id = task_id
        self.thread_id = thread_id
        self.mcp_call_id = mcp_call_id

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread_id:
            return
        msg = self.format(record)
        progress: Optional[int] = None
        stage: Optional[str] = None

        if "auth_data" in msg or "鉴权" in msg:
            progress, stage = 15, "账号鉴权中"
        elif "下载" in msg:
            progress, stage = 25, "下载远程媒体"
        elif "上传" in msg or "upload" in msg.lower():
            progress, stage = 45, "上传媒体文件"
        elif "裁剪" in msg or "clip" in msg.lower():
            progress, stage = 70, "等待视频号裁剪"
        elif "post_create" in msg or "发表" in msg or "发布" in msg:
            progress, stage = 88, "提交作品发布"
        elif "短链" in msg or "shortUrl" in msg:
            progress, stage = 95, "解析作品短链"

        db.update_task(
            self.task_id,
            progress=progress,
            stage=stage,
            log_message=msg,
            log_level=record.levelname,
        )
        if self.mcp_call_id and (progress is not None or stage is not None):
            db.update_mcp_call(
                self.mcp_call_id,
                progress=progress,
                stage=stage,
                related_task_id=self.task_id,
            )


def _get_publisher(account_id: Optional[str] = None) -> tuple[Dict[str, Any], ChannelsPublisher]:
    acc = db.get_account(account_id, include_cookie=True)
    if not acc:
        raise ValueError("未找到可用的视频号账号，请先在 WebUI 中扫码登录或添加 Cookie")
    return acc, ChannelsPublisher(cookie=acc["cookie"])


def _execute_task(task_id: str, mcp_call_id: Optional[str] = None) -> Dict[str, Any]:
    task = db.get_task(task_id)
    if not task:
        raise ValueError(f"任务不存在: {task_id}")

    payload = task["payload"]
    media_type = task["media_type"]
    draft_id = task.get("draft_id")
    account_id = task.get("account_id")

    db.update_task(
        task_id,
        status="running",
        progress=10,
        stage="初始化发布器",
        log_message="开始执行发布任务",
    )
    if mcp_call_id:
        db.update_mcp_call(
            mcp_call_id,
            progress=12,
            stage="初始化发布器",
            related_task_id=task_id,
        )
    if draft_id:
        db.update_draft(draft_id, {"status": "publishing", "published_task_id": task_id})

    handler = _TaskLogHandler(task_id, threading.get_ident(), mcp_call_id=mcp_call_id)
    handler.setFormatter(logging.Formatter("%(message)s"))
    channels_logger.addHandler(handler)
    if channels_logger.level == logging.NOTSET or channels_logger.level > logging.INFO:
        channels_logger.setLevel(logging.INFO)

    try:
        acc, pub = _get_publisher(account_id)
        db.update_task(
            task_id,
            progress=12,
            stage="校验账号",
            log_message=f"使用账号：{acc.get('nickname') or acc.get('name')} ({acc['id']})",
        )

        if media_type == "video":
            result = pub.publish(
                video_path=payload["video_path"],
                description=payload.get("description", ""),
                short_title=payload.get("short_title", ""),
                topics=payload.get("topics") or None,
                cover_path=payload.get("cover_path") or None,
                location=payload.get("location"),
                schedule=payload.get("schedule"),
                wait_clip=bool(payload.get("wait_clip", True)),
                ai_generated=bool(payload.get("ai_generated", True)),
                declaration_tag_type=payload.get("declaration_tag_type"),
                repost_source=payload.get("repost_source"),
                original=bool(payload.get("original", False)),
                original_type=payload.get("original_type"),
            )
        elif media_type == "images":
            result = pub.publish_images(
                image_paths=payload["image_paths"],
                title=payload["title"],
                description=payload.get("description", ""),
                topics=payload.get("topics") or None,
                location=payload.get("location"),
                schedule=payload.get("schedule"),
                music_id=payload.get("music_id") or None,
                ai_generated=bool(payload.get("ai_generated", True)),
                declaration_tag_type=payload.get("declaration_tag_type"),
                repost_source=payload.get("repost_source"),
                original=bool(payload.get("original", False)),
                original_type=payload.get("original_type"),
            )
        else:
            raise ValueError(f"不支持的媒体类型: {media_type}")

        summary = {
            "errCode": result.get("errCode", 0),
            "exportId": result.get("exportId") or (result.get("data") or {}).get("exportId"),
            "shortUrl": result.get("shortUrl"),
            "feedUrl": result.get("feedUrl"),
            "visibleType": result.get("visibleType"),
            "visibleName": result.get("visibleName"),
            "raw": result,
        }
        updated = db.update_task(
            task_id,
            status="succeeded",
            progress=100,
            stage="发布成功",
            result=summary,
            log_message=f"发布成功！短链：{summary.get('shortUrl') or '暂无'}",
        )
        if draft_id:
            db.update_draft(
                draft_id,
                {
                    "status": "published",
                    "published_task_id": task_id,
                    "publish_result": summary,
                },
            )
        return updated  # type: ignore[return-value]
    except Exception as exc:
        err_msg = str(exc)
        updated = db.update_task(
            task_id,
            status="failed",
            stage="发布失败",
            error=err_msg,
            log_message=f"发布失败: {err_msg}",
            log_level="ERROR",
        )
        if draft_id:
            db.update_draft(draft_id, {"status": "failed", "published_task_id": task_id})
        return updated  # type: ignore[return-value]
    finally:
        channels_logger.removeHandler(handler)


def submit_video_publish(
    *,
    video_path: str,
    description: str = "",
    short_title: str = "",
    topics: Optional[List[str]] = None,
    cover_path: Optional[str] = None,
    location: Optional[Union[str, bool, Dict[str, Any]]] = None,
    schedule: Optional[Union[str, int, float]] = None,
    wait_clip: bool = True,
    ai_generated: bool = True,
    declaration_tag_type: Optional[int] = None,
    repost_source: Optional[str] = None,
    original: bool = False,
    original_type: Optional[int] = None,
    account_id: Optional[str] = None,
    draft_id: Optional[str] = None,
    source: str = "webui",
    wait: bool = False,
) -> Dict[str, Any]:
    """提交视频发布。若来自 MCP 且开启安全模式，则拦截转为待确认草稿。"""
    settings = db.get_settings()
    if source == "mcp" and settings.get("require_approval_for_mcp"):
        draft = db.create_draft(
            {
                "account_id": account_id,
                "media_type": "video",
                "source": "mcp",
                "status": "pending_approval",
                "short_title": short_title,
                "description": description,
                "topics": topics or [],
                "video_path": video_path,
                "cover_path": cover_path,
                "location": location,
                "schedule": schedule,
                "wait_clip": wait_clip,
                "ai_generated": ai_generated,
                "declaration_tag_type": declaration_tag_type,
                "repost_source": repost_source,
                "original": original,
                "original_type": original_type,
            }
        )
        return {
            "intercepted": True,
            "mode": "pending_approval",
            "message": "已开启“MCP 发布前需人工确认”安全模式，该视频已保存为待确认草稿，请用户在 WebUI 草稿箱中审核并点击发布。",
            "draft": draft,
        }

    acc = db.get_account(account_id)
    if not acc:
        raise ValueError("未找到可用的视频号账号，请先在 WebUI 中扫码登录或添加 Cookie")

    payload = {
        "video_path": video_path,
        "description": description,
        "short_title": short_title,
        "topics": topics or [],
        "cover_path": cover_path,
        "location": location,
        "schedule": schedule,
        "wait_clip": wait_clip,
        "ai_generated": ai_generated,
        "declaration_tag_type": declaration_tag_type,
        "repost_source": repost_source,
        "original": original,
        "original_type": original_type,
    }
    task = db.create_task(
        account_id=acc["id"],
        draft_id=draft_id,
        media_type="video",
        source=source,
        payload=payload,
    )

    mcp_call_id = get_current_mcp_call_id()
    if mcp_call_id:
        db.update_mcp_call(mcp_call_id, related_task_id=task["id"], stage="已创建视频发布任务", progress=12)

    if wait:
        finished = _execute_task(task["id"], mcp_call_id=mcp_call_id)
        return {"intercepted": False, "mode": "published", "task": finished}

    threading.Thread(target=_execute_task, args=(task["id"], mcp_call_id), daemon=True).start()
    return {"intercepted": False, "mode": "queued", "task": task}


def submit_images_publish(
    *,
    image_paths: List[str],
    title: str,
    description: str = "",
    topics: Optional[List[str]] = None,
    location: Optional[Union[str, bool, Dict[str, Any]]] = None,
    schedule: Optional[Union[str, int, float]] = None,
    music_id: Optional[str] = None,
    ai_generated: bool = True,
    declaration_tag_type: Optional[int] = None,
    repost_source: Optional[str] = None,
    original: bool = False,
    original_type: Optional[int] = None,
    account_id: Optional[str] = None,
    draft_id: Optional[str] = None,
    source: str = "webui",
    wait: bool = False,
) -> Dict[str, Any]:
    """提交图文发布。若来自 MCP 且开启安全模式，则拦截转为待确认草稿。"""
    settings = db.get_settings()
    if source == "mcp" and settings.get("require_approval_for_mcp"):
        draft = db.create_draft(
            {
                "account_id": account_id,
                "media_type": "images",
                "source": "mcp",
                "status": "pending_approval",
                "title": title,
                "description": description,
                "topics": topics or [],
                "image_paths": image_paths,
                "location": location,
                "schedule": schedule,
                "music_id": music_id,
                "ai_generated": ai_generated,
                "declaration_tag_type": declaration_tag_type,
                "repost_source": repost_source,
                "original": original,
                "original_type": original_type,
            }
        )
        return {
            "intercepted": True,
            "mode": "pending_approval",
            "message": "已开启“MCP 发布前需人工确认”安全模式，该图文已保存为待确认草稿，请用户在 WebUI 草稿箱中审核并点击发布。",
            "draft": draft,
        }

    acc = db.get_account(account_id)
    if not acc:
        raise ValueError("未找到可用的视频号账号，请先在 WebUI 中扫码登录或添加 Cookie")

    payload = {
        "image_paths": image_paths,
        "title": title,
        "description": description,
        "topics": topics or [],
        "location": location,
        "schedule": schedule,
        "music_id": music_id,
        "ai_generated": ai_generated,
        "declaration_tag_type": declaration_tag_type,
        "repost_source": repost_source,
        "original": original,
        "original_type": original_type,
    }
    task = db.create_task(
        account_id=acc["id"],
        draft_id=draft_id,
        media_type="images",
        source=source,
        payload=payload,
    )

    mcp_call_id = get_current_mcp_call_id()
    if mcp_call_id:
        db.update_mcp_call(mcp_call_id, related_task_id=task["id"], stage="已创建视频发布任务", progress=12)

    if wait:
        finished = _execute_task(task["id"], mcp_call_id=mcp_call_id)
        return {"intercepted": False, "mode": "published", "task": finished}

    threading.Thread(target=_execute_task, args=(task["id"], mcp_call_id), daemon=True).start()
    return {"intercepted": False, "mode": "queued", "task": task}


def publish_draft(
    draft_id: str,
    *,
    source: str = "webui",
    wait: bool = False,
) -> Dict[str, Any]:
    draft = db.get_draft(draft_id)
    if not draft:
        raise ValueError(f"草稿不存在: {draft_id}")

    settings = db.get_settings()
    if source == "mcp" and settings.get("require_approval_for_mcp"):
        updated = db.update_draft(draft_id, {"status": "pending_approval"})
        return {
            "intercepted": True,
            "mode": "pending_approval",
            "message": "已开启“MCP 发布前需人工确认”安全模式，草稿已标记为待确认，请用户在 WebUI 中点击发布。",
            "draft": updated,
        }

    if draft["media_type"] == "video":
        if not draft.get("video_path"):
            raise ValueError("视频草稿缺少 video_path")
        return submit_video_publish(
            video_path=draft["video_path"],
            description=draft.get("description", ""),
            short_title=draft.get("short_title", ""),
            topics=draft.get("topics") or [],
            cover_path=draft.get("cover_path"),
            location=draft.get("location"),
            schedule=draft.get("schedule"),
            wait_clip=bool(draft.get("wait_clip", True)),
            ai_generated=bool(draft.get("ai_generated", True)),
            declaration_tag_type=draft.get("declaration_tag_type"),
            repost_source=draft.get("repost_source"),
            original=bool(draft.get("original", False)),
            original_type=draft.get("original_type"),
            account_id=draft.get("account_id"),
            draft_id=draft_id,
            source=source,
            wait=wait,
        )
    elif draft["media_type"] == "images":
        if not draft.get("image_paths"):
            raise ValueError("图文草稿缺少 image_paths")
        if not draft.get("title"):
            raise ValueError("图文草稿缺少 title")
        return submit_images_publish(
            image_paths=draft["image_paths"],
            title=draft["title"],
            description=draft.get("description", ""),
            topics=draft.get("topics") or [],
            location=draft.get("location"),
            schedule=draft.get("schedule"),
            music_id=draft.get("music_id"),
            ai_generated=bool(draft.get("ai_generated", True)),
            declaration_tag_type=draft.get("declaration_tag_type"),
            repost_source=draft.get("repost_source"),
            original=bool(draft.get("original", False)),
            original_type=draft.get("original_type"),
            account_id=draft.get("account_id"),
            draft_id=draft_id,
            source=source,
            wait=wait,
        )
    raise ValueError(f"不支持的草稿类型: {draft['media_type']}")


def list_posts(
    *,
    account_id: Optional[str] = None,
    page_size: int = 10,
    current_page: int = 1,
    userpage_type: int = 3,
) -> Dict[str, Any]:
    acc, pub = _get_publisher(account_id)
    data = pub.post_list(
        page_size=page_size,
        current_page=current_page,
        userpage_type=userpage_type,
    )
    raw_items = data.get("list") or []
    items: List[Dict[str, Any]] = []
    for item in raw_items:
        desc = item.get("desc") or {}
        medias = desc.get("media") or []
        first_media = medias[0] if medias else {}
        newlife = desc.get("finderNewlifeDesc") or {}
        short_titles = desc.get("shortTitle") or []
        short_title = ""
        if isinstance(short_titles, list) and short_titles:
            first_st = short_titles[0]
            short_title = first_st.get("shortTitle", "") if isinstance(first_st, dict) else str(first_st)
        elif isinstance(short_titles, str):
            short_title = short_titles

        visible_type = item.get("visibleType")
        if visible_type is None:
            visible_type = item.get("visible_type")
        visible_name = VISIBLE_NAMES.get(int(visible_type), "未知") if visible_type is not None else "未知"

        items.append(
            {
                "export_id": item.get("exportId") or item.get("objectId") or "",
                "nonce_id": str(item.get("objectNonceId") or item.get("nonceId") or ""),
                "title": newlife.get("richTextTitle") or short_title or "",
                "description": desc.get("description") or "",
                "media_type": first_media.get("mediaType") or desc.get("mediaType"),
                "cover_url": first_media.get("coverUrl") or first_media.get("thumbUrl") or first_media.get("url") or "",
                "create_time": item.get("createTime"),
                "visible_type": visible_type,
                "visible_name": visible_name,
                "read_count": item.get("readCount", 0),
                "like_count": item.get("likeCount", 0),
                "comment_count": item.get("commentCount", 0),
                "forward_count": item.get("forwardCount", 0),
                "fav_count": item.get("favCount", 0),
            }
        )
    return {
        "account_id": acc["id"],
        "account_name": acc.get("nickname") or acc.get("name"),
        "total_count": data.get("totalCount", len(items)),
        "current_page": current_page,
        "page_size": page_size,
        "items": items,
    }


def update_post_visible(
    *,
    export_id: str,
    visible_type: int,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    acc, pub = _get_publisher(account_id)
    res = pub.update_visible(export_id=export_id, visible_type=visible_type)
    return {
        "account_id": acc["id"],
        "export_id": export_id,
        "visible_type": visible_type,
        "visible_name": VISIBLE_NAMES.get(int(visible_type), "未知"),
        "result": res,
    }


def get_post_short_link(
    *,
    export_id: str,
    nonce_id: str,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    acc, pub = _get_publisher(account_id)
    short_url = pub.get_object_short_link(export_id=export_id, nonce_id=nonce_id)
    return {
        "account_id": acc["id"],
        "export_id": export_id,
        "short_url": short_url,
    }


def search_location(
    *,
    query: str,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    acc, pub = _get_publisher(account_id)
    data = pub.search_location(query=query)
    items = data.get("addressList") or data.get("list") or []
    return {
        "account_id": acc["id"],
        "query": query,
        "items": items[:20],
    }


def search_bgm(
    *,
    query: str = "",
    type_: int = 104,
    page_size: int = 20,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    acc, pub = _get_publisher(account_id)
    actual_type = type_ if query or type_ != 104 else 103
    data = pub.get_bgm_list(type_=actual_type, query=query, page_size=page_size)
    raw_items = data.get("items") or []
    items = []
    for it in raw_items:
        listen = it.get("listenItem") or {}
        playable = listen.get("playableInfo") or {}
        music_info = listen.get("musicInfo") or {}
        items.append(
            {
                "listen_id": playable.get("listenId") or listen.get("listenId") or "",
                "music_sid": listen.get("musicSid") or "",
                "name": music_info.get("songName") or listen.get("title") or listen.get("name") or "",
                "singer": music_info.get("singer") or listen.get("author") or "",
                "duration": music_info.get("duration") or playable.get("duration"),
                "cover_url": music_info.get("albumPicUrl") or listen.get("cover") or "",
            }
        )
    return {
        "account_id": acc["id"],
        "query": query,
        "type": actual_type,
        "items": items,
    }


def get_declaration_options(account_id: Optional[str] = None) -> Dict[str, Any]:
    """获取当前账号可用的内容声明选项（含 AI 生成内容）及原创声明分类列表。"""
    acc, pub = _get_publisher(account_id)
    auth = pub.auth_data()
    tag_data = pub.get_object_tag_list(source=1)
    tags = [
        {
            "tag_type": t.get("tagType"),
            "tag_name": t.get("tagName") or "",
            "preview_name": t.get("previewTagName") or "",
        }
        for t in (tag_data.get("tags") or [])
    ]
    original_categories = [
        {
            "original_type": it.get("originalType"),
            "display_name": it.get("displayName") or "",
            "support_media_types": it.get("supportMediaTypes") or [],
        }
        for it in ((auth.get("originInfo") or {}).get("items") or [])
    ]
    return {
        "account_id": acc["id"],
        "default_ai_generated": True,
        "content_declarations": tags,
        "original_categories": original_categories,
    }
