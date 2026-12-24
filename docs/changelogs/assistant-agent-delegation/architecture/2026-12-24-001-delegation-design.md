# 智能助手动态委派需求与架构决策

2026-12-24 · Epic [assistant-agent-delegation](../../../../plans/assistant-agent-delegation/plan.md) · 架构与规划 · [FR7.13.6](../../../requirements.md#fr7-13-6) · [ADR-057](../../../adr/057-assistant-agent-delegation.md)

## 变更动机

用户确认由主代理按目标决定直调、工作流或动态委派。旧文档要求恢复按业务角色分派的专用线程，现有图只执行工具，注册的角色没有独立模型循环。本次把实施依据统一到原请求下的受限调查、统一后台任务和集中提交。仅改文档，未交付运行能力。

## 逐文件记录

以下路径相对仓库根目录。

| 文件 | 操作与原因 |
|---|---|
| `docs/requirements.md` | 重写 FR7.13.6 的 12 项要求，校正旧 Phase 2 完成声明。同步技能、护栏、图、观测、MCP、工作台查询、FR9 与 FR11 的适用边界，补充变更历史。 |
| `docs/adr/057-assistant-agent-delegation.md` | 新增已接受的主决策，明确受理回执、运行身份、权限、结果归属、预算、迁移及回退。 |
| `docs/adr/008-smart-assistant-code-layering.md` | 将原角色分派与共享上下文设计归入历史，保留其动机和公开接口兼容条件。 |
| `docs/adr/011-graph-orchestration-engine.md` | 将图角色字段限定为历史元数据，分清条件图与自主调查。 |
| `docs/adr/012-safety-observability-mcp.md` | 收紧入口许可与内部工具可见性，明确用量归属和 MCP 按名校验。 |
| `docs/adr/031-native-llm-function-calling.md` | 区分路由、主轮、子运行，明确委派只有一条控制回执。 |
| `docs/adr/040-assistant-user-request-lifecycle.md` | 明确前台租约释放后的授权、分项控制、失联恢复以及委派结果的证据边界。 |
| `docs/adr/041-assistant-context-compaction.md` | 分离主会话上下文与子历史，约束状态投射、分页回查和用量统计。 |
| `plans/assistant-agent-delegation/plan.md` | 新增七阶段、18 个 Story 的实施草稿，包含代码落点、依赖、验收、测试、故障注入和发布条件。 |
| `plans/agent-upgrade/plan.md` | 撤下 S06 旧授权、S07 线程分派及对应文件待办，改指当前计划。 |
| `plans/agent-upgrade/stories/story-06-agent-infrastructure.md` | 标明角色元数据兼容范围，替换旧授权的验收入口。 |
| `plans/agent-upgrade/stories/story-07-agent-orchestration.md` | 标为历史设计，保留原始设计背景。 |
| `plans/agent-tool-expansion/plan.md` | S13 撤下七个元工具和旧路由器修复要求，保留业务工具适配及 MCP 护栏。 |
| `plans/agent-tool-expansion/stories/story-13-agent-integration.md` | 明确固定角色路由仅供历史查阅。 |
| `plans/smart-assistant-qa-fix/plan.md` | 将 S05 的 M7 取消要求迁至动态委派 S11。 |
| `plans/smart-assistant-qa-fix/stories/story-05-thread-resource.md` | 撤下已删除线程的取消示例、实施步骤和文件清单，保留其他资源要求。 |
| `docs/INDEX.md` | 登记需求、决策、计划与本记录，标清旧方案替代范围。 |
| `plans/INDEX.md` | 加入草稿并同步三个旧计划的状态。 |
| `docs/changelogs/INDEX.md` | 添加本次架构记录入口。 |

## 验证与遗留

- 执行 `git status --short`、`git diff --cached -- docs plans`、`git diff -- docs plans` 和 `git diff --check -- docs plans`。本次差异仅涉及 Markdown，无暂存变更或空白错误。原有未跟踪的 `.transbridge/` 不在本次范围。
- 通过 PowerShell 逐项核对新增和变更行的相对链接、锚点、代码行引用、代码围栏、需求编号、阶段和 Story 顺序、依赖及验收字段，并用 `rg` 交叉检查历史入口和测试名。新增索引先于记录写入，初查时仅缺本记录的两个链接，写入后复核通过。
- 用户限定先不改代码。未运行 pytest、Ruff、真实模型调用或界面测试。S01～S18 均待实施，性能、预算和语义质量尚未验证。
