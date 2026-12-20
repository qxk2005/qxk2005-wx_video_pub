import functools
import inspect
import json
import os
import time
from typing import Any, Callable, Dict, List, Optional, Union

from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent

from app import db
from app.config import HOST, PORT
from app.services import account_service, publisher_service

db.init_db()

mcp = MCPServer(
    name="wx-video-pub",
    instructions=(
        "微信视频号发布与管理 MCP 服务。"
        "你可以查询已登录的视频号账号、检查登录态、发布视频或图文、管理本地草稿箱、"
        "查看已发布作品列表、修改作品可见范围、获取作品短链，以及搜索位置和图文配乐。"
        "注意：如果用户在 WebUI 开启了“MCP 发布前需人工确认”安全模式，直接发布调用会自动保存为待确认草稿，"
        "需要提示用户前往 WebUI 审核并点击发布。"
    ),
)


def _current_transport() -> str:
    return os.environ.get("WX_VIDEO_PUB_MCP_TRANSPORT", "http")


def _extract_related_ids(result: Any) -> tuple[Optional[str], Optional[str], str]:
    """从工具返回值提取 (related_task_id, related_draft_id, stage_label)。"""
    if not isinstance(result, dict):
        return None, None, "执行完成"
    task_id = None
    draft_id = None
    stage = "执行完成"

    if isinstance(result.get("task"), dict):
        task_id = result["task"].get("id")
        task_status = result["task"].get("status")
        if task_status == "queued":
            stage = "已提交后台任务"
        elif task_status == "succeeded":
            stage = "发布成功"
        elif task_status == "failed":
            stage = "发布失败"

    if isinstance(result.get("draft"), dict):
        draft_id = result["draft"].get("id")
        if result.get("intercepted"):
            stage = "已拦截转待审核草稿"

    return task_id, draft_id, stage


def _sanitize_result_for_db(result: Any) -> Any:
    """将多模态返回值（含 ImageContent base64）转为轻量 JSON 存入历史记录。"""
    if isinstance(result, list) and any(isinstance(x, (TextContent, ImageContent)) for x in result):
        items = []
        for x in result:
            if isinstance(x, TextContent):
                items.append({"type": "text", "text": x.text[:2000]})
            elif isinstance(x, ImageContent):
                items.append(
                    {
                        "type": "image",
                        "mimeType": x.mime_type,
                        "data_length": len(x.data or ""),
                    }
                )
            else:
                items.append(str(x))
        return {"content": items}
    return result


def tracked_tool() -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """注册 MCP 工具并自动将每次调用的入参、实时进度、结果、耗时写入 SQLite。"""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(func)

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                bound = sig.bind_partial(*args, **kwargs)
                bound.apply_defaults()
                arguments = dict(bound.arguments)
            except Exception:
                arguments = dict(kwargs)

            t0 = time.monotonic()
            call_rec = db.create_mcp_call(
                tool_name=func.__name__,
                transport=_current_transport(),
                arguments=arguments,
                stage="开始执行",
            )
            call_id = call_rec["id"]
            publisher_service.set_current_mcp_call_id(call_id)
            try:
                res = func(*args, **kwargs)
                duration_ms = int((time.monotonic() - t0) * 1000)
                task_id, draft_id, stage = _extract_related_ids(res)
                # 如果同步发布任务失败，也在 MCP 调用记录中清晰体现
                call_status = "succeeded"
                call_error = None
                if isinstance(res, dict) and isinstance(res.get("task"), dict):
                    if res["task"].get("status") == "failed":
                        call_status = "failed"
                        call_error = res["task"].get("error") or "发布任务失败"

                db.update_mcp_call(
                    call_id,
                    status=call_status,
                    progress=100,
                    stage=stage,
                    result=_sanitize_result_for_db(res),
                    error=call_error,
                    related_task_id=task_id,
                    related_draft_id=draft_id,
                    duration_ms=duration_ms,
                    finished_at=db.now_iso(),
                )
                return res
            except Exception as exc:
                duration_ms = int((time.monotonic() - t0) * 1000)
                db.update_mcp_call(
                    call_id,
                    status="failed",
                    progress=100,
                    stage="调用异常",
                    error=str(exc),
                    duration_ms=duration_ms,
                    finished_at=db.now_iso(),
                )
                raise
            finally:
                publisher_service.set_current_mcp_call_id(None)

        return mcp.tool()(wrapper)

    return decorator


