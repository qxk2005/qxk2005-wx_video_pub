"""独立扫码登录子进程：脱离 TTY 并与主服务进程隔离，支持安全强杀进程组，彻底避免 Playwright 卡死与僵尸进程。"""

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import db
from app.config import QR_DIR, ensure_dirs
from app.services.account_service import _decode_qr_and_render_ascii, verify_cookie


def emit(event: dict[str, Any]) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def try_capture_qr(sid: str, page: Any, context: Any, last_qr_src: str) -> str:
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
                emit(
                    {
                        "type": "qr_ready",
                        "qr_image_path": str(qr_file),
                        "qr_image_base64": qr_b64,
                        "qr_text": qr_text,
                        "qr_ascii": qr_ascii,
                        "message": "登录二维码已就绪，请使用微信扫码并确认登录...",
                    }
                )
                return qr_src
    except Exception:
        pass
    return last_qr_src


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--account-id", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--is-default", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    sid = args.session_id
    account_id = args.account_id or None
    name = args.name or None
    is_default = bool(args.is_default)
    headless = bool(args.headless)
    timeout_seconds = args.timeout

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        emit({"type": "failed", "error": f"未安装 playwright: {exc}", "message": "缺少 Playwright 依赖"})
        return

    try:
        with sync_playwright() as p:
            browser = None
            launch_args = [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
            ]
            if headless:
                launch_args.append("--disable-gpu")

            last_launch_err = ""
            for launch_kwargs in (
                {"channel": "chrome", "headless": headless, "timeout": 15000, "args": launch_args},
                {"headless": headless, "timeout": 15000, "args": launch_args},
            ):
                try:
                    browser = p.chromium.launch(**launch_kwargs)
                    break
                except Exception as exc:
                    last_launch_err = str(exc)
                    continue

            if browser is None:
                emit(
                    {
                        "type": "failed",
                        "error": f"无法启动浏览器: {last_launch_err}",
                        "message": "浏览器启动失败，请确认本机已安装 Chrome 或运行 playwright install chromium",
                    }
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
                # 拦截微信桌面端本地快登探测，强制标准二维码扫码模式并发起 lp.open.weixin.qq.com 长轮询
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
                    timeout=25000,
                )

                if not headless:
                    emit(
                        {
                            "type": "status",
                            "status": "waiting_scan",
                            "message": "浏览器已打开，请使用微信扫描二维码登录视频号助手...",
                        }
                    )

                deadline = time.time() + timeout_seconds
                last_verify_ts = 0.0
                last_qr_src = ""
                notified_scanned = False

                while time.time() < deadline:
                    active_pages = [pg for pg in context.pages if not pg.is_closed()]
                    if not active_pages:
                        emit({"type": "cancelled", "message": "浏览器窗口已关闭，登录中止"})
                        return
                    page = active_pages[-1]

                    last_qr_src = try_capture_qr(sid, page, context, last_qr_src)

                    if not notified_scanned:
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
                                        notified_scanned = True
                                        emit(
                                            {
                                                "type": "status",
                                                "status": "scanned",
                                                "message": "微信已扫码，请在手机上点击确认登录...",
                                            }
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
                            emit(
                                {
                                    "type": "succeeded",
                                    "message": f"登录成功：{saved['nickname'] or saved['name']}",
                                    "account": saved,
                                }
                            )
                            return
                        except Exception:
                            pass

                    try:
                        page.wait_for_timeout(800)
                    except Exception:
                        time.sleep(0.8)

                emit({"type": "failed", "error": "扫码登录超时，请重试", "message": "扫码登录超时"})
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        emit({"type": "failed", "error": str(exc), "message": f"扫码登录异常: {exc}"})


if __name__ == "__main__":
    main()
