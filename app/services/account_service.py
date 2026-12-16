import threading
import time
import uuid
from typing import Any, Dict, Optional, Tuple

from channels_publisher import ChannelsPublisher

from app import db


def _extract_profile_from_auth(auth_data: Dict[str, Any]) -> Tuple[str, str, str]:
    """从 auth_data 返回中提取 (finder_username, nickname, avatar_url)。"""
    finder = auth_data.get("finderUser") or {}
    user_attr = auth_data.get("userAttr") or {}
    if not finder and auth_data.get("finderList"):
        finder = auth_data["finderList"][0] or {}

    finder_username = (
        finder.get("finderUsername")
        or user_attr.get("finderUsername")
        or auth_data.get("finderUsername")
        or ""
    )
    nickname = (
        finder.get("nickname")
        or user_attr.get("nickname")
        or auth_data.get("nickname")
        or ""
    )
    avatar_url = (
        finder.get("headImgUrl")
        or finder.get("avatarUrl")
        or user_attr.get("headImgUrl")
        or ""
    )
    return str(finder_username), str(nickname), str(avatar_url)


def verify_cookie(cookie: str) -> Dict[str, Any]:
    """校验 Cookie 有效性并返回账号信息。"""
    pub = ChannelsPublisher(cookie=cookie.strip())
    data = pub.auth_data()
    finder_username, nickname, avatar_url = _extract_profile_from_auth(data)
    if not finder_username and not nickname:
        raise RuntimeError("Cookie 校验未获取到有效视频号账号信息，请确认已登录视频号助手")
    return {
        "valid": True,
        "finder_username": finder_username,
        "nickname": nickname,
        "avatar_url": avatar_url,
        "raw": data,
    }


def add_or_update_account_by_cookie(
    *,
    cookie: str,
    name: Optional[str] = None,
    is_default: bool = False,
    account_id: Optional[str] = None,
) -> Dict[str, Any]:
    """通过 Cookie 添加或更新账号，并自动尝试验证账号信息。"""
    cookie = cookie.strip()
    finder_username = ""
    nickname = ""
    avatar_url = ""
    status = "unknown"
    checked_at = db.now_iso()

    try:
        info = verify_cookie(cookie)
        finder_username = info["finder_username"]
        nickname = info["nickname"]
        avatar_url = info["avatar_url"]
        status = "valid"
    except Exception:
        status = "expired"

    if not account_id and finder_username:
        existing = db.find_account_by_finder_username(finder_username)
        if existing:
            account_id = existing["id"]

    display_name = (name or "").strip() or nickname or finder_username or "微信视频号账号"
    return db.upsert_account(
        account_id=account_id,
        name=display_name,
        cookie=cookie,
        finder_username=finder_username,
        nickname=nickname,
        avatar_url=avatar_url,
        is_default=is_default,
        status=status,
        last_checked_at=checked_at,
    )


def check_account_status(account_id: Optional[str] = None) -> Dict[str, Any]:
    """在线校验指定（或默认）账号 Cookie 是否仍然有效。"""
    acc = db.get_account(account_id, include_cookie=True)
    if not acc:
        raise ValueError("未找到视频号账号，请先在 WebUI 中扫码登录或添加 Cookie")

    checked_at = db.now_iso()
    try:
        info = verify_cookie(acc["cookie"])
        updated = db.update_account_fields(
            acc["id"],
            finder_username=info["finder_username"] or acc["finder_username"],
            nickname=info["nickname"] or acc["nickname"],
            avatar_url=info["avatar_url"] or acc["avatar_url"],
            name=acc["name"] if acc["name"] != "微信视频号账号" else (info["nickname"] or acc["name"]),
            status="valid",
            last_checked_at=checked_at,
        )
        return {"valid": True, "account": updated, "message": "登录态有效"}
    except Exception as exc:
        updated = db.update_account_fields(
            acc["id"],
            status="expired",
            last_checked_at=checked_at,
        )
        return {"valid": False, "account": updated, "message": f"登录态已失效或校验失败: {exc}"}


