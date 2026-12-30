# 校园邮件通知服务 v1.4.0 · HHF

使用 Python 标准库（`http.server`、`sqlite3`、`smtplib`、`email`），主服务默认监听 `0.0.0.0:8788`（`--host` / `--port` 可配），采集工作台仅本机监听 `127.0.0.1:8765`。

- **学生端公开页**：`/subscribe`（以及 `/api/student/*`），支持 6 位邮箱验证码校验、按学院/部门勾选订阅与防预取二次确认一键退订。
- **管理员后台**：`/admin` 与 `/`（带 `#token=` 或 Cookie 会话鉴权），包含通知收件箱、学生订阅邮箱管理、手动预览与发送、SMTP 测试邮件、发信配置及采集规则设置。

先运行 `setup.ps1` 创建 `.venv` 与默认 `bridge/bridge-config.json`；重跑保留既有配置与数据库。服务运行无需安装额外第三方 Python 包。

状态持久化保存在 `runtime/service.db`（新增 `subscribers`、`email_verifications`、`email_baselines`、`email_deliveries` 表，同时保留既有 `deliveries` 等历史表），`runtime/config.json` 仅在本机保存 `admin_token`、SMTP 授权码及可选 `deepseek_key`，所有秘密字段绝不回传到接口响应。

验证：`python -m unittest discover -s tests`。隔离测试不连接真实学校站点，也不发送真实邮件。
