# 测试约定

Spec 写定验收条件和关键用例。Antigravity 父会话通过 [Orca 编排](../docs/agents/orchestration.md) 调度全新独立 worktree 的 `Codex`（`gpt-6.2-sol` `ultra`）子会话编写契约红灯、执行固定 SHA 独立验收及最终跨模块终审；`Codex` 编码子会话（常规 `gpt-6.2-sol` `xhigh`，架构难题升格 `ultra`）负责实现侧测试、自测、OCR 审查与返修。

- 契约用例关联 `AC-xx`，从 Spec 约定的公开入口验证输出、错误和状态变化。入口相同时，复用参数化数据、共享夹具和运行器。人工复检按 Spec 执行。
- **混合模式契约红灯**：有明确公开契约或界面行为的切片，从实现前基线由 `Codex ultra` 子会话编写契约测试并执行红灯检查，记录本片 AC、基线 SHA、用例命令、退出码和实际结果。目标行为缺失对应 `RED_READY`，行为已有对应 `ALREADY_PASSES`（附真实覆盖证据），环境、入口或规格妨碍验证对应 `BLOCKED`。
- **独立验收与跨模块终审**：编码集成后，父会话在全新干净 worktree 拉起新的 `Codex ultra` 子会话，独立复跑关键契约用例与统一检查入口，记录 `PASS`、`FAIL` 或 `BLOCKED` 与实测证据；全部子票就绪后由 `Codex ultra` 对照原始需求、Spec 与完整集成 Diff 做跨模块整体意图终审。验收期间保持产品代码和契约测试原样。
- **诚实回执与四分类**：所有子会话汇报必须如实区分 `pass` / `fail` / `skip` / `not-run`，不得把环境受限导致的未运行伪装成通过或代码缺陷；CI/门禁失败按 [Orca 编排规范](../docs/agents/orchestration.md) 归类为本次改动引起、基础设施临时抖动、仓库既有问题或外部阻塞。
- 在待合入提交上先跑静态检查，再跑全量测试。首片确定技术栈后接入实际命令，Python 项目采用 `pyright` → `pytest` 的顺序。具体门禁和复验规则见[协作约定](../spec/governance/working-agreement.md)。

## 统一入口

本地、测试员与 CI 从仓库根目录执行同一个 Windows PowerShell 入口：

```powershell
pwsh -NoProfile -File scripts/test.ps1
# 受限环境系统临时目录不可写时，使用仓库内统一忽略目录
pwsh -NoProfile -File scripts/test.ps1 -TempRoot .tmp
```

入口在系统临时目录（或 `-TempRoot`）下创建唯一运行子目录，把 `QUOTA_STATE_FILE` 和 Codex、DeepSeek、MiMo 的服务地址隔离到本机不可达端点，按治理检查 → `pyright` → `node --check` → `pytest` 执行。失败时保留运行目录，打印日志路径和退出码；成功后只用 .NET 清理本次创建的目录。Windows Git Bash 从 `GIT_BASH` 解析，本机默认 `Git for Windows 自带的 bash.exe`，CI 使用 `C:\Program Files\Git\bin\bash.exe`。

`scripts/check-governance.sh` 的根目录临时项检查会拒绝 `.tmp-gov-red-*` 等根目录临时文件；`.tmp/` 是受限环境统一使用的忽略目录。
