# 智能助手首发确认策略、凭据隔离与消息路由

2026-12-25 · [assistant-conversation-interaction](../../../../plans/assistant-conversation-interaction/plan.md) · S01、S03、S04、S06～S09 设计修订

在[上次文档整理](2026-12-25-003-release-documentation.md)的基础上补齐五项审查意见及关联遗漏。产品范围已确认，ADR-058 仍为提议，首发计划仍为草稿。S01～S09 均待实施。

## 修改范围

| 文档 | 修改及原因 |
|---|---|
| [需求](../../../requirements.md#fr7-18) | 统一 FR7.13.8、FR7.14.4 和 FR7.18 的确认条件及单次失败提示。FR7.19 与 FR30 明确凭据隔离、发送时选择、接纳时保存、按绑定分批和同版本恢复。 |
| [ADR-040](../../../adr/040-assistant-user-request-lifecycle.md) | 修订决策 3，移除旧路由存档兼容要求，改用任务名称和业务信息澄清。不同模型的连续输入按原顺序分批，防止切换后改变已接纳消息的去向。 |
| [ADR-058](../../../adr/058-assistant-conversation-interaction.md) | 第 3 节补齐两种自动模式的确认规则及失败提示归属。第 4 节区分单模型环境变量与预设账户凭据，明确连接测试、重试和跨服务材料授权。 |
| [首发计划](../../../../plans/assistant-conversation-interaction/plan.md) | S01、S04 补同版本恢复与同名任务澄清。S03 纳入普通工具、计划与委派，以及主对话、连接、重试和上下文错误。S06～S09 加入全局变量与双服务并存、排队切换、重启和实际发送核验。 |
| [聊天与工作分流计划](../../../../plans/assistant-conversation-routing/plan.md) | 修订背景材料、任务定位与恢复条件，保留原 S01、S02 的历史验收结果。 |
| [请求生命周期计划](../../../../plans/assistant-user-request-lifecycle/plan.md) | 更新输入接纳和路由批次的约束，区分历史实现与待实施的模型绑定。 |
| [界面整改计划](../../../../plans/assistant-ui-remediation/plan.md) | 将旧存档兼容用例改为同版本重开及展示信息缺失用例，保留范围与归属校验。 |
| [桌面说明](../../../dev/assistant-agent-templates.md) | 首发示例说明自动模式关闭时的读取行为、排队消息的模型归属及失败后的可用操作。 |
| [文档索引](../../../INDEX.md) | 更新首发计划的最新增量链接。 |
| [增量索引](../../INDEX.md) | 登记本次修订，保留此前三份设计记录。 |

## 验证

- 使用 `git status --short`、`git diff --cached --stat -- docs plans` 和 `git diff --unified=0 -- docs plans` 核对范围，另行审阅未跟踪的文档。`git diff --check -- docs plans` 通过。
- 使用 `.venv/Scripts/python.exe -B -X utf8 -` 检查新增及变更内容的相对链接、锚点、代码围栏、空白、任务编号、引用路径及五项修订的相关条款。未发现旧路由兼容或要求用户输入内部编号的原表述。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 均通过。

本次只修改文档，未运行 pytest、GUI、外部集成或真实模型评估。计划中的确认次数、凭据隔离、错误提示和模型路由仍需在实现后验证。
