# Windows 云服务器部署与迁移指南

本文档说明如何将 **东方知讯 · 校园通知 QQ 助手（NapCat / OneBot 版）** 部署到 Windows 云服务器长期运行，适用于**仅管理员访问前端管理页（8788 / 8765）**的场景。

> **安全边界**：本项目的管理服务（`127.0.0.1:8788`）、采集工作台（`127.0.0.1:8765`）与 OneBot 接口（`127.0.0.1:3000`）默认仅绑定本机回环地址并校验 `Host` 头。**请勿将上述端口直接暴露到公网**。

---

## 1. 云服务器安全组与访问方式

1. **云厂商安全组 / 防火墙**：
   - 仅放行管理员远程连接端口（如 RDP `3389` 或 SSH `22`，建议限制为管理员固定 IP 或校园网 IP 段）。
   - **不要**对外网放行 `8788`、`8765`、`3000`、`6099` 端口。
2. **管理员访问前端页面的两种方式**：
   - **远程桌面（RDP）**：登录云服务器后，直接在服务器浏览器打开 `http://127.0.0.1:8788`（管理页）或 `http://127.0.0.1:8765`（采集工作台）。
   - **SSH 本地端口转发**：若服务器开启了 Windows OpenSSH，在本地电脑执行：
     ```powershell
     ssh -N -L 8788:127.0.0.1:8788 -L 8765:127.0.0.1:8765 <用户名>@<服务器IP>
     ```
     随后即可在本地电脑浏览器安全访问 `http://127.0.0.1:8788`。

---

## 2. 云端环境准备（先不切换旧实例）

> **部署前需额外下载的外部组件**（本仓库不包含以下第三方软件与凭据）：
> - **Python 3.12+**：<https://www.python.org/downloads/windows/>
> - **NapCatQQ**：<https://github.com/NapNeko/NapCatQQ>
> - **QQ Windows 客户端**：<https://im.qq.com/pcqq/>
> - **school-radar 上游参考**：<https://github.com/MAIBAI-W/Campus-Notice-Classifier>（推荐直接用本仓库 `crawler/` 源码构建匹配的 `school-radar.exe`）
> - **DeepSeek API Key**：<https://platform.deepseek.com/>
> - **（可选）桌面端运行环境**：[WebView2 Evergreen](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)、[NET Framework 4.8](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net48)

1. **网络连通性**：确认云服务器可正常访问学校公开通知站点（若部分站点仅限校园网访问，服务器需位于校园网内网）。
2. **安装 Python 3.12+**：安装时勾选 `Add Python to PATH`。
3. **部署源码**：将本仓库源码放到云服务器纯英文无空格路径（例如 `C:\CampusNotice\`）。
4. **初始化 QQ 服务环境**：在 `qq-service\` 目录下运行：
   ```powershell
   powershell -NoProfile -File .\setup.ps1
   ```
   创建 `.venv` 并安装 `qrcode==8.2`（重跑会保留已有配置）。
5. **构建通知采集器**：按 [crawler/README.md](../crawler/README.md) 安装采集器依赖（`requests`、`beautifulsoup4`、`lxml` 等），使用 `crawler/build_exe.py` 构建匹配的 `school-radar.exe`，放到 `school-radar-pkg\school-radar\`（保留上游 GPL-3.0 许可）。
6. **安装并配置 NapCat + QQ 客户端**：
   - OneBot HTTP 发送接口：`http://127.0.0.1:3000`
   - OneBot HTTP 事件上报：`http://127.0.0.1:8788/onebot/events`（消息格式 `array`，令牌与服务端配置一致）
   - NapCat 管理端口通常为 `6099`，均保持仅本机监听。
7. **（可选）桌面启动器**：如需在云端使用桌面托盘入口，需安装 `.NET Framework 4.8` 与 `WebView2 Evergreen`；后续若更新前端源码 `qq-service\web`，需同步更新桌面安装目录 `%LOCALAPPDATA%\Programs\CampusNotice\web`。

---

## 3. 从本机迁移状态到云端（防双实例与重复推送）

> **核心要求**：全网同一机器人**只能保留一个运行实例**；禁止清空 `service.db`、基线或 `sent` / `uncertain` 记录。

1. **选择维护窗口并停止旧实例**：
   - 在旧机器管理页暂停自动推送，确认没有处于 `sending` 状态的投递任务。
   - 彻底停止旧机器的 `qq-service`、`bridge` 以及旧机器挂载该机器人的 NapCat/QQ。
2. **通过加密通道迁移以下状态文件**（切勿上传至公开仓库或聊天工具）：
   - 通知库：`school-radar-pkg\school-radar\data\radar.db`（完全停机后复制，若有 `-wal` / `-shm` 文件请一并带齐或先执行 SQLite backup）。
   - 业务库与私有配置：`qq-service\runtime\service.db`、`qq-service\runtime\config.json`（DeepSeek 凭据也可在云端改用环境变量 `DEEPSEEK_API_KEY`）。
   - 采集调度配置：`bridge\bridge-config.json`（确认 `interval_minutes` 为 `60`，不要调小）。
3. **只读核对与单实例上线**：
   - 在云端确认两个 SQLite 数据库可正常读取，且 `deliveries`、`group_baselines`、`sent` / `uncertain` 记录完整。
   - 启动 NapCat，再启动项目服务（维护启动采集调度建议使用 `--wait-first-round` 避免刚上线立刻触发全量抓取）。
   - 在云服务器本地浏览器打开 `http://127.0.0.1:8788` 完成 QQ 扫码登录与状态核对。

---

## 4. 云上长期挂机注意事项

- **断开 RDP 不要点“注销”**：直接关闭远程桌面窗口以保持当前用户会话中的 NapCat 与后台服务持续运行。
- **防重复启动**：若配置 Windows 计划任务开机/登录自启，请确认仅拉起单一实例，不要与手动启动重叠。