class PlaywrightLoginManager:
    """使用 Playwright 弹出可视化浏览器窗口辅助扫码登录，自动抓取 Cookie。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def start_session(
        self,
        *,
        account_id: Optional[str] = None,
        name: Optional[str] = None,
        is_default: bool = False,
        timeout_seconds: int = 180,
    ) -> Dict[str, Any]:
        sid = uuid.uuid4().hex[:12]
        session_state: Dict[str, Any] = {
            "session_id": sid,
            "status": "starting",
            "message": "正在启动浏览器，请稍候...",
            "account": None,
            "error": None,
            "cancelled": False,
            "created_at": db.now_iso(),
        }
        with self._lock:
            self._sessions[sid] = session_state

        t = threading.Thread(
            target=self._run_login_flow,
            args=(sid, account_id, name, is_default, timeout_seconds),
            daemon=True,
        )
        t.start()
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return None
            return {k: v for k, v in s.items() if k != "cancelled"}

    def cancel_session(self, session_id: str) -> bool:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return False
            s["cancelled"] = True
            if s["status"] in ("starting", "waiting_scan"):
                s["status"] = "cancelled"
                s["message"] = "已取消扫码登录"
            return True

    def _update(self, sid: str, **kwargs: Any) -> None:
        with self._lock:
            if sid in self._sessions:
                self._sessions[sid].update(kwargs)

    def _is_cancelled(self, sid: str) -> bool:
        with self._lock:
            s = self._sessions.get(sid)
            return bool(s and s.get("cancelled"))

    def _run_login_flow(
        self,
        sid: str,
        account_id: Optional[str],
        name: Optional[str],
        is_default: bool,
        timeout_seconds: int,
    ) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            self._update(
                sid,
                status="failed",
                error=f"未安装 playwright: {exc}",
                message="缺少 Playwright 依赖，请先安装 playwright",
            )
            return

        try:
            with sync_playwright() as p:
                browser = None
                # 优先复用本机已安装的 Chrome，避免强制下载 Chromium
                for launch_kwargs in (
                    {"channel": "chrome", "headless": False},
                    {"headless": False},
                ):
                    try:
                        browser = p.chromium.launch(**launch_kwargs)
                        break
                    except Exception:
                        continue

                if browser is None:
                    self._update(
                        sid,
                        status="failed",
                        error="无法启动浏览器，请运行 `playwright install chromium` 或安装 Google Chrome",
                        message="浏览器启动失败",
                    )
                    return

                try:
                    context = browser.new_context(viewport={"width": 1180, "height": 820})
                    page = context.new_page()
                    page.goto("https://channels.weixin.qq.com/platform/login", wait_until="domcontentloaded", timeout=30000)

                    self._update(
                        sid,
                        status="waiting_scan",
                        message="浏览器已打开，请使用微信扫描二维码登录视频号助手...",
                    )

                    deadline = time.time() + timeout_seconds
                    last_verify_ts = 0.0

                    while time.time() < deadline:
                        if self._is_cancelled(sid):
                            return

                        if page.is_closed():
                            self._update(
                                sid,
                                status="cancelled",
                                message="浏览器窗口已关闭，登录中止",
                            )
                            return

                        cookies = context.cookies(["https://channels.weixin.qq.com"])
                        cookie_map = {c["name"]: c["value"] for c in cookies if c.get("value")}
                        has_session = bool(cookie_map.get("sessionid"))
                        current_url = page.url or ""
                        left_login_page = "/login" not in current_url and "channels.weixin.qq.com/platform" in current_url

                        if has_session and (left_login_page or time.time() - last_verify_ts >= 3.0):
                            last_verify_ts = time.time()
                            cookie_str = "; ".join(f"{k}={v}" for k, v in cookie_map.items())
                            try:
                                info = verify_cookie(cookie_str)
                                target_id = account_id
                                if not target_id and info["finder_username"]:
                                    existing = db.find_account_by_finder_username(info["finder_username"])
                                    if existing:
                                        target_id = existing["id"]

                                display_name = (
                                    (name or "").strip()
                                    or info["nickname"]
                                    or info["finder_username"]
                                    or "微信视频号账号"
                                )
                                saved = db.upsert_account(
                                    account_id=target_id,
                                    name=display_name,
                                    cookie=cookie_str,
                                    finder_username=info["finder_username"],
                                    nickname=info["nickname"],
                                    avatar_url=info["avatar_url"],
                                    is_default=is_default,
                                    status="valid",
                                    last_checked_at=db.now_iso(),
                                )
                                self._update(
                                    sid,
                                    status="succeeded",
                                    message=f"登录成功：{saved['nickname'] or saved['name']}",
                                    account=saved,
                                )
                                return
                            except Exception:
                                pass

                        time.sleep(1.0)

                    self._update(
                        sid,
                        status="failed",
                        error="扫码登录超时，请重试",
                        message="扫码登录超时",
                    )
                finally:
                    try:
                        browser.close()
                    except Exception:
                        pass
        except Exception as exc:
            self._update(
                sid,
                status="failed",
                error=str(exc),
                message=f"扫码登录异常: {exc}",
            )


login_manager = PlaywrightLoginManager()
