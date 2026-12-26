# 东方知讯 · 校园通知 QQ 助手 v1.3.2

作者：HHF。此版本使用 NapCat / OneBot，提供 QQ 通知查询、自动推送、DeepSeek 检索、手动分发和 Windows 桌面管理。

## 两种推送方式

| 对比 | QQ 群推送 | 邮箱推送 |
|---|---|---|
| 发送额度 | 一条群消息可覆盖多人，仍受平台限制 | 逐人发送，100 人一次汇总需提交 100 封。实际额度以发信服务商为准 |
| 风险管控 | 依赖 NapCat 和 QQ 登录状态，掉线或账号受限可能中断推送 | 通过 Agently 官方接口或企业邮箱 SMTP 发信，不依赖 QQ 客户端。按白名单逐人发送，24 小时内拦截同一学号的相同正文，授权异常时暂停自动推送 |
| 个性化 | 每群可选来源、分类，支持群内查询 | 可点选收件人。自动推送共用筛选规则，暂不支持按学生独立订阅 |
| 身份与信任 | 学生可通过熟悉的班群和发布者辨认来源 | 校方授权的教育域名发件地址更易辨认。仅向教育邮箱投递不代表学校发布 |

邮件仍受服务商额度和反垃圾策略约束，提交成功不代表已送达。

## 邮箱推送

**邮箱**　打开「接入设置 → 邮箱」，添加已同意接收的学号，收件地址为 `学号@zufedfc.edu.cn`。使用 [Agently Mail](https://github.com/Tencent/AgentlyMail) 时，在普通 PowerShell 运行 `npm.cmd install -g @tencent-qqmail/agently-cli` 和 `agently-cli.cmd auth login`（需 Node.js）。也可用腾讯企业邮箱 SMTP，后台重启后需重填客户端专用密码。

手动分发走「通知收件箱 → 推送清单」。邮箱默认全选，每批最多 50 人、50 条通知，发送前请核对名单。自动推送需单独开启，首次开启跳过历史通知。如因发信异常暂停，请先核对发件箱，再到邮箱页保存设置恢复。

## 部署

### 部署前需额外下载的外部组件

本仓库仅包含自研服务、前端、桌面宿主与修改后的采集器源码，不包含以下第三方运行环境与客户端，部署前需自行下载：

- **Python 3.12+**：<https://www.python.org/downloads/windows/>（安装时勾选 `Add python.exe to PATH`）
- **NapCatQQ（OneBot 11 实现）**：<https://github.com/NapNeko/NapCatQQ>
- **QQ Windows 客户端**（与 NapCatQQ 配套）：<https://im.qq.com/pcqq/>
- **通知采集器（school-radar）**：`crawler/` 目录已包含修改后的 GPL-3.0 源码，可直接用 `crawler/build_exe.py` 构建 `school-radar.exe`；上游基础版本仓库：<https://github.com/MAIBAI-W/Campus-Notice-Classifier>
- **DeepSeek API Key**（用于自然语言检索解析）：<https://platform.deepseek.com/>
- **（可选）桌面启动器运行环境**：[WebView2 Evergreen Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)、[NET Framework 4.8](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net48)（Windows 10/11 通常已内置）

### 部署步骤

1. 安装 Python 3.12+，准备本项目和通知采集组件 `school-radar-pkg/school-radar`。
2. 执行 `powershell -NoProfile -File .\qq-service\setup.ps1`，创建独立环境并安装本地 QQ 二维码渲染依赖。重跑保留既有设置。
3. 安装并配置 NapCat / OneBot（只在本机 `127.0.0.1` 监听）：
   - 在 NapCat 控制台（默认 `http://127.0.0.1:6099`）登录自己的 QQ 账号（不要共享他人账号或凭据）。
   - 新建 **HTTP 服务端**（供本系统发送消息）：监听 `127.0.0.1`，端口 `3000`，消息格式选 `array`，设置接口 Token。
   - 新建 **HTTP 客户端**（供 NapCat 上报群/@ 消息）：上报地址填 `http://127.0.0.1:8788/onebot/events`，消息格式选 `array`，开启/填写与服务端一致的 Token（关闭上报自身消息）。
4. 双击 `start-all.bat` 或安装桌面启动器，接入设置中完成 QQ 登录、接口和 DeepSeek 配置。
5. 访问与群管理中配置允许查询的群及订阅来源/分类。首次启用自动推送建立历史基线，避免补发。

管理页 http://127.0.0.1:8788；通知工作台 http://127.0.0.1:8765。采集默认60分钟，QQ每分钟只读本地通知库。采集调度独立位于 `bridge/bridge.py`，只采集、不发任何消息；管理服务负责 QQ 发送。

## 功能

- 群内 @ 查询奖学金、补考和竞赛等通知；上下文追问详情。
- 每群选择来源和分类，新增通知单行附原文链接，招聘等按全局规则过滤。
- 手动选择内容、预览接收对象后发送；不确定回执保留、不自动重发。
- 桌面浏览、阅读、收藏、采集状态和 QQ 登录，二维码仅本地生成。
- 模型凭据只来自本项目配置或 `DEEPSEEK_API_KEY`，不读取其他应用凭据。

## 升级

先备份原配置、通知库和发送数据库；不要清空 `service.db` 或重新初始化已用群。将原采集间隔和QQ过滤规则迁移到 `bridge/bridge-config.json`，不要复制旧渠道凭据。旧发送记录和私密配置留在本机备份，升级不删除账号文件，也不会卸载用户其他应用。维护重启使用 `--wait-first-round`，不立即抓取。

桌面安装包仅安装启动器和页面，需要已有项目、Python、NapCat与采集器，不是全组件离线包。[QQ服务说明](qq-service/README.md) / [桌面说明](desktop/README.md) / [Windows云服务器部署指南](docs/cloud-deploy.md)。发布说明见 [CHANGELOG](CHANGELOG.md)。

自研代码MIT；采集器来自上游GPL-3.0，修改源码在 `crawler/`。学校标识不在代码授权范围。禁止上传runtime、.venv、数据库、日志或密钥。
