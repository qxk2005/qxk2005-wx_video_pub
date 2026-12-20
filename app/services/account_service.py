import base64
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

from channels_publisher import ChannelsPublisher, ts_ms

from app import db
from app.config import BASE_DIR, QR_DIR, ensure_dirs

WX_OAUTH_APPID = "wx20d84d087938fd46"
WX_OAUTH_REDIRECT = "https%3A%2F%2Fchannels.weixin.qq.com%2Fplatform%2Foauth-callback.html%3Fdark%3D1"
WX_OAUTH_REDIRECT_RAW = "https://channels.weixin.qq.com/platform/oauth-callback.html?dark=1"
WX_FAST_LOGIN_PORTS = (14013, 14014, 14015, 13013, 13014, 13015)
DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
MAX_CONCURRENT_HTTP_SESSIONS = 3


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


def _decode_qr_and_render_ascii(png_bytes: bytes, fallback_text: str = "") -> Tuple[str, str]:
    """解码二维码内容并渲染为紧凑的终端 Unicode 字符画二维码。"""
    qr_text = fallback_text.strip()
    qr_ascii = ""
    if not qr_text:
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


def _merge_cookie_strings(original_cookie: str, session_cookies: Any) -> str:
    """将服务端响应中刷新的 Set-Cookie 合并到原有 Cookie 字符串中。"""
    jar: Dict[str, str] = {}
    for part in (original_cookie or "").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                jar[k.strip()] = v.strip()
    updated = False
    for c in session_cookies:
        if c.name and c.value is not None and jar.get(c.name) != c.value:
            jar[c.name] = c.value
            updated = True
    if not updated:
        return original_cookie.strip()
    return "; ".join(f"{k}={v}" for k, v in jar.items() if v)