@tracked_tool()
def list_accounts() -> Dict[str, Any]:
    """列出已保存的所有微信视频号账号（含默认账号标识、昵称与登录状态）。"""
    return {"accounts": db.list_accounts(include_cookie=False)}


@tracked_tool()
def check_account_status(account_id: Optional[str] = None) -> Dict[str, Any]:
    """在线校验指定（或默认）视频号账号的 Cookie 登录态是否有效。"""
    return account_service.check_account_status(account_id)


@tracked_tool()
def start_login_qr(
    account_id: Optional[str] = None,
    name: Optional[str] = None,
    is_default: bool = False,
    include_ascii: bool = True,
) -> List[Union[TextContent, ImageContent]]:
    """通过纯 HTTP 官方 OAuth 扫码协议获取微信视频号高清登录二维码（无需启动浏览器，约 0.5 秒出码，最多支持 3 个扫码会话并行存活）。

    适合在 Codex 等智能体中直接展示二维码让用户使用微信扫码重新登录。
    扫码后请调用 `check_login_status(session_id, wait_seconds=30)` 等待并确认登录完成。

    参数:
    - account_id: 可选；传入则更新该已有账号的 Cookie（重新登录），不传则新增或按视频号自动匹配更新
    - name: 可选；自定义账号备注名
    - is_default: 是否设为默认账号
    - include_ascii: 是否在文本中附带终端 Unicode 字符画二维码（默认 True，方便纯终端客户端直接扫码）
    """
    session = account_service.login_manager.start_session(
        account_id=account_id,
        name=name,
        is_default=is_default,
        mode="http",
    )
    sid = session["session_id"]
    ready = account_service.login_manager.wait_for_qr_ready(sid, timeout=20.0)
    if not ready:
        raise RuntimeError("登录会话创建失败")
    if ready["status"] == "failed":
        raise RuntimeError(ready.get("error") or ready.get("message") or "获取登录二维码失败")
    if not ready.get("qr_ready") or not ready.get("qr_image_base64"):
        raise RuntimeError("等待登录二维码超时，请重试或检查网络连接")

    info = {
        "session_id": sid,
        "status": ready["status"],
        "message": ready["message"],
        "qr_image_path": ready.get("qr_image_path"),
        "qr_image_url": f"http://{HOST}:{PORT}{ready.get('qr_image_url')}",
        "next_step": f"请展示二维码让用户使用微信扫码并在手机上确认，然后调用 check_login_status(session_id='{sid}', wait_seconds=30) 确认登录完成。",
    }
    text_parts = [json.dumps(info, ensure_ascii=False, indent=2)]
    if include_ascii and ready.get("qr_ascii"):
        text_parts.append(
            "\n请直接原样展示以下二维码供用户微信扫码（请保持等宽字体不要修改换行）：\n```\n"
            + ready["qr_ascii"]
            + "\n```"
        )

    return [
        TextContent(type="text", text="\n".join(text_parts)),
        ImageContent(type="image", data=ready["qr_image_base64"], mimeType="image/png"),
    ]


@tracked_tool()
def check_login_status(session_id: str, wait_seconds: int = 20) -> Dict[str, Any]:
    """查询 `start_login_qr` 发起的扫码登录状态。

    参数:
    - session_id: `start_login_qr` 返回的会话 ID
    - wait_seconds: 可选长轮询等待秒数（0-60，默认 20 秒），用户扫码确认后会立即返回成功与新账号信息
    """
    session = account_service.login_manager.wait_for_login_update(session_id, wait_seconds=wait_seconds)
    if not session:
        raise ValueError(f"登录会话不存在或已过期: {session_id}")
    return {"session": session}


