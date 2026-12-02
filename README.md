# Antigravity × Codex（Orca 多会话编排）项目协作

本项目采用 Orca 原生父子多会话编排：当前 Orca 中的 **Antigravity（Gemini Neon）** 作为唯一面向老板的父编排会话，负责需求澄清、Spec 编写、拆票及全流程监督；实现、设计期有界 POC、契约红灯与独立验收/终审均由父会话通过 `orca orchestration` 派发至独立 worktree 的 **Codex** 子会话完成（常规实现使用 `gpt-6.2-sol` `xhigh` 并配 OCR DeepSeek Flash 审查；契约红灯、独立验收与跨模块终审使用全新干净 worktree 的 `gpt-6.2-sol` `ultra` 子会话）。

- [协作入口](AGENTS.md)是父会话与所有子会话开始工作的总入口。
- [Orca 编排规范](docs/agents/orchestration.md)定义 6 类子会话路由、权威长上下文、审批红线与失败四分类。
- [规格与工单](spec/README.md)包含规格、切片状态和验收证据入口。
- [已交付记录](spec/work-items/README.md)列出 v0.1 已完成的九项业务行为。
- [测试约定](tests/README.md)包含红灯契约、测试职责、诚实回执与本地全量检查。
- [文档索引](docs/README.md)指向工单约定、Orca 编排规则、OCR 审查与验收报告。

本地、独立验收子会话与 CI 共用 Windows PowerShell 测试入口（仓库根目录）：

```powershell
pwsh -NoProfile -File scripts/test.ps1
# 受限环境系统临时目录不可写时，改用仓库内统一忽略目录
pwsh -NoProfile -File scripts/test.ps1 -TempRoot .tmp
```

入口在系统临时目录（或 `-TempRoot`）下建立唯一运行子目录，把 `QUOTA_STATE_FILE` 和 Codex、DeepSeek、MiMo 的服务地址隔离到本机不可达端点，依次运行治理检查、`pyright`、`node --check` 和 `pytest`。失败时保留运行目录并打印日志路径与失败码；成功后只用 .NET 清理本次创建的目录。治理检查通过 `GIT_BASH` 调用 Git Bash，本机默认 `Git for Windows 自带的 bash.exe`，CI 使用 `C:\Program Files\Git\bin\bash.exe`。

`scripts/check-governance.sh` 保留既有 Git 差异空白检查，并检查关键文档入口、本地链接、规格归档状态和仓库根目录临时项。[GitHub Actions](.github/workflows/ci.yml)的治理作业调用同一治理脚本，Windows 作业调用同一测试入口，触发条件为提交进入 `main` 或提交面向 `main` 的 PR。

独立契约红灯（`red`）、独立验收（`verify`）与 PR 合并前跨模块终审均由父会话经 Orca 拉起全新干净 worktree 的 `Codex`（`gpt-6.2-sol` `ultra`）子会话执行，原始会话记录留存在本机 Orca 运行时，公开工单和 PR 只引用脱敏后的结论、固定 SHA 与证据摘要。详见 [Orca 编排规范](docs/agents/orchestration.md)。

## 个人订阅额度看板 0.4.0 · Windows 托盘

首次使用需在 Windows x64 安装 Python 3.12+、PowerShell 7 和 [WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 137.0.3296.44 或更新版本。在仓库根目录构建一次，脚本会下载并校验锁定的 WebView2 SDK，再用 Windows 自带的 64 位 .NET Framework 编译器构建宿主。

```powershell
pwsh -NoProfile -File native/build.ps1
.\native\.build\QuotaTray.exe
```

此后双击 `native\.build\QuotaTray.exe` 即可启动。点击通知区域图标查看额度，右键可立即刷新、打开配置管理、启用开机自动启动或退出。宿主负责启动和停止回环 Python 服务，再次启动会打开已有托盘浮窗。宿主按顺序查找 `--python` 或 `QUOTA_TRAY_PYTHON` 指定的解释器绝对路径、项目 `.venv` 中的 Python、构建时记录的解释器，以及 `PATH` 中位于其他绝对目录的 `python.exe`。

与 `QuotaTray.exe` 同目录的 `QuotaTray.runtime.json` 会记录仓库根目录及构建时找到的解释器绝对路径。通过 `-OutputDirectory` 构建到仓库外时，请保留伴随配置供双击启动和 Windows 开机自启使用。移动仓库后重新构建，或用 `--repo-root` 或 `QUOTA_TRAY_REPO_ROOT` 指定仓库根目录的绝对路径。

Windows 11 Build 22621 起，启用系统透明效果时显示 Desktop Acrylic。Windows 10、较早的 Windows 11 或关闭透明效果时显示随系统主题切换的实色圆角。可通过 `QuotaTray.exe --solid` 主动使用实色。

只使用浏览器时，双击 `start-dashboard.bat` 或运行 `python -m quota_dashboard [--port N]`（默认 8765）。浏览器入口可复用同端口上通过健康探测的看板服务。托盘默认选择空闲回环端口，也可通过 `QuotaTray.exe --port N` 指定端口。

技术栈：Python 3.12+ 标准库（无运行时第三方依赖），页面为原生 HTML/CSS/JS。本地开发先安装锁定的开发依赖，再从上面的统一入口执行检查：

```powershell
uv venv --python 3.12 .venv
uv sync --locked  # 按 uv.lock 安装 dev 依赖（pytest、pyright）
pwsh -NoProfile -File scripts/test.ps1
```

入口优先使用 `.venv\Scripts\python.exe`；受限沙箱不允许执行该解释器时，改用它从 uv 下载的 Python 3.12 裸解释器（按实际安装版本解析，不绑死补丁号），并通过 `PYTHONPATH` 复用 `.venv\Lib\site-packages` 中已装的依赖。

浏览器契约用例需要 Chrome 和 Node.js 22+。原生托盘契约会在临时目录构建宿主、使用隔离的开机自启测试键和 WebView2 数据目录，并验证托盘窗口消息、主题回读与后端退出。实际桌面观感和真实键鼠操作需要在解锁桌面复验。契约用例位于 `tests/contract/`，实现侧用例位于 `tests/impl/`。
