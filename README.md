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

## 个人订阅额度看板

Windows 本机双击 `start-dashboard.bat` 打开看板；服务已在运行时再次双击，直接打开同一看板。命令行等价入口为 `python -m quota_dashboard [--port N]`（默认端口 8765）。

技术栈：Python 3.12+ 标准库（无运行时第三方依赖），页面为原生 HTML/CSS/JS。本地开发先安装锁定的开发依赖，再从上面的统一入口执行检查：

```powershell
uv venv --python 3.12 .venv
uv sync --locked  # 按 uv.lock 安装 dev 依赖（pytest、pyright）
pwsh -NoProfile -File scripts/test.ps1
```

入口优先使用 `.venv\Scripts\python.exe`；受限沙箱不允许执行该解释器时，改用它从 uv 下载的 Python 3.12 裸解释器（按实际安装版本解析，不绑死补丁号），并通过 `PYTHONPATH` 复用 `.venv\Lib\site-packages` 中已装的依赖。

浏览器契约用例需要 Chrome 和 Node.js 22+。契约用例位于 `tests/contract/`，从启动入口与本机服务验证 Spec 的 AC。实现侧用例位于 `tests/impl/`。
