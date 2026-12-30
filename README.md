# 东方知讯 · 校园通知邮件推送助手 v1.4.0

作者：HHF。此版本全面切换为 **SMTP 电子邮件推送 + 学生自主订阅网页**，移除 QQ / NapCat 客户端登录与风控依赖，保留通知收件箱、采集工作台与 Windows 部署能力。

## 核心架构

- **学生端订阅页（`/subscribe`）**：公开访问，支持常用邮箱验证码校验，学生自行勾选关注的一个或多个学院/职能部门；邮件底部提供修改与一键退订入口。
- **管理员后台（`/admin` / `/`）**：口令登录后可浏览通知收件箱、查看与管理学生订阅邮箱、手动群发/补发通知邮件、配置全局关键词排除规则与 SMTP 发信服务器，并支持发送测试邮件。
- **独立采集调度（`bridge/bridge.py`）**：默认每 60 分钟读取公开校园通知并写入本地 `radar.db`，不负责发信；邮件发送由 `qq-service/app.py` 基于只读归档与 `service.db` 去重投递。

## 部署

### 部署前需额外准备的外部组件

- **Python 3.12+**：<https://www.python.org/downloads/windows/>（安装时勾选 `Add python.exe to PATH`）
- **通知采集器（`school-radar`）**：`crawler/` 目录已包含修改后的 GPL-3.0 源码，可直接用 `crawler/build_exe.py` 构建 `school-radar.exe`；上游参考：<https://github.com/MAIBAI-W/Campus-Notice-Classifier>
- **发信邮箱与 SMTP 授权码**：支持 QQ 邮箱（`smtp.qq.com:465` SSL）、163 邮箱（`smtp.163.com:465` SSL）、企业邮箱或校内 SMTP 服务器
- **（可选）DeepSeek API Key**：<https://platform.deepseek.com/>
- **（可选）桌面启动器运行环境**：[WebView2 Evergreen Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)、[NET Framework 4.8](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net48)

### 部署步骤

1. 安装 Python 3.12+，准备本项目源码，使用 `crawler/build_exe.py` 构建 `school-radar-pkg/school-radar/school-radar.exe`。
2. 执行 `powershell -NoProfile -File .\qq-service\setup.ps1`，创建服务运行环境与默认 `bridge/bridge-config.json`（保留既有设置与数据库）。
3. 双击 `start-all.bat` 启动服务（默认监听 `0.0.0.0:8788`）：
   - 管理员访问 `http://127.0.0.1:8788/admin` 登录后台。
   - 在 **发信与采集 → SMTP 邮件与模型** 中填写 SMTP 服务器、端口、发信邮箱、授权码及对外访问根地址，保存并发送测试邮件验证。
4. 将学生订阅网页地址（如 `https://你的域名/subscribe` 或校内 `http://<服务器IP>:8788/subscribe`）分享给学生：学生验证邮箱并勾选学院/部门后即可接收新通知邮件。

## 升级说明

先备份原配置、`radar.db` 与 `service.db`；不要清空已有历史记录。本版本新增 `subscribers`、`email_verifications`、`email_baselines`、`email_deliveries` 表并与旧表共存。首次订阅或启用邮箱会自动建立当前通知库基线，不会补发大量历史旧通知；发送中断结果不确定时不自动重发。

相关文档：[邮件服务说明](qq-service/README.md) / [桌面说明](desktop/README.md) / [Windows云服务器部署指南](docs/cloud-deploy.md) / [版本更新](CHANGELOG.md)。

自研代码 MIT；采集器来自上游 GPL-3.0，修改源码在 `crawler/`。禁止上传 `runtime/`、`.venv/`、数据库、日志或密钥。
