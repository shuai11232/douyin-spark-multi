# 续火花 · 多用户个人控制台 (Douyin Spark Multi)

基于 Playwright 与 aiohttp 构建的抖音「续火花」多用户 Web 控制台。支持多用户注册与独立浏览器隔离并发、网页端扫码登录、从抖音同步并勾选好友/群聊、会话截图核对启用、全量 Emoji / 抖音内置 `[表情]` / 抖音表情包与个人收藏表情发送，以及每日固定或随机时间自动发送。

## 核心特性

- **多用户并发与隔离**：独立账号体系（scrypt 密码摘要 + Cookie 会话隔离，控制台密码支持 6–128 个字符），普通用户通过 `systemd` `DynamicUser` 在独立沙箱与显示号中运行浏览器；默认支持 3 个浏览器任务并发（可通过 `PANEL_CONCURRENCY` 调整），互不阻塞。
- **从抖音同步好友与群聊**：
  - 登录抖音后可一键同步近期私信列表，支持搜索、筛选「有火花」、全选/取消当前与多选勾选（点击「编辑消息」→「确定」）。
  - 支持群聊会话识别与配置（自动兼容标题人数后缀 `(N)`），列表内标注「群聊」和火花天数。
  - 若仅修改已存好友的消息内容，点击「确定」后直接即时保存生效，无需重新走浏览器检查。
- **完整表情与表情包支持**：
  - 支持全部系统 Unicode Emoji（含 `\ufe0f` 变体选择符、ZWJ 组合表情及按键表情，如 `🔥`、`❤️`、`❤️‍🔥`、`☀️`、`1️⃣`）。
  - 支持抖音自带小表情（如 `[比心]`、`[微笑]`、`[玫瑰]`、`[思考]`），可与文字混排并准确识别新气泡。
  - 支持抖音官方大表情包（如 `[表情包:续火花]`、`[表情包:比心]`、`[表情包:早上好]`）与个人收藏表情包（`[收藏表情:1]`–`[收藏表情:50]`）。
  - 控制台列表与表情选择器中，抖音 `[表情]` 和官方表情包以图片形式直观展示（个人收藏表情保留序号按钮）。
- **高可靠批量发送与重试**：
  - 采用 DOM 节点标记（`WeakSet`）准确识别新发送气泡，兼容发消息后抖音左侧会话列表自动重排。
  - 最近发送状态直接显示「成功 / 失败」：当日发送成功后锁定当天不再重复发送；失败时允许继续重试。
  - 批量发送时区分账号级致命错误（风控/掉线/跨日立即停止）与单好友异常（记录后继续处理后续好友，不阻断整份名单）。
- **网页端扫码登录**：通过过滤后的 VNC WebSocket 通道（`noVNC` + `rfb_filter.py`）在弹窗中完成抖音扫码和验证，支持移动端数字键盘和画面缩放。
- **核对后才启用**：新增或修改联系人名单后，先由无头浏览器定位并截取会话头像/标题预览图，人工核对确认无误后才替换启用。

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `spark.py` | 核心发送逻辑、会话列表同步、群聊匹配、表情与表情包发送及气泡核验 |
| `panel/server.py` | aiohttp Web 服务端、认证、并发任务池、即时保存与静态资源路由 |
| `panel/static/` | 控制台前端页面、样式、交互逻辑及 `assets/`（抖音 `[表情]` 与表情包 WebP 资源） |
| `panel/members.py`、`panel/member.py` | 多用户数据存储与独立隔离任务运行器 |
| `panel/schedule.py` | 普通用户的持久化定时计划（北京时间） |
| `panel/interactive.py`、`panel/rfb_filter.py`、`panel/view.html`、`panel/view.js` | 网页扫码登录与受控 VNC 交互代理 |
| `panel/jobs.py` | 单次发送、登录状态探测、好友同步与会话截图检查 |
| `panel/ops/` | Nginx、systemd 与 Polkit 配置模板（已脱敏） |
| `gui_login.py`、`connect_login.py` | 独立 SSH 图形登录辅助脚本 |
| `timer.sh` | 管理员 systemd timer 配置脚本 |
| `test_spark.py` | 核心功能离线 Playwright 单元测试 |

