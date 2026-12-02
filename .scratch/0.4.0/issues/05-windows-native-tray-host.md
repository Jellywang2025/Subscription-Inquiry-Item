# 05 · Windows 原生托盘宿主、系统主题联动、开机自启与统一门禁

- 产品版本 `0.4.0`
- 规格基线 [个人订阅管理系统统一 Spec](../../../spec/implement/subscription-management.md)，提交 `beaede50d244a9e95665d4c151662fd8e8cdcac3`
- 验收编号 `AC-14`（Windows 原生托盘宿主生命周期、Acrylic、主题切换、防抖与开机自启）、`AC-15`（统一门禁与解锁桌面目视验收）
- 直接依赖 [02 Codex 一键绑定本机已登录 CLI](02-codex-local-bind.md)、[03 Google AI 官方状态栏只读快照与官方网页入口](03-google-statusline-snapshot.md)、[04 托盘毛玻璃双主题浮窗前端 `/tray`](04-tray-flyout-frontend.md)
- 初始状态 `ready-for-agent`（前置票 02 `11884b5`、03 `226094c`、04 `de2f2a1` 均已独立验收 PASS）
- 交付状态 `verified-for-merge`（2026-12-02 固定候选 `ba3bb55` 经 `Codex ultra` 独立复验 PASS；跨模块终审两项体验偏差正在定向收尾，解锁桌面目视与实号 `agy 1.5.20` 对照留待真机复检）

## 范围与文件所有权边界

- **In Scope**：
  - 实现轻量 Windows 原生托盘宿主（C# WinExe + Win32 `Shell_NotifyIconW` + 直接 WebView2 控制器 + DWM Desktop Acrylic / 实色降级，无黑框），由本机自带 `.NET Framework csc.exe` 与固定版本 WebView2 SDK 构建；
  - 自动拉起并托管本机 Python 后端进程（通过绑定 `127.0.0.1` 的端口与启动身份握手确认归属，绝不盲目附着未知进程）；支持单实例互斥（二次启动仅唤起已有浮窗，不重复起后端）；
  - 实现右下角工作区贴边定位（支持 96/144/192 DPI 与多屏负坐标夹紧）、首次冷启动等 `/tray` 首帧就绪后显示（杜绝白屏闪烁）、左键切换+失焦+`Esc`（含 WebView2 聚焦态）+点击托盘图标防抖状态机、Explorer 重启重建图标；
  - 实现 Windows 系统主题实时联动：监听 `WM_SETTINGCHANGE`（`ImmersiveColorSet`），同步切换 Win11 Desktop Acrylic 的 `DWMWA_USE_IMMERSIVE_DARK_MODE`（深/浅）及 Win10/关闭透明下的深/浅实色底色，并与 WebView2 `/tray` 主题一致；
  - 实现原生右键菜单：`立即刷新`、`打开配置管理`、`开机自动启动`（默认关闭，勾选切换写入当前用户 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，测试使用受控隔离键）、`退出`（注销托盘、销毁 WebView2 并干净停止托管的 Python 后端，零残留进程）；
  - 外链桥接严格白名单校验（仅允许本机配置管理页、`https://one.google.com/ai/activity`、`https://gemini.google.com/`）并交由系统默认浏览器打开，禁止 WebView2 顶层任意跳转与未授权弹窗；
  - 将原生宿主构建与状态机/布局/回环回调测试接入统一测试与 CI 流程（`.github/workflows/ci.yml`、`scripts/test.ps1`），更新 `README.md` 启动说明；配合老板在解锁桌面完成 `AC-15` 实机目视验收。
- **Out of Scope**：
  - 不在 `pyproject.toml` 引入 `pystray`、`pywebview`、`pythonnet` 等重型 Python 桌面依赖；不打包内置 Python 解释器的免环境单文件大包（留待 `0.4.1`）。
- **允许修改的文件范围**：
  - `native/`（新增 C# 托盘宿主源码、构建脚本与自测入口）、`quota_dashboard/launcher.py`、`quota_dashboard/__main__.py`、`quota_dashboard/server.py`（健康/身份握手端点）、`scripts/test.ps1`、`.github/workflows/ci.yml`、`README.md`；
  - 新增原生宿主与端到端集成测试（`tests/contract/test_windows_tray_host.py` 等）。

