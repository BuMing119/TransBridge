# 智能助手对话交互需求与实施计划

2026-12-25 · [assistant-conversation-interaction](../../../../plans/assistant-conversation-interaction/plan.md) · S01～S05 设计阶段

本次先在本地 dev 分支保存上一版代码与测试（`b37a5d19`）及配套文档（`c8d13e0f`）。以下增量相对此基线，仅包含新一轮需求和设计文档。现有工作流技能变动和运行检查点未纳入。

## 变更

| 文件 | 操作与原因 |
|---|---|
| [需求](../../../requirements.md#fr7-18) | 新增 FR7.18 草稿，定义检查、补充、修改和异常提示的可见行为。修订 FR7.13.6、FR7.13.9 和 FR7.14 关于接入状态及观测信息的旧要求，避免强制常驻技术明细。 |
| [ADR-058](../../../adr/058-assistant-conversation-interaction.md) | 新增提议，明确用户输入与点击的来源、授权和去重，隔离业务内容与诊断，规定历史兼容和回退。 |
| [交互计划](../../../../plans/assistant-conversation-interaction/plan.md) | 新增 5 项待实施工作及对话和验收样例，覆盖错误、进度、建议、对话控制和联验。 |
| [动态委派计划](../../../../plans/assistant-agent-delegation/plan.md) | 修改 S12 的展示要求和 S16 的追加语义，保留既有发布条件。 |
| [桌面使用说明](../../../dev/assistant-agent-templates.md) | 标明当前版本用法，避免把拟议交互当作可用功能。 |
| [文档索引](../../../INDEX.md) | 更新需求、架构、计划和变更入口，区分已接入功能与草稿。 |
| [计划索引](../../../../plans/INDEX.md) | 登记新计划，标明待实现。 |
| [增量索引](../../INDEX.md) | 登记本次设计记录。 |

## 验证与限制

上一版提交前执行以下命令。离线测试 174 项通过，第三方模块有 3 条弃用警告。Ruff 两项通过，两个提交均通过暂存差异检查。

```powershell
uv run --offline --no-sync --no-cache pytest tests/application/assistant_agents tests/smart_assistant/agents tests/ui/tools/smart_assistant/test_desktop_agent_journey.py tests/ui/tools/smart_assistant/test_agent_result_review.py tests/ui/tools/smart_assistant/test_agent_binding.py tests/persistence/test_session_compatibility.py -m "not llm and not integration" -q --tb=short -rs
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --cached --check
```

文档以 `git diff --check -- docs plans` 和本地 Python 脚本检查新增及修改行的链接、锚点、新文件空白与计划引用。检查通过。未运行全仓、联网模型或外部集成测试。新交互尚未实现，旧版测试结果不作为新交互的功能、视觉或模型语义验收。
