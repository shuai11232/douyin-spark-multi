# 续火花 · 多用户个人控制台 (Douyin Spark Multi)

基于 Playwright 的抖音「续火花」工具，支持命令行单人使用，也附带基于 aiohttp 的多用户 Web 控制台（支持扫码登录、独立沙箱隔离、定时任务与截图核对）。

## 核心特性

- **好友与群聊管理**：支持从抖音同步近期私信列表勾选好友/群聊，支持仅改消息时即时保存，新增联系人先截图核对后再启用。
- **表情与表情包**：支持系统 Emoji、抖音内置 `[表情]`、官方表情包（`[表情包:名称]`）及个人收藏表情（`[收藏表情:1]`–`[收藏表情:50]`），控制台内以图片形式展示抖音表情。
- **可靠发送与重试**：DOM 节点标记核验新气泡；发送结果直接记录为「成功 / 失败」，当天成功锁定一次，失败可继续重试。
- **多用户 Web 控制台**（Linux / WSL2）：独立账号密码（6–128 位）、`systemd` 浏览器隔离并发、网页端 VNC 扫码登录、每日固定或随机时间自动发送。

## 快速开始

### Agent 辅助部署提示词

如果你使用 AI Coding Agent（如 Antigravity、Claude Code、Codex 等），直接复制下面这段话发给它：

```text
请帮我在当前 Windows 电脑上本地部署并运行 https://github.com/shuai11232/douyin-spark-multi：
1. 克隆仓库并创建 Python 虚拟环境，安装 requirements.txt 依赖和 Playwright Chromium 浏览器。
2. 如遇到 Linux 专属模块（如 spark.py 中的 fcntl 文件锁），请做最小化 Windows 兼容修改，不要改动核心发送逻辑。
3. 帮我跑通 `python -m unittest -v test_spark.py`。
4. 告诉我如何执行登录、配置好友名单、检查和运行发送命令；如果我要在本地使用多用户 Web 面板，请简要说明如何通过 WSL2 启动。
```

### 手动运行（Windows PowerShell）

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
python spark.py login    # 扫码登录（需先兼容 fcntl，或在 WSL2 中直接运行）
python spark.py setup    # 配置好友与消息
python spark.py check    # 检查并核对会话
python spark.py run      # 执行发送
```

### 离线单元测试

```bash
python -m unittest -v test_spark.py
```

> 备注：Web 多用户面板（`panel/server.py`）依赖 Linux 的 Unix socket、`systemd`、`noVNC` 与 `Xtigervnc`，如需部署到服务器请自行参考 `panel/ops/` 下的模板配置。

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `spark.py` | 核心发送、会话同步、群聊匹配、表情/表情包发送逻辑 |
| `panel/` | 多用户 Web 控制台服务端、前端页面与静态资源（含表情图片 `assets/`） |
| `panel/ops/` | Nginx、systemd 与 Polkit 配置模板（已脱敏） |
| `install.sh` / `timer.sh` | Linux 安装与定时任务辅助脚本 |
| `test_spark.py` | 离线 Playwright 单元测试 |
