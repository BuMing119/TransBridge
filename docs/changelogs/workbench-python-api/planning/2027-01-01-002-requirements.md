# 补齐 FR36 需求与验收

2027-01-01 · Epic `workbench-python-api` · 需求草稿 · 尚未实施

[首次规划](2027-01-01-001-python-sdk-plan.md)只引用已有需求，缺少独立的用户行为与验收依据。本次按用户追问补齐，平台、默认权限和审核方式仍为建议。

- 新增 [FR36 正文](../../../requirements/workbench-python-api.md)。分别规定连接、权限、实时状态、脚本分析、工作台控制、上下文、审核、恢复和安装兼容，每项附验收场景。
- 在[需求总表](../../../requirements.md#fr36)登记 FR36 和变更历史，更新[文档索引](../../../INDEX.md)的需求入口和编号范围。
- [ADR-060](../../../adr/060-workbench-python-api.md)关联 FR36，明确授权筛选结果后更改条件不能扩权。[实施计划](../../../../plans/workbench-python-api/plan.md)增加九项需求与十二个 Story 的对照表。[计划索引](../../../../plans/INDEX.md)和[增量索引](../../INDEX.md)补充入口。

通过 `uv run --offline --no-sync --no-cache python -IB -` 从标准输入检查需求编号、验收场景、Story 覆盖、相对链接及锚点，`git diff --check` 通过。本次只改文档，未重跑 pytest、Ruff 或客户端联调。实现和产品验收留在 S01～S12。
