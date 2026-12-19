import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from channels_publisher import ChannelsPublisher

from app import db
from app.config import BASE_DIR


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
    """使用独立进程组子进程运行 Playwright 扫码登录，支持强制回收进程组，彻底避免卡死与僵尸进程。"""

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

    def _cleanup_stale_sessions(self) -> None:
        """发起新登录前，自动终止所有仍在运行的旧扫码会话，避免多个浏览器堆积。"""
        with self._lock:
            active_sids = [
                k for k, v in self._sessions.items()
                if v.get("status") in ("starting", "waiting_scan", "scanned")
            ]
        for old_sid in active_sids:
            self.cancel_session(old_sid)

    def start_session(
        self,
        *,
        account_id: Optional[str] = None,
        name: Optional[str] = None,
        is_default: bool = False,
        timeout_seconds: int = 180,
        headless: bool = False,
    ) -> Dict[str, Any]:
        self._cleanup_stale_sessions()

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
            target=self._run_worker_subprocess,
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

    def wait_for_qr_ready(self, session_id: str, timeout: float = 25.0) -> Optional[Dict[str, Any]]:
        """等待会话抓取到二维码或进入终态；若超时则立即回收子进程防止僵尸残留。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.get_session(session_id, include_qr_data=True)
            if not s:
                return None
            if s.get("qr_ready") or s["status"] in ("succeeded", "failed", "cancelled"):
                return s
            time.sleep(0.25)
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

    def _run_worker_subprocess(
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


login_manager = PlaywrightLoginManager()