@tracked_tool()
def cancel_login_qr(session_id: str) -> Dict[str, Any]:
    """取消正在进行的扫码或一键登录会话。"""
    ok = account_service.login_manager.cancel_session(session_id)
    return {"cancelled": ok, "session_id": session_id}


@tracked_tool()
def start_fast_login(
    account_id: Optional[str] = None,
    name: Optional[str] = None,
    is_default: bool = False,
    wait_seconds: int = 20,
) -> Dict[str, Any]:
    """通过本机已登录的 Mac 桌面微信发起「免扫码一键快捷登录」（适合手里只有一部手机无法扫码的场景）。

    原理：调用本机桌面微信快捷授权端口触发确认弹窗，用户点击「允许/确认登录」后自动换取视频号 Cookie 并保存。
    若在 wait_seconds 内尚未完成确认，可继续调用 `check_login_status(session_id, wait_seconds=30)` 等待完成。

    参数:
    - account_id: 可选；传入则更新该已有账号的 Cookie
    - name: 可选；自定义账号备注名
    - is_default: 是否设为默认账号
    - wait_seconds: 发起后直接长轮询等待确认的秒数（0-60，默认 20 秒）
    """
    session = account_service.login_manager.start_session(
        account_id=account_id,
        name=name,
        is_default=is_default,
        mode="fast",
    )
    sid = session["session_id"]
    # 短暂等待探测完成，若 wait_seconds > 0 则长轮询等待确认
    updated = account_service.login_manager.wait_for_login_update(
        sid, wait_seconds=max(2, int(wait_seconds))
    )
    return {
        "session": updated,
        "next_step": (
            "已完成登录，可直接继续发布或查询作品。"
            if updated and updated.get("status") == "succeeded"
            else f"若尚未点击确认，请提示用户在微信弹出的授权提示中点击确认，再调用 check_login_status(session_id='{sid}', wait_seconds=30)。"
        ),
    }


@tracked_tool()
def publish_video(
    video_path: str,
    description: str = "",
    short_title: str = "",
    topics: Optional[List[str]] = None,
    cover_path: Optional[str] = None,
    location: Optional[str] = None,
    schedule: Optional[str] = None,
    wait_clip: bool = True,
    ai_generated: bool = True,
    declaration_tag_type: Optional[int] = None,
    repost_source: Optional[str] = None,
    original: bool = False,
    original_type: Optional[int] = None,
    account_id: Optional[str] = None,
    wait_result: bool = True,
) -> Dict[str, Any]:
    """发布视频到微信视频号（默认勾选「含AI生成内容」内容声明）。

    参数:
    - video_path: 本地 MP4 绝对路径或 http(s) 视频 URL
    - description: 视频文案描述（≤1000字）
    - short_title: 短标题（6-16字，可选）
    - topics: 话题标签列表，如 ["生活", "Vlog"]
    - cover_path: 封面图片本地路径或 URL（不传则自动从视频抽帧）
    - location: 位置关键词（如 "北京市" 或 "咖啡厅"），不传则不显示位置
    - schedule: 定时发布时间（如 "2026-12-20 18:00" 或 Unix 时间戳），不传则立即发布
    - wait_clip: 是否等待视频号裁剪完成（默认 True）
    - ai_generated: 是否勾选「含AI生成内容」声明（默认 True；如非AI内容可传 False 取消）
    - declaration_tag_type: 可选内容声明枚举，传入时覆盖 ai_generated（0=无需标注, 1=含AI生成内容, 2=营销广告, 3=虚构剧情, 5=自行拍摄, 7=转载, 8=个人观点）
    - repost_source: 当 declaration_tag_type=7(转载) 时的转载来源说明
    - original: 是否声明原创（默认 False）
    - original_type: 原创分类 ID（如 3=知识、24=生活，可用 get_declaration_options 查询全部 24 个分类）
    - account_id: 账号 ID，不传则使用默认账号
    - wait_result: 是否等待发布完成返回结果（False 则后台异步执行并返回 task_id）
    """
    return publisher_service.submit_video_publish(
        video_path=video_path,
        description=description,
        short_title=short_title,
        topics=topics or [],
        cover_path=cover_path,
        location=location,
        schedule=schedule,
        wait_clip=wait_clip,
        ai_generated=ai_generated,
        declaration_tag_type=declaration_tag_type,
        repost_source=repost_source,
        original=original,
        original_type=original_type,
        account_id=account_id,
        source="mcp",
        wait=wait_result,
    )


