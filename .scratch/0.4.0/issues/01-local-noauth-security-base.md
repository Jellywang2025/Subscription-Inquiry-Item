# 01 · 本机免登录底座、同源安全边界与旧数据兼容

- 产品版本 `0.4.0`
- 规格基线 [个人订阅管理系统统一 Spec](../../../spec/implement/subscription-management.md)，提交 `beaede50d244a9e95665d4c151662fd8e8cdcac3`
- 验收编号 `AC-10`（纯本机免登录、同源安全边界与旧数据兼容），同步退役 `AC-01`，适配 `AC-02` 至 `AC-08` 免登录直达
- 直接依赖 无（可立即启动）
- 初始状态 `ready-for-agent`
- 交付状态 `verified-for-merge`（2026-12-02 固定候选 `d50b503` 经 `Codex ultra` 独立复验 PASS）

## 范围与文件所有权边界

- **In Scope**：
  - 彻底移除公网服务端密码登录模式：移除 `/login` 页面与认证流程、`auth.py` 密码会话门禁及页面退出登录入口，打开首页与配置管理零密码直达；
  - 本机后端严格仅监听 `127.0.0.1`，新增本机 `Host`（仅允许 `127.0.0.1` / `localhost` 回环主机）及写操作/敏感操作 `Origin` / `Referer` 同源校验（阻断跨站请求返回 `403`）；
  - 保持旧版 `0.2.0` 的 `state.json` 数据格式完全向后兼容（已有 DeepSeek / MiMo / Codex 账号、密钥、历史缓存与刷新间隔可直接回读）；
  - 同步迁移既有契约与单元测（退役登录相关测试，保留并验证 `AC-02` 至 `AC-08` 在本机免登录下的完整业务行为，确保 `scripts/test.ps1` 全绿）。
- **Out of Scope**：
  - 不实现 Codex 本机一键绑定（归 02 票）、Google AI 快照（归 03 票）、`/tray` 浮窗前端（归 04 票）及 C# 原生托盘宿主（归 05 票）。
- **允许修改的文件范围**：
  - `quota_dashboard/server.py`、`quota_dashboard/auth.py`（移除或退役）、`quota_dashboard/pages/login.html`（移除）、`quota_dashboard/launcher.py`、`quota_dashboard/api.py`、`quota_dashboard/storage.py`、`quota_dashboard/static/index.html`、`quota_dashboard/static/app.js`、`quota_dashboard/static/styles.css`；
  - 既有登录相关测试及 `AC-02~08` 适配测试（`tests/contract/test_subscription_*.py`、`tests/impl/test_admin_auth.py`、`tests/impl/test_route_protection.py`、`tests/impl/test_launcher.py` 等）。

## 权威上下文与已被否决方案

- 权威原件：`spec/implement/subscription-management.md`（提交 `beaede5`）、`GLOSSARY.md`、`docs/agents/orchestration.md`、`spec/governance/working-agreement.md`、`tests/README.md`；
- 已被否决方案：禁止保留「双模并存 / 管理员密码登录」；老板已拍板 0.4.0 彻底放弃服务端模式，只做 Windows 本机软件。

## 验证入口

从回环地址 `http://127.0.0.1:<port>/` 直接打开总览与配置管理（浏览器契约与 HTTP 契约），预置一份 `0.2.0` 格式的 `state.json`，测试免登录访问、旧 `/login` 退化、非回环 `Host` 和跨站 `Origin` 写请求拦截（403），并运行统一入口 `pwsh -NoProfile -File scripts/test.ps1`。

## 通过条件

- [x] 直接访问 `/`、配置管理与 `/api/*` 无需密码登录，不再 302 跳转至 `/login`，页面不再出现登录页与退出登录入口。
- [x] 非回环 `Host` 或携带跨站 `Origin` / `Referer` 的写请求（POST / DELETE）均被拒绝（`403`），本机状态文件未被篡改；同源本机回环请求及无 `Origin` 的本机工具请求行为符合安全边界。
- [x] 预置包含 DeepSeek、MiMo、Codex 与自定义刷新间隔的 `0.2.0` `state.json`，服务启动后完整回读全部账号、历史缓存与刷新间隔。
- [x] `AC-02` 至 `AC-08` 全部业务行为在本机免登录下保持通过，统一入口 `pwsh -NoProfile -File scripts/test.ps1` 全绿。

## 交付回执

- **红灯**：基线 `f2abc30`（子会话 `t01-red-noauth`，`Codex ultra`），结论 **`RED_READY`**。新增 `tests/contract/test_local_noauth_security.py`（`pyright` 退出 0；隔离 `pytest` 退出 1，32 fail / 0 pass / 0 skip / 0 error）。红灯交接 SHA：`d4d9de9`。
- **编码与 OCR**：子会话 `t01-impl-noauth`（`Codex xhigh`），首版提交 `c799c40`（`scripts/test.ps1` 210 pass / 36 skip / 0 fail；OCR v1.14.3 `deepseek-flash` 覆盖 24/24 文件、处置 2 条低风险发现后复扫零发现）；首轮 `Codex ultra` 独立验收（`t01-verify-noauth`）检出 `[::1]` 超出工单 IPv4 Host 白名单并判 `FAIL`；唤醒原编码子会话提交修复 `d50b503`（收紧白名单为 `127.0.0.1` 与 `localhost`，补齐 IPv6 403 回归测试；`scripts/test.ps1` 211 pass / 36 skip / 0 fail；OCR 复扫 `c799c40..d50b503` 零发现）。
- **独立复验**：固定候选 `d50b50369e0d392b08552abc221d06b0e97078a6` 在全新干净 worktree（`t01-verify-r2`，`Codex ultra`）复验，结论 **`PASS`**。`git diff d4d9de9..d50b503 -- tests/contract/test_local_noauth_security.py` 为空；`scripts/test.ps1 -TempRoot .tmp` 退出 0（211 pass / 36 skip / 0 fail）；定向复跑 `AC-10` 32/32、`test_route_protection.py` 42/42 全通过；工作树零残留。
