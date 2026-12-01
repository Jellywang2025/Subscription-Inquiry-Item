# 项目文档

- [本地工单约定](agents/issue-tracker.md)说明工单、依赖和提交证据的入口。
- [分诊标签](agents/triage-labels.md)统一本地工单的处理状态。
- [领域文档约定](agents/domain.md)说明术语与架构决策的维护位置。
- [Orca 编排规范](agents/orchestration.md)说明父会话（Antigravity）编排 6 类独立 worktree 子会话（POC、契约红灯、`Codex xhigh` 编码、`Codex ultra` 独立验收与跨模块终审、CI 监控）的规则与审批红线。
- [OCR 审查约定](agents/open-code-review.md)说明编码子会话交付前的 DeepSeek Flash 差异审查流程。
- [项目工单与验收索引](../spec/work-items/README.md)汇总 v0.1 各片结果与历史记录。

接口说明和需要长期查阅的验收报告随首个对应切片在本目录新增，并链接至相关 Spec 或工单。日常工单留简明的验收结论与检查结果。形成关键架构取舍时，在 `docs/adr/` 记录决定和理由。
