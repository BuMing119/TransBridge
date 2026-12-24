# 桌面助手默认启用多 Agent 调查

2026-12-25 · Epic [assistant-agent-delegation](../../../../plans/assistant-agent-delegation/plan.md) · S01～S18 桌面接入

按用户要求将已有委派能力作为桌面默认功能。[使用说明](../../../dev/assistant-agent-templates.md)和[架构决策](../../../adr/057-assistant-agent-delegation.md)记录了行为和限制。主助手按需拆分任务，启动应用不会调用调查模型。修改仍需确认，跨工程汇总逐项授权。旧会话无需批量迁移。含委派记录的会话优先使用同版本开关回退。

## 文件

相对本次桌面接入前的工作区记录。前序工作已新增但未提交的文件按修改列出。

| 文件 | 操作 | 变化与目的 |
| --- | --- | --- |
| `src/transbridge/bootstrap/composition.py` | 修改 | 仅 GUI 默认装配，保留显式资源、回退和工程删除保护。 |
| `src/transbridge/bootstrap/assistant_agents.py` | 修改 | 从原选区推断唯一插件，转换工程读取异常。 |
| `src/transbridge/application/assistant_requests/agent_projects.py` | 修改 | 复核原输入、撤权和删除状态，防止后台回调恢复失效授权。 |
| `src/transbridge/application/assistant_requests/scheduler.py` | 修改 | 按请求授予工具。调度与编辑工具使用同一个执行事项选择规则。 |
| `src/transbridge/smart_assistant/desktop_agent_projects.py` | 新增 | 在 GUI 捕获版本与来源，后台核验词条、术语和分页读取令牌。 |
| `src/transbridge/smart_assistant/native_tools.py` | 修改 | 根据本轮权限提供委派入口，获准的修改仅额外提供 edit_translation。 |
| `src/transbridge/smart_assistant/context_runtime.py` | 修改 | 上下文重建时复核可用调查材料与工具。 |
| `src/transbridge/smart_assistant/agents/desktop.py` | 新增 | 启用桌面功能，按需读取可选本地模板和模型别名。 |
| `src/transbridge/smart_assistant/agents/agent_runtime.py` | 修改 | 接入桌面目录并校验所选模型。 |
| `src/transbridge/smart_assistant/agents/agent_models.py` | 修改 | 同一服务的别名共享并发额度和配置有效性检查。 |
| `src/transbridge/smart_assistant/agents/agent_options.py` | 修改 | 未指定别名时沿用主模型。 |
| `src/transbridge/smart_assistant/agents/agent_templates.py` | 修改 | 支持目录重新加载与失效清空。 |
| `src/transbridge/smart_assistant/agents/agent_protocol.py` | 修改 | 引导独立查询并行，限定工具、用量、依据和修改授权。 |
| `src/transbridge/ui/tools/smart_assistant/desktop_investigations.py` | 新增 | 按原选区恢复授权，为每个请求单独确定可用工具。 |
| `src/transbridge/ui/tools/smart_assistant/request_turn_selection.py` | 修改 | 在后台准备每个候选请求的授权。 |
| `src/transbridge/ui/tools/smart_assistant/request_context_preparation.py` | 修改 | 后台刷新配置，确认最后一项修改完成后正常结束自动续轮，避免误报失败和打断撤销。 |
| `src/transbridge/ui/tools/smart_assistant/request_binding.py` | 修改 | 把当轮范围与编辑权限传给模型输入构建。 |
| `src/transbridge/ui/tools/smart_assistant/request_confirmation_binding.py` | 修改 | 批准时按原执行事项重新取得修改工具，不要求预载整个编辑器。 |
| `src/transbridge/ui/tools/smart_assistant/request_session_loading.py` | 修改 | 恢复会话后核验历史调查的工程授权。 |
| `src/transbridge/ui/tools/smart_assistant/result_review.py` | 修改 | 只为已绑定工程的桌面请求显示跨工程入口。 |
| `tests/bootstrap/test_desktop_investigations.py` | 新增 | 覆盖默认值、回退、宿主覆盖、删除与请求隔离。 |
| `tests/bootstrap/test_desktop_agent_projects.py` | 新增 | 覆盖原选区、缺失术语、撤权、删除竞态及真实分页存储版本变化。 |
| `tests/smart_assistant/agents/test_desktop_agents.py` | 新增 | 验证主模型、别名、模板、错误配置和并发。 |
| `tests/smart_assistant/agents/test_desktop_investigation_protocol.py` | 新增 | 验证声明、权限和模型可用性。 |
| `tests/ui/tools/smart_assistant/test_desktop_agent_journey.py` | 新增 | 真实聊天面板配合模拟服务，验证改选、双调查、空范围、关闭、预览、写入和撤销。 |
| `tests/ui/tools/smart_assistant/test_request_session_scope.py` | 修改 | 为普通会话测试明确指定无调查运行时，防止 Mock 自动虚构桌面能力。 |
| `docs/dev/assistant-agent-templates.md` | 修改 | 新增桌面操作流程和可选配置。 |
| `docs/adr/057-assistant-agent-delegation.md` | 修改 | 更新桌面默认策略和回退约束。 |
| `plans/assistant-agent-delegation/plan.md` | 修改 | 分开记录接入状态与正式发布条件。 |
| `plans/INDEX.md` | 修改 | 更新实施状态。 |
| `docs/INDEX.md` | 修改 | 链接使用入口和本次记录。 |
| `docs/changelogs/INDEX.md` | 修改 | 登记本次增量。 |

