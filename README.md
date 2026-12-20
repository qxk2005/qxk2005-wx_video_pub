# 微信视频号发布与管理平台（WebUI + MCP Server）

基于 [视频号助手](https://channels.weixin.qq.com/platform) 网页接口实现的个人微信视频号发布与管理平台，提供**本地 WebUI 控制台**与**双模式 MCP Server**，方便直接用 **ChatGPT Codex** 等 AI 助手管理与发布个人视频号视频和图文。

> **免责声明**：本项目为非官方接口实现，仅供学习研究；使用风险自负。完整条款见 [DISCLAIMER.md](./DISCLAIMER.md)。

## 核心特性

- **现代 WebUI 控制台**（FastAPI + React + Tailwind CSS）：
  - **多账号管理 + Playwright 微信扫码登录**：点击扫码弹出浏览器窗口自动抓取 Cookie，也支持手动粘贴 Cookie、在线检测登录态与切换默认账号。
  - **视频 / 图文发布**：支持拖拽上传本地文件或填写本地路径 / http(s) URL、封面抽帧或自定义封面、话题标签、位置搜索、图文配乐（BGM）搜索、定时发布。
  - **本地草稿箱 & 安全审核**：支持草稿管理，并内置全局「MCP 发布前需人工确认」开关（开启后 Codex 直接发布会自动转为待确认草稿）。
  - **已发作品管理**：分页查看已发作品、修改可见范围（公开 / 仅粉丝 / 仅自己）、一键获取并复制微信短链（`https://weixin.qq.com/sph/...`）。
  - **后台异步任务与实时日志**：大视频上传与裁剪后台运行，WebUI 实时展示进度条与详细日志。
  - **MCP 调用历史与实时进度监控**：无论 Codex 通过 `stdio` 还是 `Streamable HTTP` 调用任意 MCP 工具，均自动记录调用来源、入参、实时进度与阶段、耗时、返回结果及关联发布任务日志，彻底告别黑盒。
- **双模式 MCP Server**（基于官方 `mcp` Python SDK）：
  - **stdio 模式**：供 Codex CLI 按需拉起，无需常驻 WebUI。
  - **Streamable HTTP 模式**：直接挂载在 WebUI 服务的 `/mcp` 端点上。
  - 两种模式共享同一个本地 SQLite 数据库（`data/wx_video_pub.db`）。

## 环境要求与依赖安装

- **Python**：3.10+（推荐 3.11 ~ 3.13）
- **Node.js**：18+（仅首次构建前端时需要）
- **浏览器**：本机已安装 Google Chrome（Playwright 扫码登录默认直接复用）；若未安装，执行 `playwright install chromium`

手动安装 Python 与前端依赖：

```bash
# 1. 创建虚拟环境并安装 Python 依赖
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 如未安装本机 Google Chrome，可安装 Playwright Chromium：
# playwright install chromium

# 2. 构建前端静态资源
cd frontend && npm install && npm run build && cd ..
```

## 快速启动

### 1. 一键启动 WebUI（同时开启 HTTP MCP）

```bash
chmod +x start.sh
./start.sh
```

启动后访问：
- **WebUI 控制台**：`http://127.0.0.1:8765`
- **Streamable HTTP MCP**：`http://127.0.0.1:8765/mcp`

> 默认优先复用本机已安装的 Google Chrome 执行扫码登录；如未安装 Chrome，可运行 `.venv/bin/playwright install chromium`。

### 2. 接入 ChatGPT Codex（MCP）

在 WebUI 的 **「账号与 MCP」** 页面可直接一键复制适配本机绝对路径的配置。

#### 方式一：stdio 模式（推荐，无需常驻 WebUI）

在 `~/.codex/config.toml` 中添加（将路径替换为你的项目绝对路径）：

```toml
[mcp_servers.wx_video_pub]
command = "/path/to/wx_video_pub/.venv/bin/python"
args = ["-m", "app.mcp_stdio"]
cwd = "/path/to/wx_video_pub"
```

或使用 Codex CLI 命令：

```bash
codex mcp add wx_video_pub -- "/path/to/wx_video_pub/.venv/bin/python" -m app.mcp_stdio
```

#### 方式二：Streamable HTTP 模式（需先运行 `./start.sh`）

```toml
[mcp_servers.wx_video_pub]
url = "http://127.0.0.1:8765/mcp"
```

## MCP 工具一览

| 分类 | 工具名 | 说明 |
|------|--------|------|
| 账号 | `list_accounts` | 列出已保存的所有视频号账号与状态 |
| 账号 | `check_account_status` | 在线校验账号 Cookie 是否有效 |
| 扫码 | `start_login_qr` | 纯 HTTP 官方协议获取视频号登录二维码（无需启动浏览器，约 0.5 秒出码，支持最多 3 个会话并行），回传 PNG 图片与终端字符画二维码 |
| 扫码 | `start_fast_login` | 通过本机已登录的 Mac 桌面微信发起**免扫码一键快捷登录**（单手机无需扫码） |
| 扫码 | `check_login_status` / `cancel_login_qr` | 长轮询等待用户扫码/一键确认并自动保存新 Cookie / 取消登录会话 |
| 发布 | `publish_video` | 发布视频（支持本地路径/URL、短标题、封面、话题、位置、定时；**默认勾选「含AI生成内容」声明**，支持其他内容声明与原创声明） |
| 发布 | `publish_images` | 发布图文（1-18张图、标题、正文、话题、位置、配乐、定时；**默认勾选「含AI生成内容」声明**，支持其他内容声明与原创声明） |
| 草稿 | `create_draft` / `list_drafts` / `publish_draft` / `delete_draft` | 本地草稿箱与待审核草稿管理 |
| 作品 | `list_posts` | 查询已发布作品列表及基础互动数据 |
| 作品 | `update_post_visibility` | 修改作品可见范围（1公开 / 2仅粉丝 / 3仅自己） |
| 作品 | `get_post_short_link` | 获取作品短链（`https://weixin.qq.com/sph/...`） |
| 任务 | `list_tasks` / `get_task_status` | 查询发布任务进度、日志与结果 |
| 辅助 | `search_location` / `search_bgm` / `get_declaration_options` | 搜索视频号位置、图文配乐，及查询官方内容声明/原创分类列表 |

## 目录结构

```text
wx_video_pub/
├── channels_publisher.py   # 原核心：视频号鉴权、CDN 上传、视频/图文发布
├── china_city_centers.py   # 城市坐标数据
├── start.sh                # 一键启动脚本
├── app/
│   ├── server.py           # FastAPI 主入口（WebUI + REST API + HTTP MCP）
│   ├── mcp_server.py       # MCP 工具定义
│   ├── mcp_stdio.py        # 独立 stdio MCP 入口
│   ├── db.py               # SQLite 数据层（WAL 模式）
│   ├── api/routes.py       # REST API 路由
│   └── services/           # 账号/扫码登录与发布任务服务
└── frontend/               # React + Vite + Tailwind CSS 前端
```

## 环境变量

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `WX_VIDEO_PUB_HOST` | `127.0.0.1` | WebUI 监听地址 |
| `WX_VIDEO_PUB_PORT` | `8765` | WebUI 监听端口 |
| `WX_VIDEO_PUB_DATA_DIR` | `./data` | SQLite 数据库与上传文件存储目录 |
