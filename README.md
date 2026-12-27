# 续火花 · 多用户个人控制台 (Douyin Spark Multi)

基于 Playwright 与 aiohttp 构建的抖音「续火花」多用户 Web 控制台。支持多用户注册与独立浏览器隔离并发、网页端安全扫码登录、会话截图核对启用、全量 Emoji / 抖音内置 `[表情]` / 抖音表情包与个人收藏表情发送，以及每日固定或随机时间自动发送。

## 核心特性

- **多用户并发与隔离**：独立账号体系（scrypt 密码摘要 + Cookie 会话隔离），普通用户通过 `systemd` `DynamicUser` 在独立沙箱与显示号中运行浏览器；默认支持 3 个浏览器任务并发（可通过 `PANEL_CONCURRENCY` 调整），互不阻塞。
- **完整表情与表情包支持**：
  - 支持全部系统 Unicode Emoji（含 `\ufe0f` 变体选择符、ZWJ 组合表情及按键表情，如 `🔥`、`❤️`、`❤️‍🔥`、`☀️`、`1️⃣`）。
  - 支持抖音自带小表情（如 `[比心]`、`[微笑]`、`[玫瑰]`、`[思考]`），可与文字混排并准确识别新气泡。
  - 支持抖音官方大表情包（如 `[表情包:续火花]`、`[表情包:比心]`、`[表情包:早上好]`）与个人收藏表情包（`[收藏表情:1]`–`[收藏表情:50]`）。
  - 控制台编辑名单内提供一键快捷表情面板（常用 Emoji / 抖音 `[表情]` / 抖音表情包 & 个人收藏）。
- **高可靠批量发送**：
  - 采用 DOM 节点标记（`WeakSet`）准确识别新发送气泡，避免长聊天记录滚动挤出视口导致误判。
  - 兼容发消息后抖音左侧会话列表自动重排。
  - 批量发送时区分账号级致命错误（风控/掉线/跨日立即停止）与单好友异常（记录后继续处理后续好友，不阻断整份名单）。
- **网页端安全扫码**：通过过滤后的 VNC WebSocket 通道（`noVNC` + `rfb_filter.py`）在弹窗中完成抖音扫码和验证，支持移动端数字键盘和画面缩放。
- **核对后才启用**：修改好友名单后，先由无头浏览器定位并截取会话头像/标题预览图，人工核对确认无误后才替换启用。

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `spark.py` | 核心发送逻辑、表情与表情包发送、气泡核验及批量调度 |
| `panel/server.py` | aiohttp Web 服务端、认证、并发任务池与接口路由 |
| `panel/static/` | 控制台前端页面、样式与交互（含快捷表情选择面板） |
| `panel/members.py`、`panel/member.py` | 多用户数据存储与独立隔离任务运行器 |
| `panel/schedule.py` | 普通用户的持久化定时计划（北京时间） |
| `panel/interactive.py`、`panel/rfb_filter.py`、`panel/view.html`、`panel/view.js` | 网页扫码登录与受控 VNC 交互代理 |
| `panel/jobs.py` | 单次发送、登录状态探测与会话截图检查 |
| `panel/ops/` | Nginx、systemd 与 Polkit 配置模板（已脱敏） |
| `gui_login.py`、`connect_login.py` | 独立 SSH 图形登录辅助脚本 |
| `timer.sh` | 管理员 systemd timer 配置脚本 |
| `test_spark.py` | 核心功能离线 Playwright 单元测试 |

## 快速开始

### 1. 安装基础依赖

```bash
chmod +x install.sh
./install.sh
```

或手动安装：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. 运行离线单元测试

```bash
python3 -m unittest -v test_spark.py
```

### 3. 服务器部署提示

`panel/ops/` 下的配置已脱敏，部署前请替换占位符：

1. 将 `panel/ops/spark.conf` 和 `panel/ops/spark-user@.service` 中的 `YOUR_SERVER_IP` 替换为你的服务器 IP 或域名，并配置 TLS 证书路径。
2. 在 `panel/ops/spark-panel.service` 中设置正确的 `PANEL_ORIGIN`（如 `https://YOUR_SERVER_IP:80`）和可选并发数 `PANEL_CONCURRENCY=3`。
3. 确认服务器已安装 `novnc`（`/usr/share/novnc`）与 `tigervnc-standalone-server`（`Xtigervnc`），并按需部署多用户隔离目录 `/opt/spark-user/app`。

## 安全与使用须知

- 本仓库**不包含**任何密码、密钥、服务器真实 IP、账号数据库、抖音登录态、好友名单或运行日志。
- 仅限使用本人抖音账号，请在平台规则允许且好友同意的前提下使用。
- 定时任务按北京时间（`Asia/Shanghai`）运行，同一天内每位好友最多尝试一次，送达和火花状态请以抖音 App 为准。