职责复核中，RequestBinding 继续负责前台回合衔接。桌面授权、配置读取与请求间的工具隔离分别放入独立模块，避免在该类中新增后台处理职责。

## 离线验证

以下各组有重叠。桌面使用真实面板和本地模拟模型，工程编辑使用测试工程生命周期。首次桌面回归有 7 项失败，包含会话初始化偶发中断及测试替身误报桌面能力。复跑初始化用例通过，普通会话明确使用无调查服务的替身。扩展撤销用例暴露完成后继续准备上下文的问题，已修复。新会话原先会先请求查看编辑工具说明，现已为对应修改项直接提供受限编辑工具。

- 核心回归通过 2548 项。Windows 无创建符号链接权限，跳过 1 项。
- 桌面回归通过 580 项，按标记排除 12 项。
- 最后调整编辑入口与执行事项选择规则后，针对性复测通过 310 项。
- Ruff 检查和格式检查通过，Git 差异空白检查通过。

```powershell
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_context tests/application/assistant_agents tests/smart_assistant tests/infra tests/contracts/security/test_tool_schema_security.py tests/application/translation/test_ai_request_budget.py tests/persistence/test_session_request_storage.py tests/persistence/test_session_compatibility.py tests/persistence/v2/test_session_catalog_recovery.py tests/persistence/test_assistant_attachment_cleanup.py tests/bootstrap tests/persistence/v2/test_project_management.py tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" --basetemp=.tmp-ad59-core -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant -m "not llm and not integration" --basetemp=.tmp-ad59-uifinal -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_desktop_agent_journey.py tests/ui/tools/smart_assistant/test_confirmed_agent_edits.py tests/ui/tools/smart_assistant/test_request_undo_binding.py tests/bootstrap/test_desktop_agent_projects.py tests/bootstrap/test_desktop_investigations.py tests/smart_assistant/agents/test_desktop_agents.py tests/smart_assistant/agents/test_desktop_investigation_protocol.py tests/ui/tools/smart_assistant/test_confirmation_feedback.py tests/ui/tools/smart_assistant/test_confirmation_lifecycle.py tests/ui/tools/smart_assistant/test_request_session_scope.py tests/ui/tools/smart_assistant/test_release_concurrency.py tests/ui/tools/smart_assistant/test_request_lifecycle_panel.py tests/ui/tools/smart_assistant/test_agent_journey.py tests/application/assistant_requests/test_scheduler.py tests/smart_assistant/test_native_tools.py tests/smart_assistant/test_request_execution.py tests/smart_assistant/test_request_protocol.py tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" -q --basetemp=.tmp-ad59-verify --tb=short -rs
uv run --offline --no-sync --no-cache ruff check src tests --output-format concise
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check -- src tests plans docs
```

## 遗留项

未运行全仓测试、联网模型、外部集成或安装包验证。真实模型的任务拆分效果、费用和正式发布验收仍需按计划验证。
