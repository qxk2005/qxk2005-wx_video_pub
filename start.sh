#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "未检测到 .venv，正在使用 uv 创建虚拟环境并安装依赖..."
  uv venv --python 3.13
  uv pip install -r requirements.txt
fi

if [ ! -f "frontend/dist/index.html" ]; then
  echo "未检测到前端构建产物，正在构建 frontend..."
  (cd frontend && npm install && npm run build)
fi

HOST="${WX_VIDEO_PUB_HOST:-127.0.0.1}"
PORT="${WX_VIDEO_PUB_PORT:-8765}"

echo "=========================================="
echo "微信视频号发布与管理平台已启动"
echo "WebUI 地址:        http://${HOST}:${PORT}"
echo "MCP (HTTP) 端点:   http://${HOST}:${PORT}/mcp"
echo "MCP (stdio) 命令:  $(pwd)/.venv/bin/python -m app.mcp_stdio"
echo "=========================================="

exec .venv/bin/python -m app.server
