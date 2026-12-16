"""独立 stdio 模式 MCP Server 入口，供 ChatGPT Codex CLI 等客户端直接启动。"""

import os
import sys
from pathlib import Path

os.environ.setdefault("WX_VIDEO_PUB_MCP_TRANSPORT", "stdio")

# 确保无论从哪个工作目录启动，都能正确导入项目根目录模块
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import db
from app.mcp_server import mcp


def run() -> None:
    db.init_db()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    run()
