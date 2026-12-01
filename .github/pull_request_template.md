# <版本或主题>

按 [统一 Spec <版本>](spec/implement/<文件名>.md)（提交 `<sha>`）通过 Orca 多会话编排交付。Antigravity 父会话统筹，每票经 `Codex ultra` 契约红灯（适用时） → `Codex xhigh` 独立 worktree 实现自测 + OCR（DeepSeek Flash）审查 → `Codex ultra` 独立验收，并在全票集齐后完成 `Codex ultra` 跨模块整体意图终审，回执回填至 [工单](.scratch/<版本>/issues/)。

## 设计期有界 POC 与已否决方案（如有）

- POC 结论与未合入说明：<无则写「无」>

## 工单进度

| 工单 | AC | 红灯 SHA | 编码/OCR | `Codex ultra` 独立验收 | 候选 SHA |
| --- | --- | --- | --- | --- | --- |
| [01 <票名>](.scratch/<版本>/issues/01-<文件名>.md) | AC-01 | `<sha / 不适用>` | ✅ 自测 + OCR | ✅ PASS | `<sha>` |

## 验收与门禁证据

- `Codex ultra` 最终跨模块整体意图终审：<结论与候选 SHA>
- 统一入口 `pwsh -NoProfile -File scripts/test.ps1`：<通过数> passed，<跳过数> skipped，<失败/未运行如实注明>
- 线上 CI（`<sha>`）：`governance` 与 `windows-tests` 结论（如曾有失败，注明四分类归因与处置）
- 真机或人工复检：<结果>

## 未完成、已知风险与待清理子会话清单

- 未完成 / 剩余风险：<没有就写「无」>
- 待老板确认后清理的 Orca 子会话与 worktree（显式标注阶段 1 POC 会话）：<清单或「无」>