@tracked_tool()
def publish_images(
    image_paths: List[str],
    title: str,
    description: str = "",
    topics: Optional[List[str]] = None,
    location: Optional[str] = None,
    schedule: Optional[str] = None,
    music_id: Optional[str] = None,
    ai_generated: bool = True,
    declaration_tag_type: Optional[int] = None,
    repost_source: Optional[str] = None,
    original: bool = False,
    original_type: Optional[int] = None,
    account_id: Optional[str] = None,
    wait_result: bool = True,
) -> Dict[str, Any]:
    """发布图文到微信视频号（默认勾选「含AI生成内容」内容声明）。

    参数:
    - image_paths: 图片本地路径或 http(s) URL 列表（1-18张，JPEG/PNG）
    - title: 图文标题（必填，≤22字）
    - description: 正文描述（≤1000字）
    - topics: 话题标签列表
    - location: 位置关键词（可选）
    - schedule: 定时发布时间（可选）
    - music_id: 图文配乐的 listenId 或 musicSid（可用 search_bgm 查询）
    - ai_generated: 是否勾选「含AI生成内容」声明（默认 True；如非AI内容可传 False 取消）
    - declaration_tag_type: 可选内容声明枚举，传入时覆盖 ai_generated（0=无需标注, 1=含AI生成内容, 2=营销广告, 3=虚构剧情, 5=自行拍摄, 7=转载, 8=个人观点）
    - repost_source: 当 declaration_tag_type=7(转载) 时的转载来源说明
    - original: 是否声明原创（默认 False）
    - original_type: 原创分类 ID（可用 get_declaration_options 查询）
    - account_id: 账号 ID，不传则使用默认账号
    - wait_result: 是否等待发布完成返回结果
    """
    return publisher_service.submit_images_publish(
        image_paths=image_paths,
        title=title,
        description=description,
        topics=topics or [],
        location=location,
        schedule=schedule,
        music_id=music_id,
        ai_generated=ai_generated,
        declaration_tag_type=declaration_tag_type,
        repost_source=repost_source,
        original=original,
        original_type=original_type,
        account_id=account_id,
        source="mcp",
        wait=wait_result,
    )


