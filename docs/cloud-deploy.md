# Windows 云服务器部署与迁移指南（邮件订阅版）

本文档说明如何将 **东方知讯 · 校园通知邮件推送助手（v1.4.0）** 部署到校内或云端 Windows 服务器长期运行，为学生提供公开订阅网页，同时保留管理员后台的安全隔离。

> **安全边界**：采集工作台（`127.0.0.1:8765`）仅本机监听，不暴露外部；主服务（`0.0.0.0:8788`）仅对外开放学生订阅页（`/subscribe`、`/api/student/*`），所有管理界面与管理接口（`/admin`、`/api/state`、`/api/subscribers/*`、`/api/config` 等）均强制校验管理口令及同源头。

---

## 1. 服务器网络与 443 端口映射

1. **反向代理（推荐）**：
   - 将学校 443（HTTPS）域名入口反向代理至服务器本机 `http://127.0.0.1:8788`，透传 `Host` 与 `X-Forwarded-For`。
   - 学生访问：`https://你的域名/subscribe`
   - 管理员访问：`https://你的域名/admin`（或仅在服务器本机/SSH 隧道访问 `http://127.0.0.1:8788/admin`）
2. **校园网内直接访问（测试或校内直连）**：
   - Windows 防火墙放行入站 TCP `8788`（建议限制为校园网 IP 段）。
   - 学生端：`http://<服务器IP>:8788/subscribe`；管理员端：`http://127.0.0.1:8788/admin`。
3. **Host 白名单（可选）**：
   - 如绑定了正式域名，可在 `runtime/config.json` 的 `allowed_hosts` 中填入正式域名，防止非预期 Host 头访问。

---

## 2. 服务器环境准备

> **部署前准备**（本仓库不包含以下外部运行环境与账号凭据）：
> - **Python 3.12+**：<https://www.python.org/downloads/windows/>（安装时勾选 `Add python.exe to PATH`）
> - **school-radar 采集器**：安装 `requests`、`beautifulsoup4`、`lxml`、`pyinstaller` 后，在 `crawler/` 目录执行 `python build_exe.py` 构建，并放入 `school-radar-pkg/school-radar/`
> - **SMTP 发信账号**：准备 QQ 邮箱、163 邮箱、企业邮箱或校内 SMTP 服务器及专用授权码
> - **（可选）DeepSeek API Key**：<https://platform.deepseek.com/>

1. **PowerShell 执行策略**：若默认策略为 `Restricted`，先以管理员执行 `Set-ExecutionPolicy RemoteSigned -Scope LocalMachine` 以便运行 `setup.ps1` 与 `start-services.ps1`。
2. **初始化服务环境**：进入 `qq-service\` 运行：
   ```powershell
   powershell -NoProfile -File .\setup.ps1
   ```
   邮件版已完全基于 Python 标准库实现，不再需要安装 NapCat、QQ 客户端或 VC++ 运行库。
3. **启动与 SMTP 配置**：
   - 运行根目录 `start-all.bat` 启动主服务、`school-radar.exe` 与 `bridge.py`（采集间隔默认 `60` 分钟）。
   - 登录管理后台 `/admin`，进入 **发信与采集 → SMTP 邮件与模型**，填写发信配置与 **对外访问根地址**（用于邮件内的修改/退订链接），点击 **发送测试邮件** 确认送达成功。

---

## 3. 从旧版迁移与单实例约束

- 全网建议仅保留 **唯一活跃推送实例**，避免重复向学生邮箱发信。
- 迁移时保留原 `radar.db`、`qq-service\runtime\service.db`、`qq-service\runtime\config.json` 及 `bridge\bridge-config.json`（确认 `interval_minutes` 为 `60`）。
- 升级后原有 `admin_token`、`deepseek_key` 及历史表记录保留不变；新邮件投递状态记录在 `email_deliveries`、`subscribers` 与 `email_baselines` 表中。
- 关闭 RDP 请直接断开会话，不要点击“注销”，否则后台采集与发信进程会中止。
