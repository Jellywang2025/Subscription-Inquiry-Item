# 02 · Codex 一键绑定本机已登录 CLI

- 产品版本 `0.4.0`
- 规格基线 [个人订阅管理系统统一 Spec](../../../spec/implement/subscription-management.md)，提交 `beaede50d244a9e95665d4c151662fd8e8cdcac3`
- 验收编号 `AC-11`（Codex 一键绑定本机已登录 CLI，兼顾既有设备码多账号隔离）
- 直接依赖 [01 本机免登录底座、同源安全边界与旧数据兼容](01-local-noauth-security-base.md)
- 初始状态 `ready-for-agent`（前置票 01 候选 `d50b503` 已独立验收 PASS）

## 范围与文件所有权边界

- **In Scope**：
  - 支持探测与读取本机官方 Codex CLI 登录态（默认 `~/.codex/auth.json`，支持通过受控环境变量如 `QUOTA_CODEX_AUTH_FILE` 在测试中隔离注入路径）；
  - 在配置管理「添加订阅 → Codex」提供「一键绑定本机已登录 Codex」与既有「设备码授权添加新账号」两种入口；
  - 有效本机凭据下点击一键绑定即创建账号并查询官方额度窗口（5 小时 / 每周余量及重置时间）；缺失或损坏时展示清晰中文原因且不创建坏记录；
  - 复用本机登录态的账号与通过设备码新增的第二个 Codex 账号完全隔离（刷新、重授权、删除互不干扰），且绝不泄露原始 Token 到前端或日志。
- **Out of Scope**：
  - 不移除既有设备码授权；不修改 Google AI（03 票）、`/tray` 浮窗（04 票）及 C# 托盘宿主（05 票）。
- **允许修改的文件范围**：
  - `quota_dashboard/sources/codex.py`、`quota_dashboard/codex_auth.py`、`quota_dashboard/accounts.py`、`quota_dashboard/api.py`、`quota_dashboard/server.py`、`quota_dashboard/static/app.js`、`quota_dashboard/static/styles.css`；
  - 新增/更新 Codex 本机绑定契约测试与实现侧测试。

## 权威上下文与已被否决方案

- 权威原件：`spec/implement/subscription-management.md`（提交 `beaede5`）、`GLOSSARY.md`、`quota_dashboard/sources/codex.py`、`quota_dashboard/codex_auth.py`、`quota_dashboard/accounts.py`；
- 已被否决方案：禁止去掉多 Codex 账号设备码授权，禁止把本机 `auth.json` 原始 Token 回显到页面或接口 JSON。

## 验证入口

在隔离的 `QUOTA_CODEX_AUTH_FILE` 与受控 `QUOTA_CODEX_BASE_URL` 下，通过配置管理网页与 API 验证有效凭据一键绑定、凭据缺失/损坏拒绝绑定、再叠加设备码添加第二个 Codex 账号及删除隔离。

## 通过条件

- [ ] 本机 `auth.json` 有效时，从「添加订阅 → Codex」点击「一键绑定本机已登录 Codex」，创建并绑定账号，总览展示各官方周期窗口余量与重置时间，接口与页面不泄露 Token。
- [ ] 本机 `auth.json` 缺失或 JSON 损坏/缺少可用令牌时，给出清晰中文提示且账号列表不新增记录。
- [ ] 在已有本机绑定账号的基础上，通过设备码授权添加第二个 Codex 账号；两账号刷新、改名、删除互不影响。
- [ ] 统一入口 `pwsh -NoProfile -File scripts/test.ps1` 全绿。

## 交付回执

- 等待前置票 01 独立验收通过。
