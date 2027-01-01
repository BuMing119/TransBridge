# 智能助手对话与共享模型预设

2026-12-26 · assistant-conversation-interaction · [S01～S09](../../../../plans/assistant-conversation-interaction/plan.md) · FR7.18、FR7.19 · 基于 `b457ac39` 的开发版工作区

## 同一次请求从输入到撤销

1. **S01 会话。** 普通工作和调查保存到同一份 schema 7 会话，归档使用 v2。会话读写、目录重建、切换和清理只接受当前格式，独立面板另用 `standalone-assistant`。移除未发布会话的迁移器和旧摘要导入，防止把不完整历史误认成当前授权。旧文件留在原处。工程、翻译版本、图检查点不随会话改版。
2. **S02 范围。** 移除跨工程汇总、分享、轮询、自定义模板、别名文件及固定角色调度。调查在当前工程和版本内运行，沿用通用调查、手动 Skill 和受限查询。保留图执行与重开所用的 `ActionNode.agent` 和 `StepResult.agent_instance_id`，清理两者需要图格式迁移。
3. **S03 确认。** 依据操作的实际影响决定是否确认。已获准的检查直接执行，混合计划复用一次决定，写入未明时停下核对。计划卡按实际步骤更新，网络失败保留可用的重试入口，避免同一次失败弹出多次反馈。
4. **S04 控制。** 用用户原话、目标、版本和当前权限核对指令，去除编号命令和消息面板。每个控制动作先持久化再分别执行，某一项过期不阻止后项，重开时未确认的动作不自动重发。保留内部 `resume_agent` 以复验旧证据、单次授权、新旧运行关联和费用归属。普通委派能在一次事务内完成四项校验后可移除此接口。
5. **S05 建议。** 在原请求内显示检查进度、折叠结果和分页依据，逐项控制放在任务中心。后续修改只取已点名且仍获准的建议。确认前重读目标，遇到手工改译则停止整批写入。成功的修改沿用正式命令与撤销。
6. **S06 账户。** 在设置中保存模型预设、默认值和子任务许可。显式预设按服务账户取密钥，共享账户并发上限，旧单模型仍可用。使用有效配置的 SHA-256 指纹是为了在进程重启后识别同一凭据槽被外部换钥的情况。会话只存引用与版本，避免把密钥或私有端点写入会话供日后直接比较。
7. **S07 主模型。** 接纳输入时一起保存选择，连续输入仅在权限和绑定相同时合批。切换本身不调用模型。排队、重开、补充、重试和自动继续沿用原绑定，失效时停止相关发送。按账户准备可用上下文，避免新服务收到未授权的旧材料。
8. **S08 子任务。** 仅向模型提供本轮公开候选，本地解析选择键并核对用户原文，逐次发送和重试前复验权限、配置及预算。明确指定不可用时整批不启动。父请求的已用额度随任务保留。
9. **S09 联验。** 更新 [桌面使用说明](../../../dev/assistant-agent-templates.md)、[需求](../../../requirements.md#fr7-18)、[ADR-058](../../../adr/058-assistant-conversation-interaction.md)、计划及文档索引。更新路由回放的输入摘要以匹配删除旧入口后的协议，保留原始语料、模拟输出与断言。调用日志的装配和保留见[桌面增量](../../desktop-interaction-and-logging/story-01-to-11/2026-12-26-001-desktop-feedback-and-local-logs.md)。

## 验证与遗留

- 执行 `uv run --offline --no-sync --no-cache pytest`，按[联验报告](../../../test-reports/desktop-assistant-and-local-logs-2026-12-26.md)的助手核心、Qt、配置及工程存储分组记录路径、筛选、结果和复测。核心组 2,027 项通过，配置组 684 项通过。助手界面整组曾提前退出，拆分复验覆盖 629 项，原因仍待定位。真实桌面面板配合模拟服务的 8 个场景通过，覆盖双模型、单项超时、拒绝、编辑冲突、确认和撤销。
- `uv run --offline --no-sync --no-cache python scripts/evaluate_assistant_requests.py --replay tests/fixtures/assistant_request_routing/synthetic_captures.json` 回放 16 项合成样本通过。结果仅说明本地协议和样本可重放。真实模型质量、网络费用、实体屏幕与系统读屏待验。自然语言控制和显式选模使用保守规则，含混表达可能要求澄清。
- 方案仍为提议，计划仍为草稿。旧开发会话不能在当前界面继续或降级读写。Git 标记未改。

## 按文件核对

按目录列出本次生产代码和回归用例。每行列出主要受影响的定义或位置，动机和验证分组见上文。

<details>
<summary>src/transbridge/application</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `assistant_feedback.py` | `Failure`、`classify_failure`、`failure_text` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/application/assistant_agents</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `budget.py` | `__init__`、`check_time` | S08 候选许可和调用额度 |
| 修订 | `capabilities.py` | `resolve_capabilities` | S08 候选许可和调用额度 |
| 修订 | `models.py` | `AgentTask`、`AgentRun`、`AgentResult` | S08 候选许可和调用额度 |
| 修订 | `options.py` | `AgentOptionError` | S08 候选许可和调用额度 |
| 修订 | `proposal.py` | `batch_schema`、`parse_tasks` | S08 候选许可和调用额度 |
| 新增 | `model_choice.py` | `_named_model`、`_requested_name`、`ModelMenu` | S08 候选许可和调用额度 |

</details>

<details>
<summary>src/transbridge/application/assistant_context</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `admission.py` | `require_admitted`、`update`、`save_wait` | S01 会话格式和恢复边界 |
| 修订 | `budget_policy.py` | `current_state_item` | S01 会话格式和恢复边界 |
| 修订 | `models.py` | `__init__`、`from_dict`、`validate` | S01 会话格式和恢复边界 |
| 修订 | `projection.py` | `_decision_runs`、`append_context` | S01 会话格式和恢复边界 |
| 修订 | `state_queries.py` | `state_section` | S01 会话格式和恢复边界 |
| 移除 | `migration.py` | `import_legacy_summary` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/application/assistant_requests</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `agent_access.py` | `require_result_access`、`require_page_access`、`bind_page_sources` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `agent_cancellation.py` | `control_investigation`、`cancel_agent` | S04 对话操作的归属和重查 |
| 修订 | `agent_delegation.py` | `apply`、`_reject`、`_dispatch` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_findings.py` | `selected_refs`、`_read_material`、`_review` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_messages.py` | `_request_spans`、`action_sources`、`_management_origin` | S04 对话操作的归属和重查 |
| 修订 | `agent_projects.py` | `AgentProjects`、`__init__`、`authorize` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `agent_recovery.py` | `_binding`、`_settle`、`_terminal_data` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_results.py` | `verify_findings`、`agent_index`、`_edit_page` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_resume.py` | `Continuation`、`check_options`、`validate_source` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_routing.py` | `investigation_targets`、`route_investigations`、`mark_unconfirmed_controls` | S04 对话操作的归属和重查 |
| 修订 | `agent_usage.py` | `require_active_run`、`reserve_in_state` | S04、S05 单项控制、建议和证据 |
| 修订 | `archival.py` | `_archives`、`archive_references`、`hydrate_request_state` | S01 会话格式和恢复边界 |
| 修订 | `control_operations.py` | `run_control_call` | S03～S05 对话、授权及结果反馈 |
| 修订 | `control_results.py` | `_call`、`control_receipt`、`finish_control_calls` | S03～S05 对话、授权及结果反馈 |
| 修订 | `deletion.py` | `rollback`、`restore` | S03～S05 对话、授权及结果反馈 |
| 修订 | `input_acceptance.py` | `accept_input`、`apply` | S03～S05 对话、授权及结果反馈 |
| 修订 | `journal.py` | `_check_outcomes`、`read_events` | S03～S05 对话、授权及结果反馈 |
| 修订 | `management.py` | `successor_request`、`clarify_directive`、`reassign_unexecuted_item` | S03～S05 对话、授权及结果反馈 |
| 修订 | `models.py` | `ModelBinding`、`same_account`、`__post_init__` | S03～S05 对话、授权及结果反馈 |
| 修订 | `reconciliation.py` | `apply` | S03～S05 对话、授权及结果反馈 |
| 修订 | `routing.py` | `RoutingBatch`、`from_dict`、`parse_proposal` | S07 输入绑定及重开后的发送目标 |
| 修订 | `routing_commit.py` | `direct_replies`、`apply_routing_state` | S07 输入绑定及重开后的发送目标 |
| 修订 | `routing_recovery.py` | `apply` | S07 输入绑定及重开后的发送目标 |
| 修订 | `routing_results.py` | `run_routing_call`、`apply` | S04 对话操作的归属和重查 |
| 修订 | `scheduler.py` | `TurnAdmission`、`acquire_routing`、`select_next_turn` | S03～S05 对话、授权及结果反馈 |
| 修订 | `service.py` | `__init__`、`transact`、`accept_input` | S03～S05 对话、授权及结果反馈 |
| 修订 | `summary_service.py` | `sources`、`prepared_material` | S01 会话格式和恢复边界 |
| 修订 | `transcript.py` | `from_dict` | S03～S05 对话、授权及结果反馈 |
| 修订 | `turns.py` | `accept`、`record_turn_failure`、`reject_routing_input` | S03～S05 对话、授权及结果反馈 |
| 新增 | `agent_edit_sources.py` | `_intent`、`_sources`、`resolve_edit_intent` | S04、S05 单项控制、建议和证据 |
| 新增 | `agent_intent.py` | `validate_investigation`、`available_checks`、`_matches` | S04 对话操作的归属和重查 |
| 新增 | `model_scope.py` | `_permitted`、`scoped_state`、`scoped_history` | S07 输入绑定及重开后的发送目标 |
| 新增 | `operation_confirmation.py` | `OperationConfirmation`、`operation_confirmation` | S03～S05 对话、授权及结果反馈 |
| 新增 | `routing_batches.py` | `_compatible`、`_pending_group`、`_authorized_sources` | S07 输入绑定及重开后的发送目标 |
| 新增 | `session_models.py` | `SessionModels`、`select_model`、`load_models` | S07 输入绑定及重开后的发送目标 |
| 移除 | `summaries.py` | `RequestSummary`、`_validate_options`、`_public_text` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/application/security</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `tool_arguments.py` | `is_credential`、`has_secret_fields`、`hidden_argument_values` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/application/sessions</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `commands.py` | `retire_deleted_session_logs` | S01 会话格式和恢复边界 |
| 修订 | `gui_facade.py` | `read_conversation`、`_read_snapshot` | S01 会话格式和恢复边界 |
| 修订 | `lifecycle.py` | `delete`、`_delete_record` | S01 会话格式和恢复边界 |
| 修订 | `models.py` | `to_dto`、`from_dto` | S01 会话格式和恢复边界 |
| 移除 | `legacy_owner.py` | `session_snapshot_for_context` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/bootstrap</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `assistant_agents.py` | `bind_agent_runtime` | S04、S05 单项控制、建议和证据 |
| 修订 | `composition.py` | `build_runtime` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/config</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `llm.py` | `model_preset_store`、`apply_assistant_policy`、`load_from_file` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>src/transbridge/config/model_presets</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `__init__.py` | 包导出 | S06 账户和预设的独立配置 |
| 新增 | `models.py` | `ModelPresetError`、`ModelChoice`、`ModelCatalog` | S06 账户和预设的独立配置 |
| 新增 | `store.py` | `_read_directory`、`_execution_config`、`ModelPresetStore` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>src/transbridge/persistence</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `assistant_attachment_cleanup.py` | `_collect`、`_document`、`_artifact_document` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/persistence/v2</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `__init__.py` | 包导出 | S01 会话格式和恢复边界 |
| 修订 | `migration.py` | `migrate_v1`、`migrate_v3_to_v4`、`migrate_to_current` | S01 会话格式和恢复边界 |
| 修订 | `models.py` | `UnsupportedSchemaResult`、`FutureSchemaResult` | S01 会话格式和恢复边界 |
| 修订 | `schema.py` | `schema_for`、`validate_v2`、`_validate_semantics` | S01 会话格式和恢复边界 |
| 修订 | `schema_versions.py` | `schema_version_for` | S01 会话格式和恢复边界 |
| 修订 | `session_archives.py` | `validated_request_material` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/persistence/v2/repository</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `json_repository.py` | `read_snapshot_record`、`load`、`save` | S01 会话格式和恢复边界 |
| 修订 | `session_repository.py` | `load`、`save`、`_validate_record_links` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `__init__.py` | 包导出 | S03～S05 对话、授权及结果反馈 |
| 修订 | `agent_edit_review.py` | `has_investigation`、`AgentEditReview`、`validate` | S04、S05 单项控制、建议和证据 |
| 修订 | `chat_worker.py` | `__init__`、`run` | S03～S05 对话、授权及结果反馈 |
| 修订 | `context_runtime.py` | `__init__`、`verify_material`、`prepare` | S03～S05 对话、授权及结果反馈 |
| 修订 | `context_summary.py` | `__init__`、`chat_stream_with_tools` | S01 会话格式和恢复边界 |
| 修订 | `conversation_orchestrator.py` | `__init__`、`_get_llm_client`、`get_llm_client` | S07 输入绑定及重开后的发送目标 |
| 修订 | `entry_edit_review.py` | `prepare_reviews` | S03～S05 对话、授权及结果反馈 |
| 修订 | `graph_executor.py` | `_run_guard_chain`、`_run_single`、`_stable_step_id` | S03～S05 对话、授权及结果反馈 |
| 修订 | `native_tools.py` | `build_native_tool_definitions` | S03～S05 对话、授权及结果反馈 |
| 修订 | `operation_preview.py` | `build_operation_previews` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_execution.py` | `RequestExecutionGate`、`before`、`_write_items` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_model_input.py` | `RequestModelInput`、`assemble` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_protocol.py` | `routing_definition` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_router.py` | `routing_messages` | S03～S05 对话、授权及结果反馈 |
| 修订 | `routing_context.py` | `request_candidates`、`recent_conversation` | S07 输入绑定及重开后的发送目标 |
| 修订 | `service_readiness.py` | `service_availability`、`read_service_availability` | S07 输入绑定及重开后的发送目标 |
| 修订 | `session_controller.py` | `__init__`、`handle_llm_response`、`SessionController` | S01 会话格式和恢复边界 |
| 修订 | `session_manager.py` | `SessionManager`、`__init__`、`_succeeded` | S01 会话格式和恢复边界 |
| 修订 | `step_execution.py` | `run_step`、`_run_step`、`attempt` | S03～S05 对话、授权及结果反馈 |
| 修订 | `tool_execution_handler.py` | `__init__`、`_ensure_middlewares`、`clear_card` | S03～S05 对话、授权及结果反馈 |
| 修订 | `tool_observation_publisher.py` | `__init__`、`publish` | S03～S05 对话、授权及结果反馈 |
| 新增 | `card_approval.py` | `CardApproval`、`_capture_target` | S03～S05 对话、授权及结果反馈 |
| 新增 | `main_model.py` | `resolve_model`、`MainModel` | S07 输入绑定及重开后的发送目标 |
| 新增 | `main_model_client.py` | `MainModelClient` | S07 输入绑定及重开后的发送目标 |

</details>

<details>
<summary>src/transbridge/smart_assistant/agents</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `__init__.py` | 包导出 | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_context.py` | `fit_turn` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_loop.py` | `investigate` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_models.py` | `checked_identifier`、`ModelSelection`、`AgentModels` | S08 候选许可和调用额度 |
| 修订 | `agent_options.py` | `AgentOptions`、`resolve_options`、`require_current` | S08 候选许可和调用额度 |
| 修订 | `agent_protocol.py` | `start_definitions`、`investigation_context` | S08 候选许可和调用额度 |
| 修订 | `agent_runtime.py` | `__init__`、`for_request`、`validate_batch` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_task_runtime.py` | `reserve`、`execute` | S04、S05 单项控制、建议和证据 |
| 修订 | `agent_tool_executor.py` | `execute_query` | S04、S05 单项控制、建议和证据 |
| 修订 | `desktop.py` | `DesktopAgentCatalog`、`__init__`、`update` | S04、S05 单项控制、建议和证据 |
| 修订 | `service_budget.py` | `acquire_preparation`、`acquire`、`account_budget` | S08 候选许可和调用额度 |
| 修订 | `skill_resolver.py` | `resolve_skills` | S04、S05 单项控制、建议和证据 |
| 移除 | `agent_registry.py` | `AgentRegistry` | S02、S05 去除模板和分享，原位审查 |
| 移除 | `agent_spec.py` | `AgentTemplate`、`AgentSpec`、`AgentInstance` | S02、S05 去除模板和分享，原位审查 |
| 移除 | `agent_templates.py` | `checked_identifier`、`_names`、`_read` | S02、S05 去除模板和分享，原位审查 |

</details>

<details>
<summary>src/transbridge/smart_assistant/guardrails</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `permission.py` | `__init__`、`confirmation`、`before_execute` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/smart_assistant/reflexion</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `retry_handler.py` | `RetryHandler`、`_sanitize_args`、`_restore_sensitive_values` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/smart_assistant/tools</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `__init__.py` | `register_all` | S03～S05 对话、授权及结果反馈 |
| 修订 | `_editor_edits.py` | `_EditConflict`、`__init__`、`commit` | S03～S05 对话、授权及结果反馈 |
| 修订 | `_project_upload.py` | `project_files` | S03～S05 对话、授权及结果反馈 |
| 修订 | `base.py` | `execute_with_guardrails` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/smart_assistant/tools/types</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `execution_context.py` | `ExecutionContext` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>src/transbridge/ui/settings</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `ai_service_page.py` | `AiServicePage`、`__init__`、`_open_presets` | S06 账户和预设的独立配置 |
| 修订 | `connection_checks.py` | `_present` | S06 账户和预设的独立配置 |
| 修订 | `draft.py` | `presets_saved` | S06 账户和预设的独立配置 |
| 新增 | `model_preset_dialog.py` | `_check_preset`、`_perform`、`_button` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>src/transbridge/ui/tools/ai_translator</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `config_presenter.py` | `ConnectionTestResult`、`check_llm_connection` | S06 账户和预设的独立配置 |
| 修订 | `llm_connection_controller.py` | `start`、`_on_result`、`_on_error` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>src/transbridge/ui/tools/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `agent_result_view.py` | `_coverage`、`_details`、`_Suggestions` | S04、S05 单项控制、建议和证据 |
| 修订 | `change_preview_view.py` | `entry_label`、`values` | S03～S05 对话、授权及结果反馈 |
| 修订 | `chat_composition.py` | `initialize_runtime`、`initialize_message_area`、`_execution_failed` | S03～S05 对话、授权及结果反馈 |
| 修订 | `chat_widget.py` | `_init_ui_stage4`、`send_user_message`、`offer_retry` | S03～S05 对话、授权及结果反馈 |
| 修订 | `confirmation_preview_binding.py` | `load`、`received` | S03～S05 对话、授权及结果反馈 |
| 修订 | `confirmation_view.py` | `complete_tool`、`deliver`、`ignore_tool` | S03～S05 对话、授权及结果反馈 |
| 修订 | `conversation_clear.py` | `failed` | S03～S05 对话、授权及结果反馈 |
| 修订 | `desktop_investigations.py` | `capture_project`、`desktop_edit_tools`、`restore_projects` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `execution_mode_view.py` | `refresh` | S03～S05 对话、授权及结果反馈 |
| 修订 | `input_view.py` | `__init__`、`add_model_selector`、`apply_theme` | S03～S05 对话、授权及结果反馈 |
| 修订 | `message_history_view.py` | `visible_record` | S03～S05 对话、授权及结果反馈 |
| 修订 | `message_list_view.py` | `__init__`、`apply_theme`、`add_retry` | S03～S05 对话、授权及结果反馈 |
| 修订 | `operation_preview.py` | `operation_name`、`operation_summary` | S03～S05 对话、授权及结果反馈 |
| 修订 | `panel.py` | `__init__`、`_init_ui`、`_show_session_result` | S03～S05 对话、授权及结果反馈 |
| 修订 | `panel_sessions.py` | `session_failure_message`、`__init__`、`restore` | S01 会话格式和恢复边界 |
| 修订 | `plan_card.py` | `__init__`、`on_step_started`、`on_step_finished` | S03～S05 对话、授权及结果反馈 |
| 修订 | `plan_execution_binding.py` | `__init__`、`confirm`、`start` | S03～S05 对话、授权及结果反馈 |
| 修订 | `react_execution_binding.py` | `__init__`、`_submit_reads`、`_dispatch_result` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_background.py` | `deliver` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_binding.py` | `__init__`、`prepare_model_input`、`handle_response` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_confirmation_binding.py` | `restore`、`validate` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_context_preparation.py` | `prepare_client`、`require_scope`、`prepare` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_context_status.py` | `preparation_failed`、`reject`、`rejected` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_control_binding.py` | `start`、`work`、`received` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_input_binding.py` | `FailedInput`、`submit`、`resume` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_list_view.py` | `RequestListView`、`__init__`、`_update_item` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_management_binding.py` | `capture_failed_turn`、`retry_failed_turn`、`reassign` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_outcome_binding.py` | `reconcile_outcome` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_progress_view.py` | `__init__`、`update_request`、`_refresh_summary` | S04、S05 单项控制、建议和证据 |
| 修订 | `request_session_loading.py` | `load`、`refresh_preview` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_timeline_view.py` | `_terminal_title`、`format_event`、`__init__` | S03～S05 对话、授权及结果反馈 |
| 修订 | `request_turn_selection.py` | `select` | S07 输入绑定及重开后的发送目标 |
| 修订 | `request_undo_binding.py` | `observe`、`_undo`、`_failed` | S04、S05 单项控制、建议和证据 |
| 修订 | `request_view_refresh.py` | `read_projection`、`display` | S03～S05 对话、授权及结果反馈 |
| 修订 | `result_review.py` | `__init__`、`_filter`、`show` | S03～S05 对话、授权及结果反馈 |
| 修订 | `session_directory.py` | `scope_labels`、`_read_directory` | S01 会话格式和恢复边界 |
| 修订 | `session_list_widget.py` | `_rebuild_rows`、`_on_delete` | S01 会话格式和恢复边界 |
| 修订 | `session_row.py` | `__init__`、`apply_theme` | S01 会话格式和恢复边界 |
| 修订 | `session_workspace.py` | `labels` | S01 会话格式和恢复边界 |
| 修订 | `source_input_binding.py` | `present`、`failed` | S03～S05 对话、授权及结果反馈 |
| 修订 | `task_binding.py` | `_on_terminal` | S03～S05 对话、授权及结果反馈 |
| 修订 | `task_monitor.py` | `__init__`、`apply_theme`、`_build_detail` | S03～S05 对话、授权及结果反馈 |
| 修订 | `task_presentation.py` | `task_name`、`task_progress_text` | S03～S05 对话、授权及结果反馈 |
| 修订 | `theme_support.py` | `mark_status` | S03～S05 对话、授权及结果反馈 |
| 修订 | `upload_binding.py` | `AttachmentNotice`、`_parse`、`_received` | S03～S05 对话、授权及结果反馈 |
| 修订 | `window_presentation.py` | `__init__`、`refresh` | S03～S05 对话、授权及结果反馈 |
| 新增 | `check_evidence.py` | `_lines`、`evidence_page`、`CheckEvidence` | S04、S05 单项控制、建议和证据 |
| 新增 | `check_progress.py` | `checks`、`has_suggestions`、`CheckProgress` | S04、S05 单项控制、建议和证据 |
| 新增 | `main_model_selector.py` | `_Selection`、`MainModelSelector` | S07 输入绑定及重开后的发送目标 |
| 新增 | `operation_feedback.py` | `operation_feedback` | S03～S05 对话、授权及结果反馈 |
| 新增 | `request_failure.py` | `FailedTurn`、`pause_failed_turn` | S03～S05 对话、授权及结果反馈 |
| 移除 | `agent_binding.py` | `_details`、`_read_rows`、`_page` | S02、S05 去除模板和分享，原位审查 |
| 移除 | `agent_progress_view.py` | `AgentProgress`、`investigation_count`、`_label` | S02、S05 去除模板和分享，原位审查 |
| 移除 | `agent_project_access.py` | `result_label`、`_summary`、`ProjectReviewAccess` | S02、S05 去除模板和分享，原位审查 |
| 移除 | `agent_project_review.py` | `_Sources`、`_label`、`AgentProjectReview` | S02、S05 去除模板和分享，原位审查 |

</details>

<details>
<summary>src/transbridge/ui/tools/smart_assistant/session_binding</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `conversation.py` | `__init__`、`handle_response` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>src/transbridge/ui/tools/smart_assistant/tool_card</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `batch.py` | `__init__`、`set_step_result`、`mark_executing` | S03～S05 对话、授权及结果反馈 |
| 修订 | `single.py` | `__init__`、`set_result`、`mark_executing` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>tests/application/assistant_agents</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_budget.py` | `_session`、`test_model_change_never_resets_parent_allowance_and_preserves_charge_identity`、`bind` | S08 候选许可和调用额度 |

</details>

<details>
<summary>tests/application/assistant_context</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_context_review.py` | `test_other_account_cannot_resume_a_wait_or_replace_its_pending_summary` | S01 会话格式和恢复边界 |
| 修订 | `test_context_store.py` | `test_reopened_summaries_require_the_same_source_ownership_and_keep_only_latest_rules` | S01 会话格式和恢复边界 |
| 修订 | `test_decision_context.py` | `test_unversioned_decision_state_is_rejected` | S01 会话格式和恢复边界 |
| 移除 | `test_migration.py` | `test_older_excerpt_survives_new_turns_and_revisions_without_claiming_coverage`、`test_latest_system_revision_replaces_only_rules_and_keeps_old_summary` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/application/assistant_requests</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_access.py` | `admitted` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `test_agent_delegation.py` | `test_durable_atomic_batch_replay_and_restart`、`test_invalid_batch_never_reserves_or_dispatches`、`test_retry_model_choice_uses_verified_original_input_without_new_control_authority` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_findings.py` | `seed_findings` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_recovery.py` | `test_concurrent_check_timeline_projects_only_changed_dispatch_and_persisted_status`、`test_advanced_options_survive_recovery_and_belong_only_to_their_run` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_archival.py` | `test_terminal_with_unsettled_effect_remains_inline_and_context_references_survive`、`test_damaged_archive_fails_closed_instead_of_dropping_old_request` | S01 会话格式和恢复边界 |
| 修订 | `test_routing.py` | `test_supplement_and_new_question_use_their_own_models`、`test_model_cannot_supply_a_binding_or_create_a_hidden_parent_link`、`test_corrupt_saved_model_binding_stops_routing` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_routing_recovery.py` | `_partial`、`test_aba_inputs_keep_order_and_account_authority_across_restart`、`test_replan_restart_and_automatic_turn_reuse_original_binding` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_routing_results.py` | `_setup`、`test_model_binding_is_verified_locally_and_never_part_of_a_tool_reply` | S04 对话操作的归属和重查 |
| 修订 | `test_summary_service.py` | `test_history_reopens_and_preparation_never_writes`、`forbid_write` | S01 会话格式和恢复边界 |
| 新增 | `test_agent_intent.py` | `_check`、`_route`、`test_non_authorizing_language_cannot_be_reduced_to_a_recheck` | S04 对话操作的归属和重查 |
| 移除 | `test_summaries.py` | `request`、`history`、`test_legacy_old_discussion_is_quoted_with_ranges_but_recent_messages_are_not_duplicated` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/application/sessions</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_aggregate.py` | `test_current_session_with_missing_controller_and_foreign_job_is_explicitly_degraded` | S01 会话格式和恢复边界 |
| 修订 | `test_persistence_adapter.py` | `test_missing_owner_is_never_inferred_from_reader` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/bootstrap</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_assistant_agent_projects.py` | `start`、`_runtime`、`test_shared_budget_separate_readers_and_result_isolation_survive_session_switch` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `test_desktop_agent_projects.py` | `desktop`、`test_project_deletion_blocks_rebinding_old_snapshots_and_failure_allows_rechecking` | S02、S05 去除模板和分享，原位审查 |

</details>

<details>
<summary>tests/config</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `preset_support.py` | `PresetCredentials`、`preset_repository`、`investigation_presets` | S06 账户和预设的独立配置 |
| 新增 | `test_model_presets.py` | `_resolve`、`test_scoped_credentials_survive_environment_and_other_settings_saves`、`test_shared_account_rotation_limits_and_delete_preserve_other_accounts` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>tests/contracts/security</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_tool_schema_security.py` | `test_register_all_is_idempotent` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>tests/contracts/terminology_sync</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_desktop_assistant_parity.py` | `__init__`、`preflight`、`activate_mapping` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>tests/fixtures/assistant_request_routing</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `synthetic_captures.json` | 会话或路由样本 | S09 复验授权、路由和实际调用 |

</details>

<details>
<summary>tests/infra</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_provider_matrix.py` | `test_desktop_batch_calls_only_the_selected_service_with_its_own_credentials`、`respond` | S08 候选许可和调用额度 |

</details>

<details>
<summary>tests/persistence</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_assistant_attachment_cleanup.py` | `_document`、`test_cleanup_preserves_current_backup_and_retained_references_without_age_rules`、`test_cleanup_handles_ordinary_and_result_evidence_across_retention_sources` | S01 会话格式和恢复边界 |
| 修订 | `test_session_request_storage.py` | `test_damaged_committed_segment_quarantines_manifest_and_refuses_save`、`test_manifest_publish_failure_keeps_previous_references_and_watermark`、`test_unsupported_session_version_remains_read_only_and_discoverable` | S01 会话格式和恢复边界 |
| 移除 | `legacy_session.py` | `export_legacy_source`、`run_legacy_session`、`_seed` | S01 会话格式和恢复边界 |
| 移除 | `test_session_compatibility.py` | `legacy_source`、`test_legacy_archive_and_inline_dispatch_round_trip_in_both_versions`、`test_staged_parent_never_reaches_history_and_legacy_revision_survives_recovery` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/persistence/v2</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_assistant_session_migration.py` | `test_session_has_no_migration_path` | S01 会话格式和恢复边界 |
| 修订 | `test_long_session_paths.py` | `test_session_save_rebuild_catalog_and_reopen_from_both_path_forms` | S01 会话格式和恢复边界 |
| 修订 | `test_repository.py` | `_session_dto`、`test_invalid_or_forged_v1_session_is_never_imported_or_modified` | S01 会话格式和恢复边界 |
| 修订 | `test_repository_read_snapshot.py` | 模块声明与用例参数 | S01 会话格式和恢复边界 |
| 修订 | `test_session_catalog_recovery.py` | `test_catalog_rebuild_keeps_unsupported_records_unavailable_and_intact` | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/persistence/v2/fixtures</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 移除 | `session-v1.json` | 会话或路由样本 | S01 会话格式和恢复边界 |

</details>

<details>
<summary>tests/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_tool_integration.py` | 模块声明与用例参数 | S04、S05 单项控制、建议和证据 |
| 修订 | `test_conversation_orchestrator_lifecycle.py` | `test_main_model_rechecks_account_and_material_on_each_provider_attempt`、`Client`、`revoked` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_english_prompt_surface.py` | `test_builtin_translation_skill_uses_registered_tools`、`test_builtin_agent_instructions_are_english` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_input_validation_guard.py` | `_approved_edit_context`、`test_translation_without_approval_cannot_change_the_project`、`test_plain_translation_text_reaches_the_real_editor_unchanged` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_plan_startup_failure.py` | `test_plan_start_failure_reaches_original_feedback_and_releases_round`、`test_failed_history_or_resource_cleanup_does_not_keep_the_round_active` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_execution.py` | `test_saved_result_query_ignores_missing_selection_but_keeps_authorization`、`test_unadmitted_step_blocks_the_entire_proposal_before_preparing_effects` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_round_context.py` | `test_legacy_round_receives_fresh_workspace_without_persisting_it` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_service_readiness.py` | `test_missing_turn_reference_cannot_fall_back_to_global_client`、`test_default_preset_readiness_does_not_fall_back_to_global_key_or_another_account` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_session_controller.py` | `controller_tools`、`test_llm_response_with_steps_thinking_to_awaiting`、`test_llm_response_single_step_presents_tool_card` | S01 会话格式和恢复边界 |
| 修订 | `test_session_controller_integration.py` | `_create_wired_controller`、`test_single_tool_react_flow`、`test_multi_step_react_batch` | S01 会话格式和恢复边界 |
| 修订 | `test_session_manager.py` | `test_create_session_persists_file`、`test_get_session_returns_full_data`、`test_get_session_does_not_change_last_active` | S01 会话格式和恢复边界 |
| 修订 | `test_step_receipt_concurrency.py` | `pending_gates` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_task_monitor.py` | `test_running_card_labels`、`test_write_feedback_preserves_file_name_and_excludes_internal_state` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_tool_execution_security.py` | `test_detached_read_retry_defers_conversation_and_ui_finalization` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_workflow_closure_audit.py` | `test_model_cannot_inject_step_identity` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>tests/smart_assistant/agents</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_cancellation.py` | `_action`、`test_only_verified_cancellation_can_reach_one_run`、`_route` | S04 对话操作的归属和重查 |
| 修订 | `test_agent_loop.py` | `__init__`、`chat_stream_with_tools`、`test_last_query_is_not_delivery_if_next_turn_cannot_run` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_messages.py` | `test_targeted_supplement_when_no_other_item_is_ready`、`case`、`test_same_receipt_and_distinct_call_ids_do_not_duplicate_or_cross_runs` | S04 对话操作的归属和重查 |
| 修订 | `test_agent_models.py` | `test_desktop_model_keys_and_explicit_names_must_match_each_task`、`test_service_revalidation_ignores_rename_and_unrelated_edits_but_stops_stale_sends`、`test_presets_share_live_account_limit_across_windows_and_main_agent` | S08 候选许可和调用额度 |
| 修订 | `test_agent_resume.py` | `test_batch_edits_only_extend_the_active_investigation_turn`、`test_optional_controls_and_fields_follow_independent_flags`、`test_continue_from_user_instruction_never_reuses_previous_execution` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_task_runtime.py` | `_admit`、`publish` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_tool_isolation.py` | `test_repeated_registration_never_exposes_private_tools_or_role_presets` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_desktop_agents.py` | `_runtime`、`_options`、`test_missing_config_cannot_launch_and_reloading_revokes_stale_clients` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_desktop_investigation_protocol.py` | `_prepare`、`test_authorized_desktop_rebuilds_public_options_for_real_provider_input`、`test_unconfigured_desktop_does_not_start_agents` | S04、S05 单项控制、建议和证据 |
| 移除 | `test_agent_templates.py` | `resolve`、`test_local_role_does_not_replace_a_legacy_preset_or_a_manual_skill`、`test_invalid_or_duplicate_templates_reject_reload_atomically` | S02、S05 去除模板和分享，原位审查 |

</details>

<details>
<summary>tests/smart_assistant/tools</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_translation_task_lifecycle.py` | `test_assistant_manifest_uses_shared_config_signature_and_gui_never_reexecutes_it` | S03～S05 对话、授权及结果反馈 |

</details>

<details>
<summary>tests/ui</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_settings_connection_feedback.py` | `test_connection_failure_at_settings_preserves_reason_but_no_provider_details`、`fail` | S06 账户和预设的独立配置 |
| 修订 | `test_ui_settings_dialog.py` | `test_preview_failure_shows_active_theme_and_recovers_on_a_new_choice`、`unavailable`、`test_save_validation_feedback_stays_visible_on_every_settings_page` | S06 账户和预设的独立配置 |
| 新增 | `test_model_preset_dialog.py` | `_settle`、`_edit`、`test_settings_edits_reopen_and_explicit_tests_use_the_correct_service` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>tests/ui/tools</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_llm_connection_controller.py` | `test_connection_error_classified_before_crossing_worker_boundary`、`Unauthorized`、`deny` | S06 账户和预设的独立配置 |

</details>

<details>
<summary>tests/ui/tools/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_agent_binding.py` | `test_native_task_projection_only_uses_exact_run_without_extra_subscription`、`test_each_page_rechecks_authorization_and_clears_unavailable_content`、`verify` | S02、S05 去除模板和分享，原位审查 |
| 修订 | `test_agent_journey.py` | `local_details`、`test_foreground_wakes_after_read_only_jobs_and_cites_their_results` | S09 复验授权、路由和实际调用 |
| 修订 | `test_agent_progress.py` | `_request`、`dispatch`、`test_narrow_card_reorders_in_place_retaining_focus_stop_and_result_target` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_agent_result_review.py` | `_sample`、`test_review_shows_literal_evidence_preserves_focus_and_requires_explicit_choice`、`test_recorded_changes_and_failures_are_distinct_from_suggestions_and_material_gaps` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_attachment_composer.py` | `test_parser_failure_keeps_private_diagnostics_out_of_chat`、`broken_parser`、`test_oversized_material_budget_stops_before_provider_and_explains_recovery` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_change_review.py` | `test_summary_hides_technical_identifiers_but_preserves_user_translation` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_composer_design.py` | `test_mode_is_always_visible_and_reflects_restore_without_emitting_change` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_confirmation_feedback.py` | `test_tool_result_returns_to_original_card_only`、`test_late_result_cannot_update_a_new_card_with_the_same_call_id`、`test_batch_results_remain_separate_for_repeated_tools` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_confirmation_lifecycle.py` | `test_active_plan_cancelled_child_closes_real_controller_without_restarting_model` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_confirmed_agent_edits.py` | `_material`、`investigated`、`_completed_checks` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_confirmed_file_upload.py` | `show_card`、`test_confirmed_upload_returns_file_receipt_to_admitted_request` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_confirmed_labels.py` | `show_card`、`test_confirmed_label_scan_and_commit` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_desktop_agent_journey.py` | `desktop`、`provider`、`offline` | S09 复验授权、路由和实际调用 |
| 修订 | `test_execution_entrypoint_scope.py` | `_management`、`test_recovery_intents_wait_without_capturing_the_wrong_selection`、`test_retry_failed_turn_requests_workspace_switch_even_when_view_is_inactive` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_history_navigation.py` | `test_historical_tool_messages_never_recreate_execution_controls`、`test_copy_and_accessibility_preserve_user_literals_when_technical_receipts_are_hidden` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_network_retry_recovery.py` | `test_timeout_retry_button_resumes_original_work`、`respond`、`test_independent_attempts_keep_separate_notices_and_only_current_retry_works` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_release_concurrency.py` | `test_release_completed_before_callback_registration_is_current`、`test_delayed_release_cleans_original_waiters_without_touching_replacement` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_control_binding.py` | `test_storage_failure_is_exposed_without_synthetic_success_or_retry`、`test_control_rejection_uses_only_classified_failure` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_history_binding.py` | `test_reopen_hides_receipts_without_filtering_identical_literals_in_user_text` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_lifecycle_panel.py` | `environment`、`test_summary_generation_failure_waits_without_failing_business_request`、`test_immediate_ignore_waits_for_busy_release_without_blocking_or_losing_intent` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_session_isolation.py` | `test_clear_storage_failure_retains_original_conversation` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_request_session_scope.py` | `_binding` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_request_timeline_view.py` | `test_dialog_pages_refreshes_and_reveals_only_explicit_plain_text_diagnostics`、`test_timeline_buttons_are_independent_from_request_control`、`test_session_timeline_stays_reachable_without_requests_or_pending_inputs` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_request_undo_binding.py` | `fail`、`test_unavailable_and_failed_undo_expose_reason_without_retry` | S04、S05 单项控制、建议和证据 |
| 修订 | `test_request_view_refresh.py` | `_request`、`_binding`、`test_changed_session_discards_old_read_and_coalesces_refreshes` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_service_readiness_view.py` | `test_invalid_address_and_secret_stay_out_of_header_and_accessibility` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_session_directory.py` | `test_standalone_session_reopens_on_worker_with_complete_history`、`observe`、`test_restore_failure_never_creates_a_replacement_conversation` | S01 会话格式和恢复边界 |
| 修订 | `test_session_project_groups.py` | `test_current_project_expands_with_variants_and_others_remain_browsable`、`test_unavailable_generated_project_id_displays_friendly_group_label_and_remains_searchable` | S01 会话格式和恢复边界 |
| 修订 | `test_source_input_repair.py` | `test_source_repair_keeps_the_action_and_shows_only_a_user_facing_reason` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_submission_lifecycle.py` | `manager`、`test_detached_synchronous_plan_remains_scoped_cancellable_and_persisted` | S07 输入绑定及重开后的发送目标 |
| 修订 | `test_task_binding_lifecycle.py` | `test_detached_cancel_notifies_once_without_changing_new_round_context`、`test_terminal_feedback_omits_internal_identifiers_and_errors_without_losing_counts` | S03～S05 对话、授权及结果反馈 |
| 修订 | `test_theme_migration.py` | `test_theme_refresh_preserves_message_session_task_and_thinking_state` | S01 会话格式和恢复边界 |
| 新增 | `test_main_model_selector.py` | `configured`、`test_rapid_switches_capture_model_before_admission_and_isolate_accounts`、`test_session_keeps_selection_without_dispatch_and_rejects_stale_window` | S07 输入绑定及重开后的发送目标 |
| 新增 | `test_operation_confirmation.py` | `test_card_preparation_failure_releases_turn_without_exposing_account_data`、`test_chat_read_plan_pause_and_retry_do_not_broadcast_identifiers`、`test_mixed_plan_uses_one_decision_and_rejects_replay` | S03～S05 对话、授权及结果反馈 |
| 移除 | `test_agent_project_review.py` | `_until`、`_Projects`、`review` | S02、S05 去除模板和分享，原位审查 |

</details>
