# 智能助手首发删减与共享模型预设交接

2026-12-25 · [assistant-conversation-interaction S01～S09](../../../../plans/assistant-conversation-interaction/plan.md) · 产品范围已确认，技术方案和实施计划待验证。

[上一份记录](2026-12-25-001-conversation-interaction.md)记录的是初稿。本次按用户确认的首发范围修订当前文档。交接从本页顶部的计划开始。尚无已发布的用户会话，不再承担旧对话兼容。删除面向用户的代理管理、跨工程汇总和自定义角色。保留按需分工和独立工程授权。用户与主助手使用同一份模型预设目录。

## 本轮变动

下表相对上一轮工作区，上一轮新增且尚未提交的文档按修订列出。产品代码和测试未改。

| 文档 | 变动及原因 |
|---|---|
| [需求](../../../requirements.md#fr7-18) | 修订 FR7.13、FR7.18、FR9.9、FR13 和 FR30，新增 FR7.19，明确删除项、主对话切换和按任务选模，取消旧对话互通验收 |
| [ADR-018](../../../adr/018-project-session-persistence-v2.md) | 移除旧会话自动补绑，保留可信归属和无工程对话边界 |
| [ADR-031](../../../adr/031-native-llm-function-calling.md) | 保留消息不重放，移除旧格式读取依赖 |
| [ADR-040](../../../adr/040-assistant-user-request-lifecycle.md) | 取消旧对话迁移和双向兼容，保留本版消息、执行和恢复约束 |
| [ADR-041](../../../adr/041-assistant-context-compaction.md) | 去除旧摘录导入要求，保留当前摘要链和模型切换后的上下文重建 |
| [ADR-057](../../../adr/057-assistant-agent-delegation.md) | 更新分派字段、受理顺序图、权限与首发存储边界，撤下模板和跨工程汇总 |
| [ADR-058](../../../adr/058-assistant-conversation-interaction.md) | 修订意图验证、界面分工和后续修改，加入预设可见字段、选择与实际发送规则 |
| [桌面说明](../../../dev/assistant-agent-templates.md) | 区分当前基线和目标示例，撤下已决定删除的配置教程 |
| [交接计划](../../../../plans/assistant-conversation-interaction/plan.md) | 将初稿重排为九项，补齐实施路径、选择示例、删改测试及联验命令 |
| [动态委派计划](../../../../plans/assistant-agent-delegation/plan.md) | 对齐 S01、S07、S12、S15～S18 和发布矩阵，替换跨版本验收 |
| [上下文计划](../../../../plans/assistant-context-compaction/plan.md) | S08 改为当前格式恢复，区分既有实施记录与待清理项 |
| [界面整改计划](../../../../plans/assistant-ui-remediation/plan.md) | 清空和工程绑定不再要求保留旧对话读写路径 |
| [请求生命周期计划](../../../../plans/assistant-user-request-lifecycle/plan.md) | 将会话迁移验收改为当前格式恢复及非会话存储保护 |
| [文档索引](../../../INDEX.md) | 标明当前交接入口、两项需求、提议及九项工作 |
| [计划索引](../../../../plans/INDEX.md) | 标明下一轮起点并区分底层原计划 |
| [增量索引](../../INDEX.md) | 登记本次范围变更，保留上一轮历史 |

## 验证

运行 `git status --short`、`git diff --cached --stat`、`git diff --check -- docs plans`，并用 `.venv/Scripts/python.exe -B -X utf8 -` 检查新增和变更内容的相对链接、锚点、代码围栏、空白、任务编号与代码测试路径，检查通过。仅交付文档，未运行 pytest、Ruff、GUI 或真实模型验证。合并追加检查协议仍须在实现时证明去重、授权和预算正确性。
