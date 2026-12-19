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

import requests

from channels_publisher import ChannelsPublisher, ts_ms

from app import db
from app.config import BASE_DIR, QR_DIR, ensure_dirs

WX_OAUTH_APPID = "wx20d84d087938fd46"
WX_OAUTH_REDIRECT = "https%3A%2F%2Fchannels.weixin.qq.com%2Fplatform%2Foauth-callback.html%3Fdark%3D1"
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


def _build_channels_cookie_string(sess: requests.Session) -> str:
    """从 requests.Session 提取去重后的标准 Cookie 字符串。"""
    jar: Dict[str, str] = {}
    for c in sess.cookies:
        if c.name and c.value is not None:
            jar[c.name] = c.value
    return "; ".join(f"{k}={v}" for k, v in jar.items() if v)


class LoginSessionManager:
    """视频号扫码登录管理器：默认采用纯 HTTP 官方 OAuth 扫码协议（0.5s 出码、零 Chrome 依赖、支持最多 3 个并发会话），
    同时保留浏览器弹窗模式 (mode='browser') 作为兜底。"""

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
        """纯 HTTP 模式允许最多 3 个活跃会话并行（防止连续发码误杀上一张码）；浏览器弹窗模式只保留 1 个。"""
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
        # 兼容旧参数：显式 mode='browser' 或 headless=False(未指定mode) 时走浏览器弹窗，否则默认纯 HTTP
        actual_mode = mode if mode in ("http", "browser") else ("http" if headless else "browser")
        self._cleanup_excess_sessions(actual_mode)

        sid = uuid.uuid4().hex[:12]
        session_state: Dict[str, Any] = {
            "session_id": sid,
            "mode": actual_mode,
            "status": "starting",
            "headless": actual_mode == "http",
            "message": "正在获取微信登录二维码，请稍候..." if actual_mode == "http" else "正在启动浏览器，请稍候...",
            "qr_ready": False,
            "qr_image_path": None,
            "qr_image_url": f"/api/accounts/login/{sid}/qr",
            "qr_image_base64": None,
            "qr_text": "",
            "qr_ascii": "",
            "account": None,
            "error": None,
            "cancelled": False,
            "created_ts": time.time(),
            "created_at": db.now_iso(),
        }
        with self._lock:
            self._sessions[sid] = session_state

        if actual_mode == "http":
            t = threading.Thread(
                target=self._run_http_oauth_login,
                args=(sid, account_id, name, is_default, timeout_seconds),
                daemon=True,
            )
        else:
            t = threading.Thread(
                target=self._run_browser_subprocess,
                args=(sid, account_id, name, is_default, timeout_seconds, False),
                daemon=True,
            )
        t.start()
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
        """等待会话抓取到二维码或进入终态。"""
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
        """查询登录状态，可选长轮询等待直到登录成功/失败/取消或超时。"""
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
                s["message"] = "已取消扫码登录"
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

    # ---- 纯 HTTP 微信官方扫码登录核心流程 ----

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
            # 第 1 步：请求微信开放平台 qrconnect 获取 uuid 和 470x470 高清二维码 PNG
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

            # 第 2 步：长轮询 lp.open.weixin.qq.com 等待扫码与手机确认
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
                    r_lp = sess.get(
                        lp_url,
                        headers={"Referer": qrconnect_url},
                        timeout=28,
                    )
                    body = r_lp.text
                except requests.Timeout:
                    continue
                except Exception as exc:
                    time.sleep(1.0)
                    continue

                if self._is_cancelled(sid):
                    return

                m_err = re.search(r"wx_errcode\s*=\s*(\d+)", body)
                m_code = re.search(r"wx_code\s*=\s*['\"]([^'\"]*)['\"]", body)
                errcode = int(m_err.group(1)) if m_err else 408
                code_val = m_code.group(1) if m_code else ""

                if errcode == 408:
                    # 等待扫码
                    continue
                elif errcode == 404:
                    # 已扫码，等待手机点确认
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

            # 第 3 步：调用视频号助手 auth_with_oauth 换取基础登录态 Cookie
            self._update(sid, status="scanned", message="手机已确认，正在换取视频号登录态...")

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

            # 第 4 步：拉取名下视频号列表并绑定目标视频号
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

            # 若指定了已有 account_id，优先按其 finder_username 精确匹配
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
                # 优先选未封禁的第一个视频号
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

            # 整理最终 Cookie 并调用 auth_data() 校验入库
            cookie_str = _build_channels_cookie_string(sess)
            if "sessionid=" not in cookie_str:
                raise RuntimeError("登录响应未返回 sessionid Cookie，请重试")

            info = verify_cookie(cookie_str)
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
            saved = db.upsert_account(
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

    # ---- 备用：Playwright 浏览器弹窗登录子进程 ----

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