@tracked_tool()
def create_draft(
    media_type: str,
    description: str = "",
    title: str = "",
    short_title: str = "",
    topics: Optional[List[str]] = None,
    video_path: Optional[str] = None,
    cover_path: Optional[str] = None,
    image_paths: Optional[List[str]] = None,
    location: Optional[str] = None,
    schedule: Optional[str] = None,
    music_id: Optional[str] = None,
    ai_generated: bool = True,
    declaration_tag_type: Optional[int] = None,
    repost_source: Optional[str] = None,
    original: bool = False,
    original_type: Optional[int] = None,
    account_id: Optional[str] = None,
    pending_approval: bool = False,
) -> Dict[str, Any]:
    """创建本地视频或图文草稿（默认勾选「含AI生成内容」声明，可在 WebUI 中预览和确认发布）。

    media_type 必须为 "video" 或 "images"。
    """
    if media_type not in ("video", "images"):
        raise ValueError("media_type 必须为 'video' 或 'images'")
    draft = db.create_draft(
        {
            "account_id": account_id,
            "media_type": media_type,
            "source": "mcp",
            "status": "pending_approval" if pending_approval else "draft",
            "title": title,
            "short_title": short_title,
            "description": description,
            "topics": topics or [],
            "video_path": video_path,
            "cover_path": cover_path,
            "image_paths": image_paths or [],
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
    return {"draft": draft}


@tracked_tool()
def list_drafts(status: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
    """查看本地草稿箱列表。status 可选：draft / pending_approval / published / failed / rejected。"""
    return {"drafts": db.list_drafts(status=status, limit=limit)}


@tracked_tool()
def publish_draft(draft_id: str, wait_result: bool = True) -> Dict[str, Any]:
    """发布指定的本地草稿。如果开启了 MCP 安全模式，则仅标记为待人工确认。"""
    return publisher_service.publish_draft(draft_id, source="mcp", wait=wait_result)


@tracked_tool()
def delete_draft(draft_id: str) -> Dict[str, Any]:
    """删除指定的本地草稿。"""
    return {"deleted": db.delete_draft(draft_id), "draft_id": draft_id}


@tracked_tool()
def list_posts(
    account_id: Optional[str] = None,
    page_size: int = 10,
    current_page: int = 1,
    userpage_type: int = 3,
) -> Dict[str, Any]:
    """查询视频号已发布作品列表（含作品 export_id、nonce_id、标题、可见范围与基础互动数据）。"""
    return publisher_service.list_posts(
        account_id=account_id,
        page_size=page_size,
        current_page=current_page,
        userpage_type=userpage_type,
    )


@tracked_tool()
def update_post_visibility(
    export_id: str,
    visible_type: int,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """修改已发布作品的可见范围。visible_type: 1=公开, 2=仅粉丝可见, 3=仅自己可见。"""
    if visible_type not in (1, 2, 3):
        raise ValueError("visible_type 必须为 1(公开)、2(仅粉丝) 或 3(仅自己)")
    return publisher_service.update_post_visible(
        export_id=export_id,
        visible_type=visible_type,
        account_id=account_id,
    )


@tracked_tool()
def get_post_short_link(
    export_id: str,
    nonce_id: str,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """获取已发布作品的微信短链（https://weixin.qq.com/sph/...）。"""
    return publisher_service.get_post_short_link(
        export_id=export_id,
        nonce_id=nonce_id,
        account_id=account_id,
    )


@tracked_tool()
def list_tasks(status: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
    """查询历史发布任务记录与状态。"""
    return {"tasks": db.list_tasks(limit=limit, status=status)}


@tracked_tool()
def get_task_status(task_id: str) -> Dict[str, Any]:
    """查询单个发布任务的实时进度、日志和最终结果。"""
    task = db.get_task(task_id)
    if not task:
        raise ValueError(f"任务不存在: {task_id}")
    return {"task": task}


@tracked_tool()
def search_location(query: str, account_id: Optional[str] = None) -> Dict[str, Any]:
    """搜索微信视频号支持的地理位置。"""
    return publisher_service.search_location(query=query, account_id=account_id)


@tracked_tool()
def search_bgm(
    query: str = "",
    type_: int = 104,
    page_size: int = 20,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """搜索或获取图文推荐配乐（BGM）。type_: 103=推荐, 104=关键词搜索, 3=收藏。"""
    return publisher_service.search_bgm(
        query=query,
        type_=type_,
        page_size=page_size,
        account_id=account_id,
    )


@tracked_tool()
def get_declaration_options(account_id: Optional[str] = None) -> Dict[str, Any]:
    """获取当前账号可用的内容声明选项（含 AI 生成内容、虚构剧情、个人观点、转载等）及原创声明分类列表。"""
    return publisher_service.get_declaration_options(account_id=account_id)