## 快速开始

### Agent 辅助部署提示词

如果你使用支持 SSH 和终端操作的 AI Coding Agent（如 Antigravity、Claude Code、Codex 等），可以直接复制下面这段提示词并填入你的服务器信息：

```text
请帮我把 GitHub 仓库 https://github.com/shuai11232/douyin-spark-multi 部署到我的 Ubuntu 服务器上，并完成运行验证。

服务器信息：
- IP / 域名：<服务器IP或域名>
- SSH 端口：<默认22>
- SSH 用户：<例如 ubuntu>
- 登录方式：<SSH密钥路径 或 密码（按需填写）>
- 对外访问地址：https://<服务器IP或域名>:<端口（如80或443）>
- 并发数（可选）：PANEL_CONCURRENCY=3

部署要求：
1. 先检查服务器环境（OS、Python 3、nginx、novnc、tigervnc-standalone-server、磁盘空间、端口占用），缺少系统依赖时安装 novnc（确保存在 /usr/share/novnc）、tigervnc-standalone-server（Xtigervnc）、nginx 等。
2. 将仓库部署到 ~/douyin-spark，执行 install.sh 或创建 .venv 安装 requirements.txt 并运行 `playwright install chromium`（必要时安装系统浏览器依赖）。
3. 配置多用户隔离运行环境 `/opt/spark-user/`：
   - 创建 `/opt/spark-user/venv` 安装运行依赖（playwright 等）与共享浏览器目录 `/opt/spark-user/browsers`（设置 `PLAYWRIGHT_BROWSERS_PATH` 并确保权限可供 DynamicUser 读取）。
   - 将 `spark.py`、`panel/member.py`、`panel/jobs.py`、`panel/interactive.py` 部署到 `/opt/spark-user/app/`（属主 root:root，权限 644）。
4. 参考 `panel/ops/` 模板配置服务并替换所有 `YOUR_SERVER_IP` 占位符及对应路径/用户名/端口：
   - `/etc/polkit-1/rules.d/49-spark-user.rules`
   - `/etc/systemd/system/spark-panel.service`（设置正确 `PANEL_ORIGIN` 与 `PANEL_CONCURRENCY`）
   - `/etc/systemd/system/spark-user@.service`
   - Nginx 站点配置 `panel/ops/spark.conf`（配置 TLS 证书；如果是 IP 证书请按需配置 `spark-renew.service` 与 `spark-renew.timer`）
5. 启用并启动 `spark-panel.service` 和 `nginx.service`，在服务器端运行 `.venv/bin/python -m unittest -v test_spark.py` 确认全部通过。
6. 用 curl 检查对外访问地址可正常返回控制台页面且静态资源 `/app.css`、`/app.js`、`/assets/dy/0.webp` 均正常响应（Content-Type 正确）。
7. 完成后汇报：访问地址、服务状态、测试结果、证书续期情况及常用运维命令（查看日志、重启、更新代码步骤）。
```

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

### 3. 手动服务器部署要点

`panel/ops/` 下的配置已脱敏，部署前请替换占位符：

1. 将 `panel/ops/spark.conf` 和 `panel/ops/spark-user@.service` 中的 `YOUR_SERVER_IP` 替换为你的服务器 IP 或域名，并配置 TLS 证书路径。
2. 在 `panel/ops/spark-panel.service` 中设置正确的 `PANEL_ORIGIN`（如 `https://YOUR_SERVER_IP:80`）和可选并发数 `PANEL_CONCURRENCY=3`。
3. 确认服务器已安装 `novnc`（`/usr/share/novnc`）与 `tigervnc-standalone-server`（`Xtigervnc`），并按需部署多用户隔离目录 `/opt/spark-user/app`。
4. 更新 `spark.py` 或 `panel/jobs.py` 时，除了 `~/douyin-spark` 外，也需要同步更新 `/opt/spark-user/app/` 下的对应文件并重启 `spark-panel.service`。
