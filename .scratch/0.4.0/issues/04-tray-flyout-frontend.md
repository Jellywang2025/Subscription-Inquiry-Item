# 04 · 托盘毛玻璃双主题浮窗前端 `/tray`

- 产品版本 `0.4.0`
- 规格基线 [个人订阅管理系统统一 Spec](../../../spec/implement/subscription-management.md)，提交 `beaede50d244a9e95665d4c151662fd8e8cdcac3`
- 验收编号 `AC-13`（`/tray` 双主题毛玻璃浮窗、卡片折叠展开明细、立即刷新与超高滚动）
- 直接依赖 [01 本机免登录底座、同源安全边界与旧数据兼容](01-local-noauth-security-base.md)（可与 02、03 并行开发，并统一对齐 Codex 与 Google 快照展示字段）
- 初始状态 `ready-for-agent`（前置票 01 候选 `d50b503` 已独立验收 PASS）

## 范围与文件所有权边界

- **In Scope**：
  - 提供独立紧凑浮窗页面端点 `/tray`（宽约 `356 px`），严格对齐老板核准的双主题视觉基线 [tray-dark.html](../../../spec/visuals/0.4.0/tray-dark.html) 与 [tray-light.html](../../../spec/visuals/0.4.0/tray-light.html)；
  - 通过 `prefers-color-scheme`（以及宿主可注入的主题/降级 class）自动切换深色毛玻璃与浅色毛玻璃表面；WebView2 模式下背景全透明，同时提供透明关闭/Win10 时的深/浅实色退让样式；
  - 顶栏含仪表盘图标+「订阅用量」、最近同步时间、「立即刷新」图标按钮（带动效并调用后端刷新）、「配置管理」齿轮图标按钮（通过统一外链/宿主桥接入口打开本地管理页，浏览器直接预览时新标签打开 `/`）；
  - 订阅卡片区完整呈现 Codex、DeepSeek、MiMo 与 Google AI（若尚未接入 03 快照端点则优雅兼容）：支持点击任意卡片就地手风琴展开/收起明细；低额（如 ≤ 35%）暖色提示、单卡失败保留旧值与原成功时间并柔和标示原因，零弹窗打扰；
  - 点开 `/tray` 默认立即读取后端缓存展示，不自动发起上游平台刷新；账号超屏时纵向平滑滚动、严禁出现横向滚动条；无订阅时显示清爽引导进入配置管理。
  - 暴露与原生宿主（05 票）约定的轻量化桥接协议（如 `window.chrome.webview.postMessage` / URL 白名单外链请求、页面首帧就绪信号、立即刷新触发钩子），在普通浏览器下优雅降级。
- **Out of Scope**：
  - 不在 356 px 浮窗内塞入账号增删改表单；不实现 C# Win32 托盘宿主（归 05 票）。
- **允许修改的文件范围**：
  - `quota_dashboard/static/tray.html`（新增）、`quota_dashboard/static/tray.css`（新增）、`quota_dashboard/static/tray.js`（新增）、`quota_dashboard/server.py`（增加 `/tray` 路由）、`scripts/test.ps1`（将 `tray.js` 纳入 `node --check`）；
  - 新增 `/tray` 双主题与交互契约测试（`tests/contract/test_tray_ui.py`）。

## 权威上下文与已被否决方案

- 权威原件：`spec/implement/subscription-management.md`（提交 `beaede5`）、`spec/visuals/0.4.0/tray-dark.html`、`spec/visuals/0.4.0/tray-light.html`、`GLOSSARY.md`、`quota_dashboard/api.py`；
- 已被否决方案：禁止把账号增删改重表单塞进浮窗；禁止打开浮窗时自动轮询刷上游接口；禁止弹出系统/浏览器 alert 弹窗打扰；禁止在前端残留任何 Mock/演示按钮或开发向文案。

## 验证入口

通过无头浏览器契约测试（CDP）在 `356 px` 视口下分别模拟深色与浅色 `prefers-color-scheme` 及实色降级态加载 `/tray`，验证初始缓存秒开（零自动上游请求）、四平台卡片渲染、折叠/展开明细、低额预警与单卡失败保留旧值、手动点击刷新、外链/配置管理桥接回调、以及多账号纵向滚动无横向溢出。

## 通过条件

- [ ] `/tray` 在深色与浅色 `prefers-color-scheme` 下均准确呈现核准视觉层级，支持透明背景与深/浅实色退让类，356 px 宽度无横向滚动条。
- [ ] 初次打开 `/tray` 只读缓存展示，不触发上游平台刷新请求；点击顶栏「立即刷新」后触发刷新并更新同步时间与卡片值。
- [ ] 任意订阅卡点击可就地展开对应明细（Codex 窗口重置/套餐/续费、DeepSeek 充值/赠金、MiMo 现金/赠金/授信/冻结、Google AI 来源/快照接收时间/两项官方外链），再点收起。
- [ ] 低额预警与单卡刷新失败仅卡内柔和提示（失败保留旧值与原成功时间），无阻塞弹窗；多账号超屏时纵向平滑滚动。
- [ ] `node --check` 覆盖 `tray.js`，统一入口 `pwsh -NoProfile -File scripts/test.ps1` 全绿。

## 交付回执

- 等待前置票 01 独立验收通过。
