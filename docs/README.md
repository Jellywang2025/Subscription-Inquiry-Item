# 项目文档

- [本地工单约定](agents/issue-tracker.md)说明工单、依赖和提交证据的入口。
- [分诊标签](agents/triage-labels.md)统一本地工单的处理状态。
- [领域文档约定](agents/domain.md)说明术语与架构决策的维护位置。
- [测试智能体调用约定](agents/tester-cli.md)说明 Codex 调用 `codex-tester`（默认 `gpt-6.2-sol` `ultra`）验证红灯和独立验收的输入及回执。
- [项目工单与验收索引](../spec/work-items/README.md)汇总 v0.1 各片结果和 CLI 调用索引。

接口说明和需要长期查阅的验收报告随首个对应切片在本目录新增，并链接至相关 Spec 或工单。日常工单留简明的验收结论与检查结果。形成关键架构取舍时，在 `docs/adr/` 记录决定和理由。
