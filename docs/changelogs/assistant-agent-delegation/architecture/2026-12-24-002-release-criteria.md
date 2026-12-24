# 动态委派首版发布条件与旧设计修订

2026-12-24 · Epic [assistant-agent-delegation](../../../../plans/assistant-agent-delegation/plan.md) · 架构与规划 · [FR7.13.6](../../../requirements.md#fr7-13-6) · [ADR-057](../../../adr/057-assistant-agent-delegation.md)

## 修订原因

评审指出，首版开放只读委派时必须已经能够保护旧会话、核实报告依据、区分技能空授权、约束模型重试并隔离任务。原计划将部分检查留到建议合并和最终兼容回归。本次将检查提前到首次使用相关能力的 Story，并在 [S12](../../../../plans/assistant-agent-delegation/plan.md#s12-release) 集中验收。保留七阶段、18 个 Story 和计划草稿状态。

## 逐文件记录

以下路径相对仓库根目录，均为文档修订。

| 文件 | 变更与原因 |
|---|---|
| `docs/requirements.md` | 修订 FR7.13.1、.5、.6 及 FR9 的授权、覆盖、重试、恢复与查询控制要求。新增 FR7.13.6.13，明确普通会话和已委派会话的不同回退条件。 |
| `docs/adr/057-assistant-agent-delegation.md` | 明确委派权限、任务归属、读取凭据、逐次出站检查、预算预留与结算。按会话保护首次委派，覆盖归档及关闭功能后的回查。 |
| `docs/adr/012-safety-observability-mcp.md` | 统一正式入口与兼容适配器的许可约束，修正空白名单和默认写入策略示例。 |
| `docs/adr/041-assistant-context-compaction.md` | 将兼容重试纳入实际出站检查，保持原有重试条件。 |
| `plans/assistant-agent-delegation/plan.md` | S01～S09 前置基线、发送许可、证据、技能、兼容及隔离。S11 恢复依赖 S10 的持久化预算。S12 列出五项发布检查。S13 复用已核验结果，S18 复跑兼容矩阵。补充测试路径和首版场景。 |
| `plans/agent-upgrade/plan.md` | S12 取消按非管理级别自动公开工具的验收，明确枚举和调用均须获准。 |
| `plans/agent-upgrade/stories/story-12-mcp-server.md` | 修正入口策略、调用示意和验收，覆盖猜名、撤权和内部只读工具。 |
| `plans/agent-tool-expansion/plan.md` | 修正 FR9 链接、S06 和 S18 普通任务范围，移除风险表中固定元工具和默认公开纯数据工具的说法。 |
| `plans/agent-tool-expansion/stories/story-06-p0-translation-control.md` | 标明旧的直接任务管理设计仅供历史查阅。 |
| `plans/agent-tool-expansion/stories/story-18-stop-task-merge.md` | 废止不传 ID 即全部停止的验收，保留合并记录。 |
| `plans/INDEX.md` | 增加 S12 发布条件入口，保持 0/18 已实现。 |
| `docs/INDEX.md` | 更新本 Epic 最新增量入口。 |
| `docs/changelogs/INDEX.md` | 登记本记录，保留上一份设计记录。 |

## 验证

运行以下命令检查现有实现。14 个相关测试文件共 203 项通过，3 条 SWIG 类型弃用警告。Ruff 检查通过，3209 个文件格式通过。

```powershell
uv run --offline --no-sync --no-cache pytest -p no:cacheprovider -q -m "not llm and not integration" tests/application/assistant_requests/test_archival.py tests/application/assistant_requests/test_request_repository.py tests/persistence/test_session_request_storage.py tests/persistence/v2/test_session_catalog_recovery.py tests/application/assistant_requests/test_skill_context.py tests/ui/tools/smart_assistant/test_skill_launch_design.py tests/infra/test_limited_llm_client.py tests/infra/test_openai_tool_calling.py tests/infra/test_anthropic_tool_calling.py tests/infra/test_llm_usage.py tests/application/translation/test_ai_request_budget.py tests/smart_assistant/test_task_control_scope.py tests/smart_assistant/test_request_task_control.py tests/smart_assistant/test_mcp.py
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```

使用 `git status --short`、`git diff --cached -- docs plans`、`git diff HEAD -- docs plans` 与 `git diff --check HEAD -- docs plans` 核对范围和空白。另用内存脚本覆盖新增文件与变更行，核对本地链接、锚点、代码围栏、需求编号、阶段、Story 依赖、验收、发布检查和测试路径。

本次未改实现。上述结果只覆盖当前基线。新旧版本交叉读写、委派权限和证据、预算恢复、并发与任务隔离等新增用例待实施。未运行全量 pytest、真实模型调用或完整界面验收。