def verify_cookie(cookie: str) -> Dict[str, Any]:
    """校验 Cookie 有效性并返回账号信息（同时返回可能被服务端刷新的 Cookie）。"""
    pub = ChannelsPublisher(cookie=cookie.strip())
    data = pub.auth_data()
    finder_username, nickname, avatar_url = _extract_profile_from_auth(data)
    if not finder_username and not nickname:
        raise RuntimeError("Cookie 校验未获取到有效视频号账号信息，请确认已登录视频号助手")
    refreshed_cookie = _merge_cookie_strings(cookie, pub.session.cookies)
    return {
        "valid": True,
        "finder_username": finder_username,
        "nickname": nickname,
        "avatar_url": avatar_url,
        "refreshed_cookie": refreshed_cookie,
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
        cookie = info.get("refreshed_cookie") or cookie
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
    """在线校验指定（或默认）账号 Cookie 是否仍然有效，并自动写回可能刷新的 Cookie。"""
    acc = db.get_account(account_id, include_cookie=True)
    if not acc:
        raise ValueError("未找到视频号账号，请先在 WebUI 或通过 MCP 扫码/快捷登录")

    checked_at = db.now_iso()
    try:
        info = verify_cookie(acc["cookie"])
        refreshed = info.get("refreshed_cookie")
        patch: Dict[str, Any] = {
            "finder_username": info["finder_username"] or acc["finder_username"],
            "nickname": info["nickname"] or acc["nickname"],
            "avatar_url": info["avatar_url"] or acc["avatar_url"],
            "name": acc["name"] if acc["name"] != "微信视频号账号" else (info["nickname"] or acc["name"]),
            "status": "valid",
            "last_checked_at": checked_at,
        }
        if refreshed and refreshed != acc["cookie"]:
            patch["cookie"] = refreshed
        updated = db.update_account_fields(acc["id"], **patch)
        return {"valid": True, "account": updated, "message": "登录态有效"}
    except Exception as exc:
        updated = db.update_account_fields(
            acc["id"],
            status="expired",
            last_checked_at=checked_at,
        )
        return {"valid": False, "account": updated, "message": f"登录态已失效或校验失败: {exc}"}


def _build_channels_cookie_string(sess: requests.Session) -> str:
    """从 requests.Session 提取去重后的标准 Cookie 字符串。"""
    jar: Dict[str, str] = {}
    for c in sess.cookies:
        if c.name and c.value is not None:
            jar[c.name] = c.value
    return "; ".join(f"{k}={v}" for k, v in jar.items() if v)


def _exchange_oauth_code_and_save(
    sess: requests.Session,
    wx_code: str,
    *,
    account_id: Optional[str] = None,
    name: Optional[str] = None,
    is_default: bool = False,
) -> Dict[str, Any]:
    """使用微信 OAuth code 调用视频号助手接口换取 Cookie、绑定视频号并验证入库。"""

    def _common_auth_body(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        b: Dict[str, Any] = {
            "timestamp": str(ts_ms()),
            "_log_finder_uin": "",
            "_log_finder_id": "",
            "rawKeyBuff": None,
            "pluginSessionId": None,
            "scene": 7,
            "reqScene": 7,
        }
        if extra:
            b.update(extra)
        return b

    auth_headers = {
        "Referer": "https://channels.weixin.qq.com/login.html",
        "Origin": "https://channels.weixin.qq.com",
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "X-WECHAT-UIN": "0000000000",
    }

    r_oauth = sess.post(
        "https://channels.weixin.qq.com/cgi-bin/mmfinderassistant-bin/auth/auth_with_oauth",
        json=_common_auth_body({"oauthCode": wx_code}),
        headers=auth_headers,
        timeout=15,
    )
    r_oauth.raise_for_status()
    oauth_json = r_oauth.json()
    if oauth_json.get("errCode", 0) != 0:
        raise RuntimeError(f"auth_with_oauth 失败: {oauth_json}")

    r_list = sess.post(
        "https://channels.weixin.qq.com/cgi-bin/mmfinderassistant-bin/auth/auth_finder_list",
        json=_common_auth_body(),
        headers=auth_headers,
        timeout=15,
    )
    r_list.raise_for_status()
    list_json = r_list.json()
    if list_json.get("errCode", 0) != 0:
        raise RuntimeError(f"auth_finder_list 失败: {list_json}")

    finder_list: List[Dict[str, Any]] = (list_json.get("data") or {}).get("finderList") or []
    if not finder_list:
        raise RuntimeError("当前微信账号下未找到可用的视频号，请确认已开通视频号")

    preferred_username = ""
    if account_id:
        existing_acc = db.get_account(account_id)
        if existing_acc:
            preferred_username = existing_acc.get("finder_username") or ""

    chosen: Optional[Dict[str, Any]] = None
    if preferred_username:
        for item in finder_list:
            if item.get("finderUsername") == preferred_username:
                chosen = item
                break
    if chosen is None:
        for item in finder_list:
            if item.get("spamFlag") != 1:
                chosen = item
                break
    if chosen is None:
        chosen = finder_list[0]

    chosen_username = chosen.get("finderUsername") or ""
    if not chosen_username:
        raise RuntimeError(f"视频号列表中缺少 finderUsername: {chosen}")

    r_bind = sess.post(
        "https://channels.weixin.qq.com/cgi-bin/mmfinderassistant-bin/auth/login_finder",
        json=_common_auth_body({"finderUsername": chosen_username}),
        headers=auth_headers,
        timeout=15,
    )
    r_bind.raise_for_status()
    bind_json = r_bind.json()
    if bind_json.get("errCode", 0) != 0:
        raise RuntimeError(f"login_finder 失败: {bind_json}")

    cookie_str = _build_channels_cookie_string(sess)
    if "sessionid=" not in cookie_str:
        raise RuntimeError("登录响应未返回 sessionid Cookie，请重试")

    info = verify_cookie(cookie_str)
    cookie_str = info.get("refreshed_cookie") or cookie_str
    target_id = account_id
    if not target_id and info["finder_username"]:
        existing = db.find_account_by_finder_username(info["finder_username"])
        if existing:
            target_id = existing["id"]

    display_name = (
        (name or "").strip()
        or info["nickname"]
        or chosen.get("nickname")
        or info["finder_username"]
        or "微信视频号账号"
    )
    return db.upsert_account(
        account_id=target_id,
        name=display_name,
        cookie=cookie_str,
        finder_username=info["finder_username"] or chosen_username,
        nickname=info["nickname"] or chosen.get("nickname") or "",
        avatar_url=info["avatar_url"] or chosen.get("headImgUrl") or "",
        is_default=is_default,
        status="valid",
        last_checked_at=db.now_iso(),
    )


def probe_mac_fast_login() -> Optional[Dict[str, Any]]:
    """探测本机已登录的桌面微信快登服务（14013~14015 / 13013~13015）。"""
    headers = {
        "Origin": "https://open.weixin.qq.com",
        "Referer": "https://open.weixin.qq.com/",
        "User-Agent": DESKTOP_UA,
    }
    payload = {
        "apiname": "qrconnectchecklogin",
        "jsdata": {
            "appid": WX_OAUTH_APPID,
            "scope": "snsapi_login",
            "redirect_uri": WX_OAUTH_REDIRECT_RAW,
            "state": "",
        },
    }
    for port in WX_FAST_LOGIN_PORTS:
        try:
            r = requests.post(
                f"https://localhost.weixin.qq.com:{port}/api/check-login",
                json=payload,
                headers=headers,
                timeout=2.5,
            )
            if r.status_code == 200:
                data = r.json()
                if data.get("errcode") == 0 and (data.get("jsdata") or {}).get("authorize_uuid"):
                    jsdata = data["jsdata"]
                    return {
                        "port": port,
                        "authorize_uuid": jsdata["authorize_uuid"],
                        "nickname": jsdata.get("nickname") or "",
                        "headimgurl": jsdata.get("headimgurl") or "",
                    }
        except Exception:
            continue
    return None


class CookieKeepAliveManager:
    """后台定时保活管理器：定期调用 auth_data 维持视频号 sessionid 活跃并写回服务端刷新的 Cookie。"""

    def __init__(self) -> None:
        self._interval_minutes = int(os.environ.get("WX_VIDEO_PUB_KEEPALIVE_MINUTES", "30"))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._last_run_at: Optional[str] = None
        self._last_summary: Dict[str, Any] = {"checked": 0, "valid": 0, "expired": 0}

    def start(self) -> None:
        if self._interval_minutes <= 0:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="cookie-keepalive", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._interval_minutes > 0,
                "interval_minutes": self._interval_minutes,
                "last_run_at": self._last_run_at,
                "last_summary": dict(self._last_summary),
            }

    def run_once(self) -> Dict[str, Any]:
        accounts = db.list_accounts(include_cookie=False)
        checked = 0
        valid_cnt = 0
        expired_cnt = 0
        for acc in accounts:
            # 已明确失效的账号不再无意义轮询，等用户重新登录后恢复保活
            if acc.get("status") == "expired":
                expired_cnt += 1
                continue
            checked += 1
            try:
                res = check_account_status(acc["id"])
                if res.get("valid"):
                    valid_cnt += 1
                else:
                    expired_cnt += 1
            except Exception:
                expired_cnt += 1
        summary = {"checked": checked, "valid": valid_cnt, "expired": expired_cnt}
        with self._lock:
            self._last_run_at = db.now_iso()
            self._last_summary = summary
        return self.get_status()

    def _loop(self) -> None:
        # 启动后先等 60 秒再执行首次保活，避免拖慢冷启动
        if self._stop_event.wait(60):
            return
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception:
                pass
            if self._stop_event.wait(self._interval_minutes * 60):
                break


class LoginSessionManager:
    """视频号登录管理器：
    - mode='http'（默认）：纯 HTTP 官方 OAuth 扫码登录（0.5s 出码、零 Chrome 依赖、最多 3 个并行会话）
    - mode='fast'：Mac 桌面微信免扫码一键快登（本机微信端口触发手机/桌面确认，单手机无需扫码）
    - mode='browser'：Playwright 浏览器弹窗登录（兜底）
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._procs: Dict[str, subprocess.Popen[str]] = {}

    def _terminate_proc(self, sid: str) -> None:
        with self._lock:
            proc = self._procs.pop(sid, None)
        if not proc:
            return
        try:
            if proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except Exception:
                        proc.kill()
        except Exception:
            pass

    def _cleanup_excess_sessions(self, mode: str) -> None:
        with self._lock:
            active = [
                (v.get("created_ts", 0.0), k)
                for k, v in self._sessions.items()
                if v.get("mode") == mode and v.get("status") in ("starting", "waiting_scan", "scanned")
            ]
        active.sort()
        limit = MAX_CONCURRENT_HTTP_SESSIONS - 1 if mode == "http" else 0
        while len(active) > limit:
            _, old_sid = active.pop(0)
            self.cancel_session(old_sid)

    def start_session(
        self,
        *,
        account_id: Optional[str] = None,
        name: Optional[str] = None,
        is_default: bool = False,
        timeout_seconds: int = 180,
        headless: bool = True,
        mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        actual_mode = mode if mode in ("http", "fast", "browser") else ("http" if headless else "browser")
        self._cleanup_excess_sessions(actual_mode)

        sid = uuid.uuid4().hex[:12]
        init_msg = {
            "http": "正在获取微信登录二维码，请稍候...",
            "fast": "正在连接本机桌面微信发起一键快捷登录...",
            "browser": "正在启动浏览器，请稍候...",
        }[actual_mode]

        session_state: Dict[str, Any] = {
            "session_id": sid,
            "mode": actual_mode,
            "status": "starting",
            "headless": actual_mode != "browser",
            "message": init_msg,
            "qr_ready": False,
            "qr_image_path": None,
            "qr_image_url": f"/api/accounts/login/{sid}/qr",
            "qr_image_base64": None,
            "qr_text": "",
            "qr_ascii": "",
            "fast_login_nickname": "",
            "account": None,
            "error": None,
            "cancelled": False,
            "created_ts": time.time(),
            "created_at": db.now_iso(),
        }
        with self._lock:
            self._sessions[sid] = session_state

        if actual_mode == "http":
            target = self._run_http_oauth_login
            args: Tuple[Any, ...] = (sid, account_id, name, is_default, timeout_seconds)
        elif actual_mode == "fast":
            target = self._run_mac_fast_login
            args = (sid, account_id, name, is_default, timeout_seconds)
        else:
            target = self._run_browser_subprocess
            args = (sid, account_id, name, is_default, timeout_seconds, False)

        threading.Thread(target=target, args=args, daemon=True).start()
        return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str, include_qr_data: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return None
            hidden = {"cancelled", "created_ts"}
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

    def wait_for_qr_ready(self, session_id: str, timeout: float = 20.0) -> Optional[Dict[str, Any]]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.get_session(session_id, include_qr_data=True)
            if not s:
                return None
            if s.get("qr_ready") or s["status"] in ("succeeded", "failed", "cancelled"):
                return s
            time.sleep(0.15)
        self.cancel_session(session_id)
        return self.get_session(session_id, include_qr_data=True)

    def wait_for_login_update(self, session_id: str, wait_seconds: int = 0) -> Optional[Dict[str, Any]]:
        wait_sec = max(0, min(int(wait_seconds), 60))
        deadline = time.time() + wait_sec
        while True:
            s = self.get_session(session_id, include_qr_data=False)
            if not s:
                return None
            if s["status"] in ("succeeded", "failed", "cancelled") or time.time() >= deadline:
                return s
            time.sleep(0.5)

    def cancel_session(self, session_id: str) -> bool:
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return False
            s["cancelled"] = True
            if s["status"] in ("starting", "waiting_scan", "scanned"):
                s["status"] = "cancelled"
                s["message"] = "已取消登录"
        self._terminate_proc(session_id)
        return True

    def _update(self, sid: str, **kwargs: Any) -> None:
        with self._lock:
            if sid in self._sessions:
                self._sessions[sid].update(kwargs)

    def _is_cancelled(self, sid: str) -> bool:
        with self._lock:
            s = self._sessions.get(sid)
            return bool(s and s.get("cancelled"))

    # ---- 模式 1：纯 HTTP 微信官方扫码登录 ----

    def _run_http_oauth_login(
        self,
        sid: str,
        account_id: Optional[str],
        name: Optional[str],
        is_default: bool,
        timeout_seconds: int,
    ) -> None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": DESKTOP_UA})

        try:
            qrconnect_url = (
                f"https://open.weixin.qq.com/connect/qrconnect"
                f"?appid={WX_OAUTH_APPID}"
                f"&scope=snsapi_login"
                f"&redirect_uri={WX_OAUTH_REDIRECT}"
                f"&state=&login_type=jssdk&self_redirect=true"
                f"&style=white&stylelite=1"
            )
            r_page = sess.get(
                qrconnect_url,
                headers={"Referer": "https://channels.weixin.qq.com/login.html"},
                timeout=15,
            )
            r_page.raise_for_status()
            m_uuid = re.search(r"/connect/qrcode/([A-Za-z0-9_-]+)", r_page.text)
            if not m_uuid:
                raise RuntimeError("未能从微信登录页提取二维码 uuid")
            qr_uuid = m_uuid.group(1)

            r_img = sess.get(
                f"https://open.weixin.qq.com/connect/qrcode/{qr_uuid}",
                headers={"Referer": qrconnect_url},
                timeout=15,
            )
            r_img.raise_for_status()
            png_bytes = r_img.content
            if not png_bytes or len(png_bytes) < 200:
                raise RuntimeError("下载的微信登录二维码图片异常")

            ensure_dirs()
            qr_file = QR_DIR / f"{sid}.png"
            qr_file.write_bytes(png_bytes)
            qr_b64 = base64.b64encode(png_bytes).decode("ascii")
            confirm_url = f"https://open.weixin.qq.com/connect/confirm?uuid={qr_uuid}"
            qr_text, qr_ascii = _decode_qr_and_render_ascii(png_bytes, fallback_text=confirm_url)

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

            deadline = time.time() + timeout_seconds
            last_code: Optional[int] = None
            wx_code = ""

            while time.time() < deadline:
                if self._is_cancelled(sid):
                    return

                lp_url = f"https://lp.open.weixin.qq.com/connect/l/qrconnect?uuid={qr_uuid}&_={ts_ms()}"
                if last_code is not None:
                    lp_url += f"&last={last_code}"

                try:
                    r_lp = sess.get(lp_url, headers={"Referer": qrconnect_url}, timeout=28)
                    body = r_lp.text
                except requests.Timeout:
                    continue
                except Exception:
                    time.sleep(1.0)
                    continue

                if self._is_cancelled(sid):
                    return

                m_err = re.search(r"wx_errcode\s*=\s*(\d+)", body)
                m_code = re.search(r"wx_code\s*=\s*['\"]([^'\"]*)['\"]", body)
                errcode = int(m_err.group(1)) if m_err else 408
                code_val = m_code.group(1) if m_code else ""

                if errcode == 408:
                    continue
                elif errcode == 404:
                    last_code = 404
                    self._update(
                        sid,
                        status="scanned",
                        message="微信已扫码，请在手机上点击确认登录...",
                    )
                    continue
                elif errcode == 405 and code_val:
                    wx_code = code_val
                    break
                elif errcode == 403:
                    self._update(sid, status="cancelled", message="你已在手机上取消本次登录")
                    return
                elif errcode == 402:
                    self._update(
                        sid,
                        status="failed",
                        error="登录二维码已过期，请重新获取",
                        message="登录二维码已过期",
                    )
                    return
                else:
                    time.sleep(1.0)

            if not wx_code:
                self._update(
                    sid,
                    status="failed",
                    error="扫码登录超时，请重新获取二维码",
                    message="扫码登录超时",
                )
                return

            self._update(sid, status="scanned", message="手机已确认，正在换取视频号登录态...")
            saved = _exchange_oauth_code_and_save(
                sess,
                wx_code,
                account_id=account_id,
                name=name,
                is_default=is_default,
            )
            self._update(
                sid,
                status="succeeded",
                message=f"登录成功：{saved['nickname'] or saved['name']}",
                account=saved,
            )
        except Exception as exc:
            if not self._is_cancelled(sid):
                self._update(
                    sid,
                    status="failed",
                    error=str(exc),
                    message=f"扫码登录失败: {exc}",
                )

    # ---- 模式 2：Mac 桌面微信免扫码一键快登 ----

    def _run_mac_fast_login(
        self,
        sid: str,
        account_id: Optional[str],
        name: Optional[str],
        is_default: bool,
        timeout_seconds: int,
    ) -> None:
        try:
            probe = probe_mac_fast_login()
            if not probe:
                raise RuntimeError(
                    "未检测到已登录的本机桌面微信客户端（localhost.weixin.qq.com:14013~14015 均不可达），"
                    "请先在 Mac 上打开并登录微信客户端，或改用扫码登录"
                )

            port = probe["port"]
            auth_uuid = probe["authorize_uuid"]
            wx_nick = probe.get("nickname") or ""

            self._update(
                sid,
                status="waiting_scan",
                fast_login_nickname=wx_nick,
                message=(
                    f"已向本机微信「{wx_nick}」发起一键登录授权请求，"
                    "请在微信弹出的确认窗口或手机微信中点击「允许/确认登录」..."
                ),
            )

            headers = {
                "Origin": "https://open.weixin.qq.com",
                "Referer": "https://open.weixin.qq.com/",
                "User-Agent": DESKTOP_UA,
            }
            payload = {
                "apiname": "qrconnectfastauthorize",
                "jsdata": {
                    "data": json.dumps({"x": 100, "y": 100}),
                    "appid": WX_OAUTH_APPID,
                    "scope": "snsapi_login",
                    "redirect_uri": WX_OAUTH_REDIRECT_RAW,
                    "state": "",
                    "authorize_uuid": auth_uuid,
                },
            }

            r_auth = requests.post(
                f"https://localhost.weixin.qq.com:{port}/api/authorize",
                json=payload,
                headers=headers,
                timeout=max(30, timeout_seconds),
            )
            r_auth.raise_for_status()
            if self._is_cancelled(sid):
                return

            auth_json = r_auth.json()
            errcode = auth_json.get("errcode")
            if errcode == 10050:
                self._update(sid, status="cancelled", message="已拒绝本次一键登录请求")
                return
            if errcode == 10046:
                self._update(
                    sid,
                    status="failed",
                    error="一键登录授权超时（authorize_uuid 已过期），请重试",
                    message="一键登录超时，请重试",
                )
                return
            if errcode != 0:
                raise RuntimeError(f"一键登录授权失败 (errcode={errcode}): {auth_json}")

            redirect_url = (auth_json.get("jsdata") or {}).get("redirect_url") or ""
            qs = parse_qs(urlparse(redirect_url).query)
            wx_code = (qs.get("code") or [""])[0]
            if not wx_code:
                raise RuntimeError(f"授权成功但未返回 oauth code: {auth_json}")

            self._update(sid, status="scanned", message="授权已确认，正在换取视频号登录态...")
            sess = requests.Session()
            sess.headers.update({"User-Agent": DESKTOP_UA})
            saved = _exchange_oauth_code_and_save(
                sess,
                wx_code,
                account_id=account_id,
                name=name,
                is_default=is_default,
            )
            self._update(
                sid,
                status="succeeded",
                message=f"一键登录成功：{saved['nickname'] or saved['name']}",
                account=saved,
            )
        except Exception as exc:
            if not self._is_cancelled(sid):
                self._update(
                    sid,
                    status="failed",
                    error=str(exc),
                    message=f"一键登录失败: {exc}",
                )

    # ---- 模式 3（备用）：Playwright 浏览器弹窗登录 ----

    def _run_browser_subprocess(
        self,
        sid: str,
        account_id: Optional[str],
        name: Optional[str],
        is_default: bool,
        timeout_seconds: int,
        headless: bool,
    ) -> None:
        cmd = [
            sys.executable,
            "-m",
            "app.services.qr_login_worker",
            "--session-id",
            sid,
            "--timeout",
            str(timeout_seconds),
        ]
        if account_id:
            cmd.extend(["--account-id", account_id])
        if name:
            cmd.extend(["--name", name])
        if is_default:
            cmd.append("--is-default")
        if headless:
            cmd.append("--headless")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            with self._lock:
                self._procs[sid] = proc

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue

                ev_type = ev.get("type")
                if ev_type == "qr_ready":
                    self._update(
                        sid,
                        qr_ready=True,
                        qr_image_path=ev.get("qr_image_path"),
                        qr_image_base64=ev.get("qr_image_base64"),
                        qr_text=ev.get("qr_text", ""),
                        qr_ascii=ev.get("qr_ascii", ""),
                        status="waiting_scan",
                        message=ev.get("message", "登录二维码已就绪，请使用微信扫码并确认登录..."),
                    )
                elif ev_type == "status":
                    self._update(
                        sid,
                        status=ev.get("status", "waiting_scan"),
                        message=ev.get("message", ""),
                    )
                elif ev_type == "succeeded":
                    self._update(
                        sid,
                        status="succeeded",
                        message=ev.get("message", "登录成功"),
                        account=ev.get("account"),
                    )
                elif ev_type == "cancelled":
                    self._update(
                        sid,
                        status="cancelled",
                        message=ev.get("message", "已取消扫码登录"),
                    )
                elif ev_type == "failed":
                    self._update(
                        sid,
                        status="failed",
                        error=ev.get("error"),
                        message=ev.get("message", "扫码登录失败"),
                    )

            rc = proc.wait(timeout=5)
            stderr_tail = ""
            try:
                if proc.stderr:
                    stderr_tail = proc.stderr.read().strip()[-400:]
            except Exception:
                pass

            cur = self.get_session(sid)
            if cur and cur["status"] in ("starting", "waiting_scan", "scanned") and not self._is_cancelled(sid):
                self._update(
                    sid,
                    status="failed",
                    error=stderr_tail or f"登录子进程异常退出 (exit={rc})",
                    message="扫码登录子进程异常退出，请重试",
                )
        except Exception as exc:
            if not self._is_cancelled(sid):
                self._update(
                    sid,
                    status="failed",
                    error=str(exc),
                    message=f"扫码登录异常: {exc}",
                )
        finally:
            self._terminate_proc(sid)


login_manager = LoginSessionManager()
keepalive_manager = CookieKeepAliveManager()
