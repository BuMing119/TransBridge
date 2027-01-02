# 移除内置智能助手，保留独立工作台与 Codex 接入

2027-01-02 · [内置智能助手退役，第 1～3 阶段](../../../plans/retire-smart-assistant/plan.md) · [ADR-063](../../adr/063-retire-smart-assistant.md) · 基线 `4c87ab6b`

开始页和工作台继续提供“在 Codex 中打开”。工作台 SDK 可以连接窗口、查询工程并提交业务动作。聊天面板、快捷键、模型预设、代理编排和旧会话恢复均已移除。批量翻译、润色、校对、术语提取、向量检索以及独立的 Codex 文本推理保持可用。其他外部 Agent 的接入留待后续规划。

## 共享实现的去向

下表中的源码路径相对于 `src/transbridge/`。原助手工具目录为 `smart_assistant/tools/`，执行目录为 `desktop_actions/execution/`。只迁移仍有桌面调用方的行为。

| 原位置 | 新位置与约束 |
|---|---|
| 工具目录的 `types/execution_context.py`、`types/tool_result.py` | 执行目录的 `types/execution_context.py`、`types/desktop_result.py`。捕获来源与版本，向窗口调度写入。去掉聊天授权、历史轮次与撤销捕获。 |
| `_dictionary_application.py`、`_project_tool_mutations.py`、`workbench_rows.py` | 执行目录的 `dictionary_application.py`、`project_target.py`、`workbench_rows.py`。在提交前检查工作台来源、选择范围和工程版本。 |
| `file_input_access.py`、`file_undo_capture.py`、`input_prerequisites.py`、`text_encoding.py`、`write_back_preparation.py` | 执行目录的同名输入、编码和写回模块，输出授权迁到 `file_output_access.py`。保留文件备份、目录授权、缺失原文报错和逐文件回执。 |
| 工具目录的任务管理、翻译与术语运行模块 | 执行目录的 `task_*`、`translation_*` 与 `terminology_run.py`。由 `ui/app.py` 绑定运行时。控制、查询和合入按调用者、连接、工程和版本检查归属。 |
| 代理调查中的对话检索 | `application/workbench_api/references.py` 在授权范围内调用对话索引。窗口切换和失效读取仍会拒绝。 |
| `smart_assistant/mcp/` | `entrypoints/mcp_stdio/`。只公开 `transbridge.capabilities` 和 `transbridge.project-context`。CLI 和独立服务沿用原入口。 |
| `application/assistant_feedback.py` 及助手端点检查 | `application/translation/connection_feedback.py` 和 `desktop_actions/translation_endpoint.py` 处理连接反馈和模型参数。配置局部写入经 `LLMConfig.save_fields` 校验字段和配置版本。 |
| `persistence/v2/session_write_lease.py` | `persistence/v2/write_lease.py` 保留共享写锁。去掉助手存储、会话目录和历史清理的装配。 |

## 退役与兼容

- `ui/shell`、`ui/settings`、`ui/foundation` 和本地化资源同步撤下菜单、快捷键、帮助、主题与助手选项。工作台、翻译设置和任务中心使用独立入口。
- `application/mod_tasks/queue.py` 和 `ui/coordinators/mod_tasks.py` 分开处理用户取消与工程更新主动断开旧连接。已提交的 Nexus 迁移不因刷新重复执行。
- `application/tasks` 拒绝重试和恢复旧助手任务。已有任务成果保留原始归属。旧会话、日志、配置项及凭据原地保留。翻译草稿中原有的五项护栏值仅参与旧签名校验，不写回偏好设置。
- `infra` 删除助手专用工具调用、提示缓存和用量收集，保留翻译结构化输出与日志脱敏。`transbridge.spec` 不再分发三个助手技能模板。保留翻译提示词和 Codex 工作区指南。
- [动作对照表](../../../plans/workbench-python-api/coverage.md)保留 87 个历史工具名称供追溯。SDK 仍登记 88 个动作，包括 61 个桌面动作和 27 个模组动作。
- 原 `tests/ui/tools/smart_assistant/` 下的 Codex 启动和工作区测试移到 `tests/ui/`。从工程导航测试提取版本切换回归，从旧助手契约中保留授权、术语同步、通用写锁及格式迁移检查。移除聊天性能预算，完整窗口树基线改用不含聊天面板的第 3 版夹具。

## 验证

使用仓库的 Python 环境和现有锁文件。在 Windows 上以离屏 Qt、独立临时目录、模拟模型和本机命名管道执行。沙箱阻止测试用 SQLite 工程创建硬链接，涉及该操作的测试在沙箱外复验。两组已有的同名测试模块需要 `importlib` 收集模式。

