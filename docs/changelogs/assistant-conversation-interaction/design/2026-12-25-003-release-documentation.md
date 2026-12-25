# 智能助手首发范围与实施状态整理

2026-12-25 · [assistant-conversation-interaction](../../../../plans/assistant-conversation-interaction/plan.md) · S01～S09 设计文档

本次在[首发范围确认记录](2026-12-25-002-release-scope-model-presets.md)基础上，将交接提示整理为正式条款、实施依赖和验收条件。动态委派已接入桌面开发版，首版发布检查尚未完成。FR7.18 和 FR7.19 的产品范围已确认，ADR-058 为提议，实施计划为草稿，九项工作均待实施。

## 文档修改

| 文件 | 修改内容与原因 |
|---|---|
| [需求](../../../requirements.md#fr7-18) | 统一 FR7.13、FR7.14、FR7.16、FR7.18 和 FR7.19 的错误展示、修改确认与选模要求。区分 FR13、FR30 既有交付和待实施的会话调整。 |
| [ADR-018](../../../adr/018-project-session-persistence-v2.md) | 区分会话归属、首发格式与独立项目存储规则，避免套用历史迁移流程。 |
| [ADR-031](../../../adr/031-native-llm-function-calling.md) | 区分普通悬空调用和委派受理回执，避免重启后重复补写结果。 |
| [ADR-040](../../../adr/040-assistant-user-request-lifecycle.md) | 取消旧摘录导入要求，统一完整历史、分段摘要和恢复规则。 |
| [ADR-041](../../../adr/041-assistant-context-compaction.md) | 同步状态查询后台提交的实际进度，区分同版本摘要恢复与旧摘录导入。 |
| [ADR-057](../../../adr/057-assistant-agent-delegation.md) | 分开记录委派接入、会话格式调整和发布验收状态。 |
| [ADR-058](../../../adr/058-assistant-conversation-interaction.md) | 明确操作授权、追加检查协议的合并条件、共享预设和回退边界。 |
| [桌面说明](../../../dev/assistant-agent-templates.md) | 按开发版操作、运行限额与首发示例组织，标明现有能力。 |
| [首发计划](../../../../plans/assistant-conversation-interaction/plan.md) | 移除接手指令，整理首发范围、任务依赖、技术风险、回退与验收证据。 |
| [动态委派计划](../../../../plans/assistant-agent-delegation/plan.md) | 明确原 S01～S18 的接入范围、S12 发布条件及 S15～S18 与首发计划的对应关系。 |
| [上下文计划](../../../../plans/assistant-context-compaction/plan.md) | 把旧摘录移除工作归入首发计划 S01，保留原 S08 验证结果与 S09 未测项目。 |
| [界面整改计划](../../../../plans/assistant-ui-remediation/plan.md) | 区分既有工程绑定和待实施的会话格式调整，保留此前的界面超时记录。 |
| [请求生命周期计划](../../../../plans/assistant-user-request-lifecycle/plan.md) | 区分最初交付的摘录、现行分段摘要和首发统一格式，避免沿用历史版本号。 |
| [文档索引](../../../INDEX.md) | 将两份助手计划移出历史交付区，更新架构状态和最新增量。 |
| [计划索引](../../../../plans/INDEX.md) | 单列智能助手首发计划与动态委派，关联三份既有计划的后续工作。 |
| [增量索引](../../INDEX.md) | 登记本次文档整理，保留前两份设计记录。 |

## 验证与限制

- `git status --short`、`git diff --cached --stat -- docs plans` 和 `git diff --unified=0 -- docs plans` 用于核对变更范围。未跟踪文件另行检查。
- `git diff --check -- docs plans` 通过。使用 `.venv/Scripts/python.exe -B -X utf8 -` 执行内存中的文档检查脚本，核对改动行及新增文档的链接、锚点、代码围栏、行尾空白、交接提示、任务编号、需求状态和首发计划引用路径。
- `uv run --offline --no-sync --no-cache ruff check src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check src tests` 通过。Ruff 提示部分缓存的包根目录不同。

仅修改文档。未执行 pytest、桌面交互、外部集成或真实模型评估。首发功能、追加检查协议合并及实际选模效果仍需按计划验证。
