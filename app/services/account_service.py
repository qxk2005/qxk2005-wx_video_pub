import base64
import io
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from channels_publisher import ChannelsPublisher

from app import db
from app.config import QR_DIR, ensure_dirs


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


def _decode_qr_and_render_ascii(png_bytes: bytes) -> Tuple[str, str]:
    """尝试用 OpenCV 解码二维码内容，并用 qrcode 渲染为紧凑的终端 Unicode 字符画二维码。"""
    qr_text = ""
    qr_ascii = ""
    try:
        import cv2
        import numpy as np

        arr = np.frombuffer(png_bytes, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            detector = cv2.QRCodeDetector()
            decoded, _, _ = detector.detectAndDecode(img)
            if decoded:
                qr_text = decoded.strip()
    except Exception:
        pass

    if qr_text:
        try:
            import qrcode

            qr = qrcode.QRCode(border=2, box_size=1)
            qr.add_data(qr_text)
            qr.make(fit=True)
            buf = io.StringIO()
            qr.print_ascii(out=buf, invert=True)
            qr_ascii = buf.getvalue().rstrip("\n")
        except Exception:
            pass

    return qr_text, qr_ascii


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
        raise ValueError("未找到视频号账号，请先在 WebUI 或通过 MCP start_login_qr 扫码登录")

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
    """使用 Playwright 辅助扫码登录（支持弹窗模式与无头提取二维码模式），自动抓取 Cookie。"""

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
        headless: bool = False,
    ) -> Dict[str, Any]:
        sid = uuid.uuid4().hex[:12]
        session_state: Dict[str, Any] = {
            "session_id": sid,
            "status": "starting",
            "headless": headless,
            "message": "正在启动浏览器获取登录二维码，请稍候...",
            "qr_ready": False,
            "qr_image_path": None,
            "qr_image_url": f"/api/accounts/login/{sid}/qr",
            "qr_image_base64": None,
            "qr_text": "",
            "qr_ascii": "",
            "account": None,
            "error": None,
            "cancelled": False,
            "created_at": db.now_iso(),
        }
        with self._lock:
            self._sessions[sid] = session_state

        t = threading.Thread(
            target=self._run_login_flow,
            args=(sid, account_id, name, is_default, timeout_seconds, headless),
            daemon=True,
        )
        t.start()
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str, include_qr_data: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return None
            hidden = {"cancelled"}
            if not include_qr_data:
                hidden.update({"qr_image_base64", "qr_ascii"})
            return {k: v for k, v in s.items() if k not in hidden}

    def get_qr_image_path(self, session_id: str) -> Optional[Path]:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s or not s.get("qr_image_path"):
                return None
            p = Path(s["qr_image_path"])
            return p if p.exists() else None

    def wait_for_qr_ready(self, session_id: str, timeout: float = 30.0) -> Optional[Dict[str, Any]]:
        """等待会话抓取到二维码或进入终态（succeeded/failed/cancelled）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.get_session(session_id, include_qr_data=True)
            if not s:
                return None
            if s.get("qr_ready") or s["status"] in ("succeeded", "failed", "cancelled"):
                return s
            time.sleep(0.3)
        return self.get_session(session_id, include_qr_data=True)

    def wait_for_login_update(self, session_id: str, wait_seconds: int = 0) -> Optional[Dict[str, Any]]:
        """查询登录状态，可选长轮询等待直到登录成功/失败/取消或超时。"""
        wait_sec = max(0, min(int(wait_seconds), 60))
        deadline = time.time() + wait_sec
        while True:
            s = self.get_session(session_id, include_qr_data=False)
            if not s:
                return None
            if s["status"] in ("succeeded", "failed", "cancelled") or time.time() >= deadline:
                return s
            time.sleep(0.8)

    def cancel_session(self, session_id: str) -> bool:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return False
            s["cancelled"] = True
            if s["status"] in ("starting", "waiting_scan", "scanned"):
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

    def _try_capture_qr(self, sid: str, page: Any, context: Any, last_qr_src: str) -> str:
        """从微信登录 iframe 提取原始二维码图片（470x470）并保存到本地。"""
        qr_src = ""
        for frame in page.frames:
            try:
                src = frame.evaluate(
                    """() => {
                        const imgs = Array.from(document.querySelectorAll('img.js_qrcode_img, img[src*="connect/qrcode"]'));
                        for (const img of imgs) {
                            if (img.src && img.src.includes('qrcode')) return img.src;
                        }
                        return '';
                    }"""
                )
                if src:
                    qr_src = str(src)
                    break
            except Exception:
                continue

        if not qr_src or qr_src == last_qr_src:
            return last_qr_src

        try:
            resp = context.request.get(qr_src, timeout=15000)
            if resp.ok:
                png_bytes = resp.body()
                if png_bytes and len(png_bytes) > 200:
                    ensure_dirs()
                    qr_file = QR_DIR / f"{sid}.png"
                    qr_file.write_bytes(png_bytes)
                    qr_b64 = base64.b64encode(png_bytes).decode("ascii")
                    qr_text, qr_ascii = _decode_qr_and_render_ascii(png_bytes)
                    self._update(
                        sid,
                        qr_ready=True,
                        qr_image_path=str(qr_file),
                        qr_image_base64=qr_b64,
                        qr_text=qr_text,
                        qr_ascii=qr_ascii,
                        status="waiting_scan",
                        message="登录二维码已就绪，请使用微信扫码并确认登录...",
                    )
                    return qr_src
        except Exception:
            pass
        return last_qr_src

    def _run_login_flow(
        self,
        sid: str,
        account_id: Optional[str],
        name: Optional[str],
        is_default: bool,
        timeout_seconds: int,
        headless: bool,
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
                for launch_kwargs in (
                    {"channel": "chrome", "headless": headless},
                    {"headless": headless},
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
                    context = browser.new_context(
                        viewport={"width": 1180, "height": 820},
                        user_agent=(
                            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0.0.0 Safari/537.36"
                        ),
                    )
                    # 拦截微信桌面端本地快登探测（localhost.weixin.qq.com:14013 等），
                    # 强制登录页进入标准二维码扫码模式并发起 lp.open.weixin.qq.com 长轮询
                    for pat in (
                        "*://localhost.weixin.qq.com:*/**",
                        "*://127.0.0.1:*/**",
                        "*://localhost:*/**",
                        "*://*.weixin.qq.com:140*/**",
                        "*://*.weixin.qq.com:130*/**",
                    ):
                        context.route(pat, lambda route: route.abort())

                    page = context.new_page()
                    page.goto(
                        "https://channels.weixin.qq.com/platform/login",
                        wait_until="domcontentloaded",
                        timeout=30000,
                    )

                    if not headless:
                        self._update(
                            sid,
                            status="waiting_scan",
                            message="浏览器已打开，请使用微信扫描二维码登录视频号助手...",
                        )

                    deadline = time.time() + timeout_seconds
                    last_verify_ts = 0.0
                    last_qr_src = ""

                    while time.time() < deadline:
                        if self._is_cancelled(sid):
                            return

                        active_pages = [pg for pg in context.pages if not pg.is_closed()]
                        if not active_pages:
                            self._update(
                                sid,
                                status="cancelled",
                                message="浏览器窗口已关闭，登录中止",
                            )
                            return
                        page = active_pages[-1]

                        # 抓取/更新二维码图片（无头与有头模式均支持）
                        last_qr_src = self._try_capture_qr(sid, page, context, last_qr_src)

                        # 检查是否已扫码等待手机确认（仅检查实际可见的 DOM 节点，避免命中隐藏模板文字）
                        for frame in page.frames:
                            if "qrconnect" in (frame.url or ""):
                                try:
                                    is_scanned = frame.evaluate(
                                        """() => {
                                            const nodes = Array.from(document.querySelectorAll('h4, p, div, span'));
                                            for (const el of nodes) {
                                                if (el.children.length > 0) continue;
                                                const txt = (el.textContent || '').trim();
                                                if (!txt) continue;
                                                if (txt.includes('扫描成功') || txt.includes('请在微信中点击确认')) {
                                                    const st = window.getComputedStyle(el);
                                                    if (st.display !== 'none' && st.visibility !== 'hidden' && el.offsetParent !== null) {
                                                        return true;
                                                    }
                                                }
                                            }
                                            return false;
                                        }"""
                                    )
                                    if is_scanned:
                                        self._update(
                                            sid,
                                            status="scanned",
                                            message="微信已扫码，请在手机上点击确认登录...",
                                        )
                                except Exception:
                                    pass

                        try:
                            cookies = context.cookies(["https://channels.weixin.qq.com"])
                        except Exception:
                            cookies = []

                        cookie_map = {c["name"]: c["value"] for c in cookies if c.get("value")}
                        has_session = bool(cookie_map.get("sessionid"))
                        current_url = page.url or ""
                        left_login_page = (
                            "/login" not in current_url
                            and "login.html" not in current_url
                            and "channels.weixin.qq.com/platform" in current_url
                        )

                        if has_session and (left_login_page or time.time() - last_verify_ts >= 2.0):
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

                        # 使用 wait_for_timeout 让 Playwright 事件循环持续处理路由与回调
                        try:
                            page.wait_for_timeout(800)
                        except Exception:
                            time.sleep(0.8)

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
