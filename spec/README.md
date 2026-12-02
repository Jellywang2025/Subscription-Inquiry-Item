# 规格与工单

每个业务目标维护一份 Spec。同一个版本可以交接多个切片。本地工单引用对应版本和验收编号。

## 个人订阅管理 0.4.0（Windows 本机托盘毛玻璃版）

老板于 2026-12-02 定稿 [统一 Spec 0.4.0](implement/subscription-management.md)（规格基线提交 `beaede5`）与双主题视觉基线（[深色](visuals/0.4.0/tray-dark.html) · [浅色](visuals/0.4.0/tray-light.html)），将项目彻底转为纯 Windows 本机托盘毛玻璃软件（移除服务端密码登录页），聚焦 Codex、DeepSeek、MiMo 与 Google AI（严守官方允许方式：仅被动读取官方 `statusLine` 本机快照 + 官方网页入口）。进度与版本同步见 [GitHub Issue #10](https://github.com/Jellywang2025/Subscription-Inquiry-Item/issues/10)，单一集成交付见 [PR #11](https://github.com/Jellywang2025/Subscription-Inquiry-Item/pull/11)。

本版按 [Orca 多会话编排规范](../docs/agents/orchestration.md) 在集成分支 `feat/windows-tray-0.4.0` 完成以下 5 张本地实施工单，全部 5 票均已通过 `Codex ultra` 独立验收与全量跨模块整体意图终审 `PASS`（最终代码候选 `aa799c0`，本地全量门禁 291 passed / 36 skipped / 0 failed）：

| 本地工单 | 直接依赖 | 主验收编号 |
| --- | --- | --- |
| [01 本机免登录底座、同源安全边界与旧数据兼容](../.scratch/0.4.0/issues/01-local-noauth-security-base.md) | 无 | `AC-10` + 适配 `AC-02~08` |
| [02 Codex 一键绑定本机已登录 CLI](../.scratch/0.4.0/issues/02-codex-local-bind.md) | 01 | `AC-11` |
| [03 Google AI 官方状态栏只读快照与官方网页入口](../.scratch/0.4.0/issues/03-google-statusline-snapshot.md) | 01 | `AC-12` |
| [04 托盘毛玻璃双主题浮窗前端 `/tray`](../.scratch/0.4.0/issues/04-tray-flyout-frontend.md) | 01 | `AC-13` |
| [05 Windows 原生托盘宿主、系统主题联动、开机自启与统一门禁](../.scratch/0.4.0/issues/05-windows-native-tray-host.md) | 02、03、04 | `AC-14`、`AC-15` |

## 历史版本记录

- **个人订阅管理 0.3.0（已终止）**：原服务端 Google OAuth + 后台 `agy` 轮询方案因实测受阻（`Client does not support Google TOS`）且触及个人订阅限制，已于 2026-12-02 经老板批准关闭 PR #7 与 Issue #6，未合入 `main`。
- **个人订阅管理 0.2.0（已交付）**：提交 `934c183` 固定了服务端网页版规格与 `AC-01` 至 `AC-09`，已通过 PR #4 合入 `main`；本版 `0.4.0` 在其基础上演进为纯 Windows 本机托盘版并退役 `AC-01` 密码登录。
- **个人订阅额度看板 v0.1（已归档）**：规格已归档，9 张本地工单已交付。参见[已确认规格](archived/personal-quota-dashboard.md)、[工单及验收索引](work-items/README.md)。
- **协作试点**：[协作试点规范](implement/collaboration-pilot.md)覆盖共享 PR 的测试入口与 CLI 留档。进度与结果见 [试点 PR](https://github.com/Jellywang2025/Subscription-Inquiry-Item/pull/3)。

## 目录

| 目录 | 用途 | 进入条件 |
| --- | --- | --- |
| `governance/` | [协作约定](governance/working-agreement.md)与[规格模板](governance/spec-template.md) | 长期使用的协作规则或模板 |
| `planned/` | 规划中的业务规格 | 已明确要讨论的业务目标 |
| `implement/` | 已确认、正在推进的业务规格 | 老板确认当前版本 |
| `visuals/` | 核准的视觉交互基线原件 | 老板确认界面视觉方案 |
| `archived/` | 已完成的业务规格与验收索引 | 所有相关切片已验收并合入 |
| `work-items/` | [本地工单与验收证据](work-items/README.md) | 已确认规格可拆成独立验收的切片 |

有业务规格时再创建相应目录，将同一文件随状态移动。历史工单用提交 SHA 和文件路径引用当时所依据的版本。
