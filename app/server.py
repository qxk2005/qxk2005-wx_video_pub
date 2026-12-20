"""FastAPI 主服务入口：同时提供 WebUI、REST API 和 Streamable HTTP MCP (/mcp)。"""

from contextlib import asynccontextmanager
import sys
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import db
from app.api.routes import router as api_router
from app.config import FRONTEND_DIST_DIR, HOST, PORT, ensure_dirs
from app.mcp_server import mcp
from app.services import account_service

# 创建 Streamable HTTP MCP ASGI 应用（直接处理 /mcp 路径，避免 mount 引起的 307 重定向）
mcp_http_app = mcp.streamable_http_app(streamable_http_path="/mcp")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ensure_dirs()
    db.init_db()
    account_service.keepalive_manager.start()
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        account_service.keepalive_manager.stop()


app = FastAPI(
    title="微信视频号发布与管理平台",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        f"http://{HOST}:{PORT}",
        f"http://localhost:{PORT}",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
for _route in mcp_http_app.routes:
    app.router.routes.append(_route)


if FRONTEND_DIST_DIR.exists() and (FRONTEND_DIST_DIR / "assets").exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="frontend-assets",
    )


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path == "api" or full_path.startswith("mcp"):
        raise HTTPException(status_code=404, detail="Not Found")
    index_file = FRONTEND_DIST_DIR / "index.html"
    if index_file.exists():
        # 若请求的是 dist 根目录下的静态文件（如 favicon.svg），直接返回
        candidate = (FRONTEND_DIST_DIR / full_path).resolve()
        if full_path and str(candidate).startswith(str(FRONTEND_DIST_DIR.resolve())) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(index_file))
    return HTMLResponse(
        "<h2>前端尚未构建</h2><p>请在 <code>frontend/</code> 目录执行 <code>npm install && npm run build</code>。</p>",
        status_code=200,
    )


def run() -> None:
    uvicorn.run("app.server:app", host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    run()
