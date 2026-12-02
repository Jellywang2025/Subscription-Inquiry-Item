# 03 · Google AI 官方状态栏只读快照与官方网页入口

- 产品版本 `0.4.0`
- 规格基线 [个人订阅管理系统统一 Spec](../../../spec/implement/subscription-management.md)，提交 `beaede50d244a9e95665d4c151662fd8e8cdcac3`
- 验收编号 `AC-12`（Google AI 官方 `statusLine` 被动本地只读快照与官方网页查看入口）
- 直接依赖 [01 本机免登录底座、同源安全边界与旧数据兼容](01-local-noauth-security-base.md)
- 初始状态 `ready-for-agent`（前置票 01 候选 `d50b503` 已独立验收 PASS）
- 交付状态 `verified-for-merge`（2026-12-02 固定候选 `226094c` 经 `Codex ultra` 独立验收 PASS；封板前实号 `agy 1.5.20` 桶名对照保留给老板实机核验）

## 范围与文件所有权边界

- **In Scope**：
  - 提供独立、可配置的官方 Antigravity CLI `statusLine` 伴随脚本（白名单字段过滤：仅保留 `schema_version`、`source`、`observed_at` 及按桶 ID 键控的 `quota`；原子临时文件替换写入，丢弃邮箱/对话/路径/凭据等敏感字段）；
  - 实现只读快照解析模块与后端 API（支持环境变量如 `QUOTA_GOOGLE_SNAPSHOT_FILE` 在测试中隔离快照路径）：按官方 `quota` 桶动态输出余量（保留真实 `0%` 与停用态）、重置时间及明确标注的「快照接收时间」；打开/读取绝不推进接收时间；缺失或损坏时清晰提示并避免覆写已有有效状态；
  - 配置管理页新增单张「Google AI（Antigravity）」配置区：提供含 `stack_with_default: true` 与伴随脚本绝对路径的官方 `statusLine` JSON 片段一键复制、当前本机快照接收状态/时间实时检测，以及 **Google One AI 积分活动页**（`https://one.google.com/ai/activity`）与 **Gemini Apps 用量页**（`https://gemini.google.com/`，提示进入后查看「设置 → 使用限额」）快捷入口；
  - 严守合规红线：程序**绝不擅自改写用户的 `agy` 配置文件、绝不后台调用 `agy`、绝不读取或存储 Google 登录凭据**。
- **Out of Scope**：
  - 不做多 Google 账号按邮箱分卡；不做手工录入 Google One 积分；不触碰 `/tray` 独立浮窗页（04 票）与 C# 宿主（05 票）。
- **允许修改的文件范围**：
  - `quota_dashboard/sources/google_snapshot.py`（新增）、`quota_dashboard/agy_statusline.py`（或 `scripts/agy_statusline.py`，新增）、`quota_dashboard/api.py`、`quota_dashboard/server.py`、`quota_dashboard/static/app.js`、`quota_dashboard/static/styles.css`；
  - 新增 Google 状态栏脚本与只读快照契约测试与单元测试。

## 权威上下文与已被否决方案

- 权威原件：`spec/implement/subscription-management.md`（提交 `beaede5`）、`GLOSSARY.md`、POC-1 证据报告（仅作参考不直接合入代码：`C:/Users/Administrator/orca/workspaces/Subscription-Inquiry-Item-public/poc-google-statusline/poc_report_google_statusline.md`）；
- 已被否决方案：
  1. 严禁服务端或本机导入 Google 凭据并后台封装/轮询 `agy`；
  2. 严禁借鉴 `antigravity-context-viewer` 注入桌面端/直连 Google 刷号/自动切号；
  3. 严禁自动修改用户真实 `~/.agy` 配置。

## 验证入口

通过受控合成 `stdin` 调用伴随脚本写入隔离路径快照文件，覆盖无快照、有效多桶、真实 `0%`、停用桶、关闭读端期间更新、同值更新、畸形输入保留旧快照与停更展示历史值；通过浏览器/HTTP 契约验证配置管理页 JSON 片段复制内容、快照状态检测与两项官方查看链接。封板前由老板在本机用 `agy 1.5.20` 单次 `--settings` 正常会话核对真实桶 ID。

## 通过条件

- [x] 伴随脚本按字段白名单原子落盘，邮箱/对话/凭据/未知字段均未写入快照文件；畸形输入或空额度不破坏已有有效快照。
- [x] 后端只读解析并返回所有官方 `quota` 桶余量、重置时间及「快照接收时间」；重复读取、刷新或重开页面均不推进接收时间；支持真实 `0%` 与停用桶状态。
- [x] 配置管理页提供含 `stack_with_default: true` 的官方 `statusLine` JSON 一键复制与本机快照状态检测，不修改用户真实 `agy` 配置，全链路零调用 `agy`、零读取 Google 凭据。
- [x] Google One AI 积分（`https://one.google.com/ai/activity`）与 Gemini Apps（`https://gemini.google.com/`，附「设置 → 使用限额」提示）均以官方网页入口呈现。
- [x] 统一入口 `pwsh -NoProfile -File scripts/test.ps1` 全绿。

## 交付回执

- **红灯与剪贴板夹具维护**：基线 `d07e8e3`（子会话 `t03-red-google-snap`，`Codex ultra`），结论 **`RED_READY`**。新增 `tests/contract/test_google_statusline_snapshot.py`（13/13 预期红灯，提交 `6661def` → 集成 `948c6f9`）；同测试官单独交付 Chrome 158 剪贴板注入 `Page.enable` 夹具维护（`7a4c819` → 集成 `2775b5b`）。
- **编码与 OCR**：子会话 `t03-impl-google-snap`（`Codex xhigh`），提交 `70c3642`（集成候选 `226094c`，6 个文件，红灯契约零差异）；实现侧 153 passed；OCR v1.14.3（`deepseek-flash`）覆盖 6/6 文件，处置发现后复扫 **0 发现**。
- **独立验收**：固定候选 `226094cbd796b3ac7cb2d389e84c04b7d0dfded5` 在全新干净 worktree（`t0304-verify`，`Codex ultra`）复验，结论 **`03: PASS`**。`scripts/test.ps1 -TempRoot .tmp` 退出 0（**263 pass / 36 skip / 0 fail**）；定向 `AC-12` 13/13 全通，生成命令经 `cmd /d /c` 实测写入隔离快照退出 0，零调用 `agy.exe`、零改写 `~/.agy`、零读取 Google 凭据；工作树零残留。封板前真实 `agy 1.5.20` 桶名对照留待老板实机运行。