## 权威上下文与已被否决方案

- 权威原件：`spec/implement/subscription-management.md`（提交 `beaede5`）、`spec/visuals/0.4.0/tray-dark.html`、`spec/visuals/0.4.0/tray-light.html`、`quota_dashboard/launcher.py`、POC-2 证据报告（仅作参考不直接合入代码：`C:/Users/Administrator/orca/workspaces/Subscription-Inquiry-Item-public/poc-win-tray-acrylic/poc_report_win_tray.md`）；
- 已被否决方案：
  1. 严禁使用 `pystray + pywebview`；
  2. 严禁为 Win10 引入非官方 Acrylic Hack；
  3. 严禁在自动化测试中修改老板真实的开机启动注册表键。

## 验证入口

运行原生宿主构建脚本、状态机/虚拟屏幕 DPI 布局/外链白名单/隔离 Run 键自测、回环 HTTP + 真实 WebView2 回调与单实例/退出清理集成测试，以及统一入口 `pwsh -NoProfile -File scripts/test.ps1`；最后由老板在解锁的 Windows 11 桌面完成真机键鼠、深/浅主题实时切换、Acrylic 像素观感与防闪屏目视复检。

## 通过条件

- [x] 无黑框 C# WinExe 构建通过，托管拉起本机 Python 后端并经身份握手确认；退出后托盘注销、宿主与 Python 进程均干净退出无残留。
- [x] 左键开合、外部失焦、`Esc`（含 WebView2 焦点态）、托盘点击防抖、多屏/高 DPI 夹紧定位、Explorer 重启重建图标与单实例唤醒全部通过自动化验证。
- [x] Win11 Desktop Acrylic 与系统圆角按系统深/浅主题实时切换（`WM_SETTINGCHANGE`），Win10/关闭透明分支准确退让为深/浅实色圆角，首次冷启动等 `/tray` 就绪后再展示。
- [x] 右键菜单四项功能全部生效，「开机自动启动」默认关闭且在受控注册表路径切换准确；WebView2 拦截未授权跳转，仅白名单外链交系统默认浏览器打开。
- [ ] 本地与 GitHub Actions `windows-tests` 全绿；老板完成解锁桌面实机目视验收与实号 `agy 1.5.20` 对照。（本地自动化 277 pass / 36 skip / 0 fail 已 PASS；CI、解锁桌面目视与实号对照待执行）

## 交付回执

- **红灯**：基线 `fcca250`（子会话 `t05-red-native-host`，`Codex ultra`），结论 **`RED_READY`**。新增 `tests/contract/test_windows_tray_host.py`（10/10 预期红灯，交接 SHA `99cb69e`）。
- **编码与 OCR**：子会话 `t05-impl-native-host`（`Codex xhigh`），初版提交 `84450d1`（17 个文件，统一门禁 276 pass / 36 skip / 0 fail，OCR 17/17 零发现）；首轮 `Codex ultra` 独立验收（`t05-verify-native-host`）检出仓库外构建从非项目目录无参自启找不到 `quota_dashboard` 并判 `FAIL`；唤醒原编码子会话提交修复 `ba3bb55`（构建输出旁生成 `QuotaTray.runtime.json` + 回退定位 + 新增先红后绿回归 `tests/impl/test_tray_startup_outside_repo.py`；统一门禁 277 pass / 36 skip / 0 fail；OCR 复扫 5/5 零发现；残留进程 0）。
- **独立复验**：固定候选 `ba3bb551c8b239f5363bc259b6678a33c3a7ff12` 在全新干净 worktree（`t040-final-review`，`Codex ultra`）完成 05 票复验，结论 **`05 票复验: PASS`**（`scripts/test.ps1 -TempRoot .tmp` 277 pass / 36 skip / 0 fail，定向 12/12 全通，残留进程 0，工作树零残留）。同会话跨模块终审检出 2 项跨模块体验偏差（持久浮窗重开未重读最新本地缓存、右键刷新非 200 弹系统弹窗），正在定向修复与终审复验中。