| 范围 | 结果 |
|---|---|
| 全仓首轮 | 13,493 项通过，17 项跳过，35 项因标记排除，另有 6 个子测试通过。70 项首轮失败均在下列分组中复验通过。 |
| 业务契约、SDK、打包和桌面执行 | 2,148 项通过，8 项跳过，4 项排除。覆盖首轮 67 项失败。运行中的旧进程仍引用已迁移的结果类型和文件名，重启验证进程后恢复。 |
| 任务中心、词典和历史结果 | 38 项通过，覆盖同一类型变更影响的任务控制用例。 |
| 解析和界面性能 | 19 项单独运行全部通过。并行验证期间小型 ESP 解析 P95 超过 3 秒，且完整窗口测试超过 300 秒。相同负载下旧版解析器亦超限。隔离重测完整窗口耗时 187.98 秒，未调整阈值。 |
| 冷启动、退出、重连 | 独立 GUI 测试曾退出超时。隔离测试改为只请求一次退出并记录超时线程栈。两次独立复测及工作台联合测试通过。 |
| 静态检查与打包 | Ruff 检查、格式检查和 Git 空白检查通过。离线 wheel 构建成功，校验归档、两个启动入口、Codex 指南、向量模型目录及无界面导入，未包含旧助手模块。 |

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
uv run --offline --no-sync --no-cache pytest tests -q -p no:cacheprovider -o addopts= --basetemp=.tmp-retire-tb/root-all2 --tb=short -m "not llm and not slow" --strict-markers --import-mode=importlib -o "pythonpath=src ." -rs
uv run --offline --no-sync --no-cache pytest tests/contracts tests/integration/workbench_api tests/desktop_actions tests/packaging tests/application/mod_tasks tests/application/workbench_api tests/ui/test_dictionary_actions.py tests/ui/test_dictionary_commands.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-retire-tb/root-verified --tb=short -m "not llm and not slow" --strict-markers --import-mode=importlib -o "pythonpath=src ." -rs
uv run --offline --no-sync --no-cache pytest tests/ui/test_task_center.py tests/ui/test_desktop_task_navigation.py tests/ui/test_dictionary_actions.py tests/ui/test_dictionary_commands.py tests/integration/gui/test_task_storage_history.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-retire-tb/root-center --tb=short -m "not llm and not slow" -rs
uv run --offline --no-sync --no-cache pytest tests/performance/test_performance_gates.py tests/performance/test_ui_foundation_performance.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-retire-tb/root-isolated --tb=short -m "not llm and not slow" -rs --durations=3
uv run --offline --no-sync --no-cache ruff check --no-cache src tests scripts/audit_modularity.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests scripts/audit_modularity.py
git diff --check
uv build --offline --wheel --out-dir .tmp-retire-tb/wheels
uv run --offline --no-sync --no-cache python scripts/audit_modularity.py
```

## 验证边界与遗留项

- 首轮测试和复测分别计数，没有将重复执行的用例相加。未再次运行整套测试。未发起真实模型调用、打开真实 Codex 草稿、使用外部账号写入、运行正式安装升级或发布。慢测、Windows 文件系统权限受限项、需要额外本地语料和离线 Python 包的测试未覆盖。离屏性能数据不代表原生 Windows 发布验收。
- 模块化审计仍返回 1。对提交 `4c87ab6b` 中的原始脚本和源码运行相同审计，均报告 `codex_launch.py` 与 `codex_workspace.py` 的双向依赖，以及 `task_launch.py` 读取窗口私有字段。这三个文件本次未改动。桌面动作已纳入禁止运行时依赖 Qt 的检查，未引入新的依赖违规。

## 文件清单

按基线比较，以下列出源码、测试、资源、计划与说明文件。每组目录下的文件具有相同的操作类型。迁移项在原目录列为删除，在新目录列为新增，保留的行为见上表。增量记录及其索引另计。

<details>
<summary>新增 40 个文件</summary>

- `src/transbridge/application/translation`
  - `connection_feedback.py`
- `src/transbridge/desktop_actions/execution`
  - `__init__.py`、`dictionary_application.py`、`file_input_access.py`、`file_output_access.py`、`input_prerequisites.py`、`project_target.py`
  - `task_control.py`、`task_manager.py`、`task_runtime_bridge.py`、`task_source_identity.py`、`terminology_run.py`、`text_encoding.py`
  - `translation_options.py`、`translation_scope.py`、`translation_settings.py`、`translation_task_merge.py`、`translation_task_results.py`、`translation_task_run.py`
  - `workbench_rows.py`、`write_back_preparation.py`
- `src/transbridge/desktop_actions/execution/types`
  - `__init__.py`、`desktop_result.py`、`execution_context.py`
- `src/transbridge/entrypoints/mcp_stdio`
  - `__init__.py`、`adapter.py`、`server.py`
- `src/transbridge/persistence/v2`
  - `write_lease.py`
- `tests/contracts/security`
  - `test_authorization_and_redaction.py`
- `tests/contracts/tasks`
  - `test_desktop_scope.py`
- `tests/contracts/terminology_sync`
  - `test_desktop_sync.py`
- `tests/desktop_actions`
  - `test_file_publication.py`
- `tests/infra`
  - `test_llm_log_projection.py`
- `tests/persistence/v2`
  - `test_schema_migration.py`、`test_write_lease.py`
- `tests/ui`
  - `test_codex_launch.py`、`test_codex_workspace.py`、`test_project_identity_navigation.py`
- `tests/ui/fixtures`
  - `source_project.py`、`theme.py`

</details>

<details>
<summary>修改 264 个文件</summary>

- `.`
  - `README.md`、`README_EN.md`、`transbridge.spec`
- `docs`
  - `INDEX.md`、`MEMO.md`、`requirements.md`
- `docs/adr`
  - `008-smart-assistant-code-layering.md`、`009-agent-file-memory-reflexion.md`、`011-graph-orchestration-engine.md`、`012-safety-observability-mcp.md`、`015-generic-file-entry-tools.md`、`018-project-session-persistence-v2.md`
  - `021-ui-presentation-modularization.md`、`031-native-llm-function-calling.md`、`040-assistant-user-request-lifecycle.md`、`041-assistant-context-compaction.md`、`042-assistant-durable-memory.md`、`043-assistant-turn-results-and-undo.md`
  - `057-assistant-agent-delegation.md`、`058-assistant-conversation-interaction.md`、`059-desktop-interaction-and-logging.md`、`060-workbench-python-api.md`、`061-nexus-mods-integration.md`、`062-codex-app-server.md`
  - `063-retire-smart-assistant.md`
- `docs/dev`
  - `ARCHITECTURE.md`、`INDEX.md`、`ai_translator.md`、`assistant-agent-templates.md`、`eet-experiment.md`、`llm_chat_plan.md`
  - `paratranz-categorized-upload.md`、`paratranz.md`、`parser.md`、`post_process_report.md`、`post_processor.md`、`sst-experiment.md`
  - `ui.md`、`writer.md`
- `docs/requirements`
  - `codex-app-server.md`、`desktop-interaction-and-logging.md`、`dictionary-ux-overhaul.md`、`nexus-mods-integration.md`、`paratranz-upload-policy.md`、`project-storage-redesign.md`
  - `project-text-encoding.md`、`workbench-python-api.md`
- `plans`
  - `INDEX.md`
- `plans/retire-smart-assistant`
  - `plan.md`
- `plans/workbench-python-api`
  - `coverage.md`、`plan.md`
- `scripts`
  - `audit_modularity.py`
- `src/transbridge/ai_translator`
  - `project_terminology_runtime.py`、`shared_term_pool.py`
- `src/transbridge/application/contracts`
  - `__init__.py`
- `src/transbridge/application/io`
  - `json_source.py`、`migration_target.py`、`native_write.py`、`write_back.py`
- `src/transbridge/application/local_logs`
  - `group.py`、`guide.py`、`paths.py`、`retention.py`
- `src/transbridge/application/mod_tasks`
  - `__init__.py`、`fomod.py`、`migration.py`、`nexus.py`、`nexus_binding.py`、`package.py`
  - `queue.py`、`release.py`
- `src/transbridge/application/projections`
  - `__init__.py`
- `src/transbridge/application/projections/adapters`
  - `__init__.py`
- `src/transbridge/application/projects`
  - `dictionary_apply.py`
- `src/transbridge/application/tasks`
  - `__init__.py`、`desktop_scope.py`、`entrypoints.py`、`projection.py`、`recovery.py`、`retry.py`
- `src/transbridge/application/tasks/actions`
  - `navigation.py`、`recovery.py`、`task_center.py`
- `src/transbridge/application/terminology_sync`
  - `display_text.py`
- `src/transbridge/application/tools`
  - `__init__.py`、`nexus_status.py`
- `src/transbridge/application/translation`
  - `report_overview.py`、`task_config_snapshot.py`、`task_merge_evidence.py`
- `src/transbridge/application/workbench_api`
  - `references.py`
- `src/transbridge/bootstrap`
  - `composition.py`、`persistence.py`
- `src/transbridge/config`
  - `llm.py`、`workflow_service.py`
- `src/transbridge/desktop_actions`
  - `dictionary.py`、`export.py`、`reports.py`、`source_import.py`、`sources.py`、`term_review.py`
  - `translation.py`、`translation_config.py`、`translation_endpoint.py`、`translation_workflow.py`
- `src/transbridge/entrypoints`
  - `mcp.py`
- `src/transbridge/fomod`
  - `pipeline.py`
- `src/transbridge/infra`
  - `anthropic_client.py`、`codex_workflow_log.py`、`limited_llm_client.py`、`llm_call_log.py`、`llm_log_projection.py`、`llm_request_config.py`
  - `llm_transport.py`、`openai_client.py`、`prompt_cache.py`
- `src/transbridge/infra/codex_app_server`
  - `client.py`
- `src/transbridge/paratranz`
  - `management_queries.py`
- `src/transbridge/persistence/nexus`
  - `release_store.py`
- `src/transbridge/persistence/project_store`
  - `catalog.py`、`connection.py`
- `src/transbridge/persistence/v2`
  - `__init__.py`、`filesystem.py`、`ids.py`、`migration.py`、`models.py`、`project_write_lock.py`
  - `schema.py`
- `src/transbridge/persistence/v2/lifecycle_transactions`
  - `__init__.py`
- `src/transbridge/persistence/v2/repository`
  - `__init__.py`、`json_repository.py`
- `src/transbridge/ui`
  - `app.py`、`context.py`、`main_window.py`、`project_rows.py`
- `src/transbridge/ui/coordinators`
  - `mod_tasks.py`、`project_coordinator.py`、`workbench_execution.py`、`workbench_tasks.py`
- `src/transbridge/ui/foundation`
  - `visual_style.py`
- `src/transbridge/ui/i18n`
  - `messages.pot`
- `src/transbridge/ui/i18n/locales/zh-CN/LC_MESSAGES`
  - `transbridge.po`
- `src/transbridge/ui/settings`
  - `ai_service_page.py`、`center_layout.py`、`connection_checks.py`、`draft.py`、`sections.py`
- `src/transbridge/ui/shell`
  - `about_info.py`、`action_catalog.py`、`context_help_topics.py`、`dictionary_commands.py`、`dictionary_settings.py`、`intent_composition.py`
  - `menu_builder.py`、`tool_windows.py`
- `src/transbridge/ui/shell/task_center`
  - `controller.py`、`panel.py`
- `src/transbridge/ui/shell/window_lifecycle`
  - `lifecycle.py`
- `src/transbridge/ui/tools/ai_translator`
  - `config_presenter.py`、`llm_connection_controller.py`、`task_source_selection.py`
- `src/transbridge/ui/workbench`
  - `contracts.py`
- `src/transbridge/ui/workbench/external_control`
  - `references.py`
- `tests`
  - `conftest.py`
- `tests/application`
  - `test_local_log_retention.py`、`test_local_logs.py`
- `tests/application/mod_tasks`
  - `test_fomod_review.py`、`test_migration.py`、`test_migration_refresh.py`、`test_nexus.py`、`test_queue.py`、`test_release.py`
- `tests/application/workbench_api`
  - `test_translation_reports.py`
- `tests/contracts`
  - `test_codebase_modularity_audit.py`、`test_feature_package_imports.py`、`test_operation_contracts.py`
- `tests/contracts/config`
  - `test_unified_repository.py`
- `tests/contracts/io`
  - `test_legacy_format_adapters.py`、`test_paratranz_facades.py`
- `tests/contracts/projects`
  - `test_authoritative_mutation_paths.py`
- `tests/contracts/tasks`
  - `test_activity_history_recovery.py`、`test_close_drain.py`、`test_task_retry_preparation.py`
- `tests/contracts/ui`
  - `test_public_ui_imports.py`
- `tests/contracts/workbench_api`
  - `test_guide.py`
- `tests/desktop_actions`
  - `test_batch_control.py`、`test_export.py`、`test_project.py`、`test_transfer.py`、`test_translation.py`、`test_translation_config.py`
- `tests/infra`
  - `test_codex_provider.py`、`test_limited_llm_client.py`、`test_llm_client_prompt_cache.py`、`test_llm_request_config.py`、`test_llm_structured_outputs.py`
- `tests/integration/bootstrap`
  - `test_composition.py`、`test_persistence_v2_projection_composition.py`
- `tests/integration/entrypoints`
  - `test_mcp_stdio.py`
- `tests/integration/gui`
  - `test_external_launcher.py`、`test_project_paged_workbench.py`、`test_task_storage_history.py`、`test_ui_foundation_startup.py`、`test_ui_modularization_parity.py`
- `tests/integration/workbench_api`
  - `_auto_process.py`、`test_auto_connections.py`、`test_auto_process.py`、`test_codex_workflow.py`、`test_desktop_handoff.py`、`test_mod_tasks.py`
  - `test_operation_recovery.py`、`test_paratranz_management.py`、`test_paratranz_transfer.py`、`test_source_tasks.py`、`test_terminology_actions.py`、`test_translation_endpoint.py`
  - `test_translation_merge_history.py`、`test_window_isolation.py`、`test_window_projects.py`
- `tests/packaging`
  - `test_package_baseline.py`
- `tests/paratranz`
  - `conftest.py`
- `tests/performance`
  - `benchmark_cases.py`、`test_performance_gates.py`、`test_ui_foundation_performance.py`
- `tests/persistence/v2`
  - `test_repository.py`
- `tests/ui`
  - `test_ai_task_shutdown.py`、`test_command_palette_help.py`、`test_desktop_task_navigation.py`、`test_dictionary_actions.py`、`test_dictionary_commands.py`、`test_file_desk_actions.py`
  - `test_file_desk_integration.py`、`test_help_and_about.py`、`test_interaction_filters.py`、`test_legacy_migration_safety.py`、`test_main_window_shell.py`、`test_open_file_workflow.py`
  - `test_original_match_project.py`、`test_original_match_projection.py`、`test_paratranz_management_context.py`、`test_parse_hydration_authority.py`、`test_project_creation_reuse.py`、`test_settings_responsive_layout.py`
  - `test_start_creation_panel.py`、`test_structured_migration_import.py`、`test_task_center.py`、`test_ui_settings_dialog.py`、`test_v2_variant_hydration.py`、`test_windows_taskbar.py`
  - `test_workbench_translation_import.py`
- `tests/ui/fixtures`
  - `ui_foundation_window_tree.py`
- `tests/ui/foundation`
  - `test_accessibility_theme_matrix.py`
- `tests/ui/operations`
  - `test_write_window_layout.py`
- `tests/ui/tools`
  - `test_ai_config_large_text.py`、`test_codex_task_service.py`、`test_fomod_archive_input.py`、`test_fomod_comparison.py`、`test_fomod_form_flow.py`、`test_fomod_result_view.py`
  - `test_fomod_review.py`、`test_layout_stability.py`、`test_run_request_preparation.py`、`test_task_recovery_binding.py`
- `tests/ui/tools/terminology`
  - `test_sync_review_details.py`
- `tests/ui/ux`
  - `test_current_user_journeys.py`

</details>

<details>
<summary>删除 669 个文件</summary>

- `data/skills`
  - `dialogue_review.toml`、`terminology_review.toml`、`translate_with_terms.toml`
- `scripts`
  - `benchmark_assistant_requests.py`、`evaluate_assistant_context.py`、`evaluate_assistant_requests.py`、`maintain_assistant_storage.py`、`measure_tokens.py`
- `src/transbridge/application`
  - `assistant_feedback.py`
- `src/transbridge/application/assistant_agents`
  - `__init__.py`、`budget.py`、`capabilities.py`、`findings.py`、`model_choice.py`、`models.py`
  - `options.py`、`ports.py`、`projects.py`、`proposal.py`、`read_evidence.py`、`scope.py`
- `src/transbridge/application/assistant_context`
  - `__init__.py`、`admission.py`、`budget_policy.py`、`compaction.py`、`history_queries.py`、`models.py`
  - `ports.py`、`projection.py`、`protocol.py`、`state_projection.py`、`state_queries.py`
- `src/transbridge/application/assistant_requests`
  - `admission.py`、`agent_access.py`、`agent_cancellation.py`、`agent_delegation.py`、`agent_edit_sources.py`、`agent_findings.py`
  - `agent_intent.py`、`agent_messages.py`、`agent_projects.py`、`agent_recovery.py`、`agent_report.py`、`agent_results.py`
  - `agent_resume.py`、`agent_routing.py`、`agent_usage.py`、`archival.py`、`attachments.py`、`binding_undo_capture.py`
  - `config_undo.py`、`config_undo_capture.py`、`control_operations.py`、`control_results.py`、`conversation_visibility.py`、`deletion.py`
  - `dispatch.py`、`file_undo_capture.py`、`history.py`、`history_scope.py`、`input_acceptance.py`、`journal.py`
  - `local_history.py`、`management.py`、`model_scope.py`、`models.py`、`operation_confirmation.py`、`ports.py`
  - `reconciliation.py`、`recovery.py`、`reducer.py`、`resource_admission.py`、`result_review.py`、`round_undo.py`
  - `routing.py`、`routing_batches.py`、`routing_commit.py`、`routing_recovery.py`、`routing_results.py`、`scheduler.py`
  - `service.py`、`session_models.py`、`skill_context.py`、`source_input_selection.py`、`source_input_waiting.py`、`step_execution.py`
  - `summary_service.py`、`task_controls.py`、`task_diagnostics.py`、`task_events.py`、`transactions.py`、`transcript.py`
  - `turns.py`、`undo_capabilities.py`
- `src/transbridge/application/contracts`
  - `legacy.py`
- `src/transbridge/application/local_logs`
  - `session_deletion.py`
- `src/transbridge/application/projections/adapters`
  - `session.py`
- `src/transbridge/application/projects`
  - `assistant_binding_undo.py`、`assistant_undo.py`
- `src/transbridge/application/security`
  - `tool_arguments.py`
- `src/transbridge/application/sessions`
  - `__init__.py`、`aggregate.py`、`commands.py`、`gui_facade.py`、`lifecycle.py`、`models.py`
  - `ports.py`、`recovery.py`、`scope_cache.py`
- `src/transbridge/application/tasks`
  - `graph_workload.py`
- `src/transbridge/application/tools`
  - `contracts.py`、`schema.py`
- `src/transbridge/bootstrap`
  - `assistant_agents.py`、`nexus_queries.py`
- `src/transbridge/config/model_presets`
  - `__init__.py`、`models.py`、`store.py`
- `src/transbridge/infra`
  - `anthropic_tool_calling.py`、`assistant_prompt_cache.py`、`llm_tool_calling.py`、`llm_usage.py`、`openai_tool_calling.py`
- `src/transbridge/persistence`
  - `assistant_attachment_cleanup.py`、`assistant_context_store.py`、`assistant_transcript_store.py`、`session_lifecycle.py`
- `src/transbridge/persistence/v2`
  - `schema_versions.py`、`session_archives.py`、`session_catalog.py`、`session_catalog_recovery.py`、`session_write_lease.py`
- `src/transbridge/persistence/v2/lifecycle_transactions`
  - `session.py`
- `src/transbridge/persistence/v2/repository`
  - `session_repository.py`
- `src/transbridge/smart_assistant`
  - `__init__.py`、`agent_edit_review.py`、`card_approval.py`、`chat_worker.py`、`checkpoint_manager.py`、`condition_evaluator.py`
  - `context_budget.py`、`context_builder.py`、`context_capacity.py`、`context_estimation.py`、`context_runtime.py`、`context_summary.py`
  - `context_usage.py`、`conversation_client.py`、`conversation_manager.py`、`conversation_orchestrator.py`、`desktop_agent_projects.py`、`entry_edit_review.py`
  - `execution_engine.py`、`graph_checkpoint_identity.py`、`graph_execution_state.py`、`graph_executor.py`、`graph_loop_scope.py`、`graph_routing.py`
  - `graph_tasks.py`、`graph_termination.py`、`graph_types.py`、`llm_turn_runner.py`、`main_model.py`、`main_model_client.py`
  - `mod_task_preview.py`、`native_tools.py`、`operation_preview.py`、`plan_task_runtime.py`、`prompts.py`、`request_evaluation.py`
  - `request_execution.py`、`request_model_input.py`、`request_protocol.py`、`request_router.py`、`request_scope.py`、`round_context.py`
  - `routing_context.py`、`service_readiness.py`、`session_controller.py`、`session_manager.py`、`state_query_protocol.py`、`step_execution.py`
  - `step_plan_compiler.py`、`tool_confirmation.py`、`tool_execution_handler.py`、`tool_logging.py`、`tool_observation_publisher.py`、`tool_registry.py`
  - `turn_logging.py`、`undo_notices.py`
- `src/transbridge/smart_assistant/agents`
  - `__init__.py`、`agent_context.py`、`agent_loop.py`、`agent_models.py`、`agent_options.py`、`agent_prompt.py`
  - `agent_protocol.py`、`agent_runtime.py`、`agent_task_runtime.py`、`agent_tool_executor.py`、`agent_tool_view.py`、`desktop.py`
  - `service_budget.py`、`skill_resolver.py`
- `src/transbridge/smart_assistant/file_parser`
  - `__init__.py`、`base.py`、`binary_parser.py`、`paratranz_parser.py`、`text_parser.py`
- `src/transbridge/smart_assistant/guardrails`
  - `__init__.py`、`base.py`、`input_validator.py`、`output_validator.py`、`permission.py`
- `src/transbridge/smart_assistant/mcp`
  - `__init__.py`、`adapter.py`、`server.py`
- `src/transbridge/smart_assistant/observability`
  - `__init__.py`、`collector.py`、`models.py`
- `src/transbridge/smart_assistant/reflexion`
  - `__init__.py`、`retry_executor.py`、`retry_handler.py`
- `src/transbridge/smart_assistant/skills`
  - `__init__.py`、`skill_executor.py`、`skill_loader.py`、`skill_registry.py`
- `src/transbridge/smart_assistant/tools`
  - `__init__.py`、`_common.py`、`_dictionary_application.py`、`_editor_edits.py`、`_editor_labels.py`、`_export_artifact.py`
  - `_project_download.py`、`_project_tool_mutations.py`、`_project_upload.py`、`base.py`、`binding_undo_capture.py`、`config_undo_capture.py`
  - `diagnostics.py`、`dialogue_queries.py`、`entry_queries.py`、`file_input_access.py`、`file_undo_capture.py`、`input_prerequisites.py`
  - `mod_task_paths.py`、`paratranz_tool_specs.py`、`request_task_control.py`、`task_control.py`、`task_listeners.py`、`task_manager.py`
  - `task_runtime_bridge.py`、`task_source_identity.py`、`terminology_approval.py`、`terminology_queries.py`、`terminology_run.py`、`text_encoding.py`
  - `tool_archive.py`、`tool_default.py`、`tool_editor.py`、`tool_migrator.py`、`tool_mod_tasks.py`、`tool_nexus.py`
  - `tool_paratranz.py`、`tool_parser.py`、`tool_proofreader.py`、`tool_terminology_sync.py`、`tool_translator.py`、`tool_writer.py`
  - `translation_options.py`、`translation_scope.py`、`translation_settings.py`、`translation_task_merge.py`、`translation_task_results.py`、`translation_task_run.py`
  - `translator_tool_specs.py`、`undo_admission.py`、`undo_capture.py`、`workbench_rows.py`、`write_back_preparation.py`
- `src/transbridge/smart_assistant/tools/types`
  - `__init__.py`、`execution_context.py`、`hitl.py`、`tool_result.py`
- `src/transbridge/smart_assistant/workers`
  - `__init__.py`、`async_worker.py`
- `src/transbridge/ui/foundation`
  - `smart_assistant_style.py`
- `src/transbridge/ui/settings`
  - `advanced_page.py`、`model_preset_dialog.py`
- `src/transbridge/ui/shell`
  - `assistant_navigation.py`、`assistant_project_navigation.py`
- `src/transbridge/ui/tools/smart_assistant`
  - `__init__.py`、`agent_result_view.py`、`attachment_dialog.py`、`change_preview_view.py`、`chat_composition.py`、`chat_widget.py`
  - `check_evidence.py`、`check_progress.py`、`composer_editor.py`、`confirmation_preview_binding.py`、`confirmation_view.py`、`conversation_clear.py`
  - `conversation_presentation.py`、`desktop_investigations.py`、`execution_mode_view.py`、`history_navigation.py`、`input_view.py`、`lifecycle_binding.py`
  - `main_model_selector.py`、`message_bubble.py`、`message_history_view.py`、`message_list_view.py`、`message_scroll.py`、`onboarding_view.py`
  - `operation_feedback.py`、`operation_preview.py`、`panel.py`、`panel_header.py`、`panel_layout.py`、`panel_sessions.py`
  - `plan_card.py`、`plan_execution_binding.py`、`quick_actions.py`、`react_execution_binding.py`、`request_answer_binding.py`、`request_background.py`
  - `request_binding.py`、`request_chat.py`、`request_confirmation.py`、`request_confirmation_binding.py`、`request_context_preparation.py`、`request_context_status.py`
  - `request_control_binding.py`、`request_failure.py`、`request_history_binding.py`、`request_input_binding.py`、`request_list_view.py`、`request_management_binding.py`
  - `request_outcome_binding.py`、`request_priority.py`、`request_progress_view.py`、`request_session_loading.py`、`request_state_binding.py`、`request_timeline_view.py`
  - `request_turn_selection.py`、`request_undo_binding.py`、`request_view_refresh.py`、`result_review.py`、`routing_recovery_binding.py`、`session_directory.py`
  - `session_execution_access.py`、`session_groups.py`、`session_list_widget.py`、`session_row.py`、`session_runtime.py`、`session_scope_notice.py`
  - `session_workspace.py`、`skill_launcher.py`、`source_input_binding.py`、`streaming_presenter.py`、`submission_binding.py`、`submission_scope.py`
  - `task_binding.py`、`task_monitor.py`、`task_monitor_actions.py`、`task_presentation.py`、`theme_support.py`、`thinking_indicator.py`
  - `upload_binding.py`、`window_presentation.py`
- `src/transbridge/ui/tools/smart_assistant/session_binding`
  - `__init__.py`、`conversation.py`、`session.py`
- `src/transbridge/ui/tools/smart_assistant/tool_card`
  - `__init__.py`、`batch.py`、`single.py`
- `tests`
  - `routing_fixtures.py`
- `tests/application/assistant_agents`
  - `test_agent_budget.py`、`test_agent_scope.py`、`test_findings.py`、`test_read_evidence.py`
- `tests/application/assistant_context`
  - `test_activation.py`、`test_budget_policy.py`、`test_compaction.py`、`test_context_review.py`、`test_context_store.py`、`test_decision_context.py`
  - `test_history_queries.py`、`test_long_sessions.py`、`test_state_queries.py`
- `tests/application/assistant_requests`
  - `test_agent_access.py`、`test_agent_delegation.py`、`test_agent_findings.py`、`test_agent_intent.py`、`test_agent_recovery.py`、`test_archival.py`
  - `test_config_undo.py`、`test_control_results.py`、`test_file_undo_capture.py`、`test_journal.py`、`test_management.py`、`test_reconciliation_deletion.py`
  - `test_recovery_actions.py`、`test_request_reducer.py`、`test_request_repository.py`、`test_result_review.py`、`test_round_undo.py`、`test_round_undo_domains.py`
  - `test_routing.py`、`test_routing_recovery.py`、`test_routing_results.py`、`test_scheduler.py`、`test_skill_context.py`、`test_source_input_scope.py`
  - `test_source_input_selection.py`、`test_summary_service.py`、`test_transcript.py`、`test_user_attachments.py`、`test_work_round_provenance.py`
- `tests/application/projects`
  - `test_assistant_binding_undo.py`、`test_assistant_undo.py`
- `tests/application/sessions`
  - `test_aggregate.py`、`test_command_conflict.py`、`test_controller_contract.py`、`test_gui_session_management.py`、`test_gui_session_scope.py`、`test_m7_catalog_contention.py`
  - `test_persistence_adapter.py`、`test_recovery.py`、`test_scope_cache.py`、`test_session_lifecycle.py`
- `tests/bootstrap`
  - `test_assistant_agent_projects.py`、`test_desktop_agent_projects.py`、`test_desktop_investigations.py`
- `tests/config`
  - `preset_support.py`、`test_assistant_context_settings.py`、`test_model_presets.py`
- `tests/contracts/security`
  - `test_tool_schema_security.py`
- `tests/contracts/terminology_sync`
  - `test_desktop_assistant_parity.py`、`test_entrypoint_parity.py`
- `tests/fixtures/assistant_context_compaction`
  - `legacy_usage_baseline.json`
- `tests/fixtures/assistant_request_routing`
  - `README.md`、`corpus.json`、`synthetic_captures.json`
- `tests/infra`
  - `test_agent_provider_matrix.py`、`test_anthropic_tool_calling.py`、`test_assistant_prompt_cache.py`、`test_llm_usage.py`、`test_openai_tool_calling.py`
- `tests/integration/bootstrap`
  - `test_assistant_request_wiring.py`
- `tests/integration/gui`
  - `test_assistant_terminology_sync.py`
- `tests/persistence`
  - `test_assistant_attachment_cleanup.py`、`test_assistant_attachment_cleanup_cli.py`、`test_assistant_transcript_store.py`、`test_session_request_storage.py`
- `tests/persistence/v2`
  - `test_assistant_session_migration.py`、`test_long_session_paths.py`、`test_session_catalog_recovery.py`、`test_session_snapshot_publication.py`、`test_session_write_lease.py`
- `tests/smart_assistant`
  - `__init__.py`、`conftest.py`、`current_project_support.py`、`test_agent_tool_integration.py`、`test_assistant_local_logs.py`、`test_authoritative_entry_commit.py`
  - `test_binding_undo_capture.py`、`test_chat_worker.py`、`test_context_builder.py`、`test_context_capacity.py`、`test_context_summary.py`、`test_context_usage.py`
  - `test_control_receipt_projection.py`、`test_conversation_manager.py`、`test_conversation_orchestrator_lifecycle.py`、`test_desktop_translation_scope.py`、`test_english_prompt_surface.py`、`test_execution_engine.py`
  - `test_failure_diagnostics.py`、`test_graph_checkpoint_runtime.py`、`test_graph_conditional_routing_h7.py`、`test_graph_context_lifecycle.py`、`test_graph_loop_failure_h6.py`、`test_graph_loop_recovery.py`
  - `test_graph_loop_scope_m10.py`、`test_graph_task_completion.py`、`test_immediate_entry_projection.py`、`test_input_validation_guard.py`、`test_llm_regression_harness.py`、`test_markdown_renderer.py`
  - `test_mcp.py`、`test_mod_task_paths.py`、`test_mod_task_previews.py`、`test_mod_task_tools.py`、`test_mod_task_worker.py`、`test_native_tools.py`
  - `test_nexus_status.py`、`test_observability.py`、`test_operation_change_preview.py`、`test_plan_startup_failure.py`、`test_request_context_budget.py`、`test_request_evaluation.py`
  - `test_request_execution.py`、`test_request_protocol.py`、`test_request_task_control.py`、`test_retry_executor.py`、`test_round_context.py`、`test_routing_conversation.py`
  - `test_routing_material_policy.py`、`test_runtime_v2_cancellation.py`、`test_runtime_worker_controls.py`、`test_service_readiness.py`、`test_session_controller.py`、`test_session_controller_integration.py`
  - `test_session_manager.py`、`test_source_input_waiting.py`、`test_state_query_protocol.py`、`test_step_plan_compiler.py`、`test_step_receipt_concurrency.py`、`test_task_control_scope.py`
  - `test_task_monitor.py`、`test_task_runtime_facade.py`、`test_tool_confirmation.py`、`test_tool_consolidation.py`、`test_tool_execution_security.py`、`test_tool_prompt_layering.py`
  - `test_undo_admission.py`、`test_undo_capture.py`、`test_undo_effect_registration.py`、`test_undo_notices.py`、`test_workbench_app_state.py`、`test_workbench_edit_parity.py`
  - `test_workbench_label_catalog.py`、`test_workbench_project_binding.py`、`test_workbench_request_filters.py`、`test_workbench_statistics.py`、`test_workflow_closure_audit.py`、`tool_catalog_with_llm_observations.md`
- `tests/smart_assistant/agents`
  - `__init__.py`、`test_agent_cancellation.py`、`test_agent_context_isolation.py`、`test_agent_loop.py`、`test_agent_messages.py`、`test_agent_models.py`
  - `test_agent_parallelism.py`、`test_agent_resume.py`、`test_agent_runtime.py`、`test_agent_skill_loading.py`、`test_agent_task_runtime.py`、`test_agent_tool_isolation.py`
  - `test_desktop_agents.py`、`test_desktop_investigation_protocol.py`、`test_scoped_queries.py`
- `tests/smart_assistant/postprocess`
  - `__init__.py`、`conftest.py`、`project_support.py`、`test_param_validation.py`、`test_report_system.py`、`test_task_manager.py`
- `tests/smart_assistant/test_data`
  - `prompts.json`、`result.json`、`run_llm_regression.py`
- `tests/smart_assistant/tools`
  - `__init__.py`、`test_archive_catalog_parity.py`、`test_base.py`、`test_business_data_boundaries.py`、`test_desktop_translation_execution.py`、`test_desktop_write_parity.py`
  - `test_dictionary_upload_authority.py`、`test_eet_workflow.py`、`test_entry_result_lifecycle.py`、`test_export_artifact_parity.py`、`test_file_import_parity.py`、`test_list_quality_reports.py`
  - `test_original_match_tool_paths.py`、`test_paratranz_tools.py`、`test_project_download.py`、`test_project_file_upload.py`、`test_safe_write_back.py`、`test_saved_source_task_inputs.py`
  - `test_source_import_authority.py`、`test_source_input_prerequisites.py`、`test_sst_append.py`、`test_term_source_config.py`、`test_terminology_sync_tools.py`、`test_translation_settings.py`
  - `test_translation_task_lifecycle.py`、`test_workbench_label_actions.py`、`test_write_back_options.py`、`test_write_back_publication_boundary.py`、`test_write_back_request_undo.py`、`test_write_back_source_scope.py`
- `tests/ui`
  - `test_assistant_project_navigation.py`、`test_dialogue_order_assistant.py`、`test_model_preset_dialog.py`
- `tests/ui/characterization`
  - `test_chat_widget_contract.py`
- `tests/ui/tools/smart_assistant`
  - `__init__.py`、`conftest.py`、`test_agent_binding.py`、`test_agent_journey.py`、`test_agent_progress.py`、`test_agent_result_review.py`
  - `test_answer_completion.py`、`test_attachment_composer.py`、`test_change_review.py`、`test_chat_bindings.py`、`test_codex_launch.py`、`test_codex_workspace.py`
  - `test_completed_undo.py`、`test_composer_design.py`、`test_confirmation_feedback.py`、`test_confirmation_lifecycle.py`、`test_confirmed_agent_edits.py`、`test_confirmed_entry_edits.py`
  - `test_confirmed_file_upload.py`、`test_confirmed_labels.py`、`test_context_performance.py`、`test_conversation_chrome.py`、`test_conversation_layout.py`、`test_conversation_reading.py`
  - `test_desktop_agent_journey.py`、`test_execution_entrypoint_scope.py`、`test_history_navigation.py`、`test_initial_attachment_binding.py`、`test_input_refresh_focus.py`、`test_keyboard_navigation.py`
  - `test_m7_catalog_warning.py`、`test_main_model_selector.py`、`test_message_chrome.py`、`test_network_retry_recovery.py`、`test_onboarding_design.py`、`test_operation_confirmation.py`
  - `test_palette_surface_refresh.py`、`test_progress_disclosure.py`、`test_qt_lifetime.py`、`test_recovery_entrypoints.py`、`test_release_concurrency.py`、`test_request_control_binding.py`
  - `test_request_dependency_display.py`、`test_request_history_binding.py`、`test_request_lifecycle_panel.py`、`test_request_priority.py`、`test_request_session_isolation.py`、`test_request_session_scope.py`
  - `test_request_state_binding.py`、`test_request_timeline_view.py`、`test_request_undo_binding.py`、`test_request_view_refresh.py`、`test_service_readiness_view.py`、`test_session_directory.py`
  - `test_session_initial_restore.py`、`test_session_management_actions.py`、`test_session_navigation.py`、`test_session_project_groups.py`、`test_session_scope_notice.py`、`test_session_sidebar_layout.py`
  - `test_session_workspace_navigation.py`、`test_skill_launch_design.py`、`test_source_input_repair.py`、`test_submission_lifecycle.py`、`test_submission_scope_display.py`、`test_task_binding_lifecycle.py`
  - `test_task_design.py`、`test_theme_migration.py`、`test_v2_chat_recovery.py`、`test_visual_hierarchy.py`、`test_window_frame.py`、`test_window_minimum_size.py`
  - `test_window_native_interaction.py`

</details>
