# 桌面反馈、失败恢复与本地排障日志

2026-12-26 · desktop-interaction-and-logging · [S01～S11](../../../../plans/desktop-interaction-and-logging/plan.md) · [FR35](../../../requirements/desktop-interaction-and-logging.md) · 基于 `b457ac39` 的开发版工作区

## 如何判定结果和下一步

| 范围 | 变更及原因 |
|---|---|
| S01 任务 | 任务导航、任务中心、执行窗口、引导和通知按相同的任务事实解释结果。分开普通正文与技术详情，按动作能力显示入口。保留业务键，避免把同文的两次失败去重成一次 |
| S02 建项、帮助、设置与更新 | 区分导入其他格式和补译。菜单、引导、帮助及本地化资源同步。预览失败显示实际主题，保存失败保留输入。更新取消、安装失败和后台任务未退出分别反馈 |
| S03 工程、版本与编辑 | 切换后丢弃失效回调，工作台缺失时限次恢复。工程或目标改变就阻止应用。草稿和可复制内容在写入失败时保留，切回原版本时重读还原点并按身份恢复选择。新备份按本地时间和重名序号区分，旧名称不改。未能安全收尾时阻止退出 |
| S04 写出 | 普通导出自动检查。按原来源和译名方案恢复确定失败项，重新检查覆盖权限、目标及工程版本。首轮成功、跳过、取消和待核实项都不重放。FOMOD 检查失效或目标变化时阻止使用旧确认，保留影响范围和发布结果 |
| S05 术语 | 用结构化状态判断权限和关联，检查后显示影响摘要，替换前核对先前审阅的目标。预览与同步提交分开，减少误写 |
| S06 翻译 | 进度来自任务事件。已合并后记录失败仅允许补存记录，缺少结果时先核对原工程。重试保存不重做模型调用或再次合并。查看器和离线校对找回沿用旧文件读取 |
| S07 ParaTranz | 用服务错误分类生成反馈，登录过期沿用登录入口。私信和讨论写入未明时保留草稿，提供只读核对。没有明确幂等保证时不自动重试写入或跟随重定向 |
| S08 模型调用 | 记录两类服务客户端实际发送的业务参数、工具执行、拒绝及响应。请求、重试、主助手、子任务和工作流按组关联。重复材料仅在组内引用。同一请求捕获的凭据遮盖跨线程生效。禁止把第三方请求转储、私信和日志写入异常中的正文送往普通日志或控制台 |
| S09A 同步 | 逐项记录参与比较的内容，包括无变更项。分别保存匹配、提交和远端确认。无法判明用途的扩展字段跳过并标记记录不完整 |
| S09B 工程和文件 | 将导入、保存、恢复、覆盖、导出、重试和 FOMOD 发布串回原操作。区分文件已产生、写入已确认和仍需核查三种事实 |
| S10 保留 | 帮助菜单定位实际日志根目录，放置说明。受管目录使用写入和读取占用保护。会话正式删除后用持久标记阻止迟到写入，后台重试被占用的清理。清空聊天和删除工程不触发该清理 |
| S11 复查 | 核对正式调用路径、测试宿主、技术详情、正常业务键、加载与关闭。更新需求状态、[ADR-059](../../../adr/059-desktop-interaction-and-logging.md)、实施计划及文档索引。助手对话和模型选择见[助手增量](../../assistant-conversation-interaction/story-01-to-09/2026-12-26-001-conversation-and-models.md) |

## 本机数据与验证

- 受管记录包含翻译、助手对话、业务参数和本机路径。分享前须检查内容。保留期初值为 14 天，总量初值为 5 GiB，活动记录和最新完整任务受保护。未知文件和旧日志不纳入删除范围。清理试验仅用合成临时目录。
- `uv run --offline --no-sync --no-cache pytest` 的分组、参数、复验和未覆盖项见[联验报告](../../../test-reports/desktop-assistant-and-local-logs-2026-12-26.md)。工程、文件及持久化组 1,815 项通过、5 项跳过。桌面前组 2,444 项通过，1 项跳过。日志联测 130 项通过。100 份合成插件中首次写入尝试 100 次，失败项重试 15 次，已成功文件未被重写。
- 限制包括仅能在当前进程重建原输入的子集重试、同窗口同账户的临时私信草稿、进程异常终止时最后一次流式响应可能缺失。真实网络、安装、物理显示和读屏仍待验。既有 CLI 和 MCP 机器协议未调整。

## 按文件核对

按目录列出本次生产代码和回归用例。每行列出主要受影响的定义或位置，动机和验证分组见上文。

<details>
<summary>src/transbridge/ai_translator/post_processor</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `proofread_pipeline.py` | `_process_proofread` | S06 翻译进度、合并和恢复 |

</details>

<details>
<summary>src/transbridge/ai_translator/translator</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `auto_translator.py` | `translate` | S06 翻译进度、合并和恢复 |
| 修订 | `batch_runner.py` | `run` | S06 翻译进度、合并和恢复 |
| 修订 | `reuse.py` | `admit_translation_reuse`、`report_reuse_failures` | S06 翻译进度、合并和恢复 |
| 修订 | `run_terms.py` | `seed_existing` | S06 翻译进度、合并和恢复 |

</details>

<details>
<summary>src/transbridge/application</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `file_upload.py` | `wire_records`、`execute_file_upload`、`_completed` | S02、S11 桌面提示与入口复查 |
| 修订 | `file_upload_diff.py` | `plan_file_changes` | S02、S11 桌面提示与入口复查 |
| 修订 | `file_upload_execution.py` | `comparison_plan`、`_compare`、`upload_one` | S02、S11 桌面提示与入口复查 |
| 修订 | `file_upload_renames.py` | `finish` | S02、S11 桌面提示与入口复查 |
| 新增 | `entry_log.py` | `record_entries` | S03、S09B 工程归属和写入证据 |

</details>

<details>
<summary>src/transbridge/application/assistant_requests</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `local_history.py` | `TurnTrace`、`RequestLogs` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/application/categorized_upload</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `diagnostics.py` | `transfer_identity` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>src/transbridge/application/fomod</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `publish.py` | `StagingPackPublisher`、`publish` | S04、S09B 安全写出与发布结果 |
| 新增 | `publication_log.py` | `observe_publication`、`record_members` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/io</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `json_export.py` | `JsonExportPreflight`、`preflight_json_export`、`__call__` | S04、S09B 安全写出与发布结果 |
| 修订 | `migration_target.py` | `MigrationTargetChanged`、`__init__` | S04、S09B 安全写出与发布结果 |
| 修订 | `native_write.py` | `native_write_draft`、`preflight_write_batch` | S04、S09B 安全写出与发布结果 |
| 修订 | `open_translation_file.py` | `OpenFileError`、`__init__`、`prepare_open_file` | S04、S09B 安全写出与发布结果 |
| 修订 | `operation_write_batch.py` | `__call__`、`_execute` | S04、S09B 安全写出与发布结果 |
| 新增 | `export_log.py` | `_Attempt`、`observe_checks`、`run_export` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/io/operation_write</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `plan.py` | `HydratedWriteDraft` | S04、S09B 安全写出与发布结果 |
| 修订 | `preflight.py` | `HydratedWritePreflightService` | S04、S09B 安全写出与发布结果 |
| 修订 | `publication_result.py` | `operation_result` | S04、S09B 安全写出与发布结果 |
| 修订 | `workload.py` | `__call__`、`_execute` | S04、S09B 安全写出与发布结果 |
| 新增 | `batch_status.py` | `batch_status` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/io/plugin_transfer</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `preflight.py` | `PluginTransferPreflightService` | S04、S09B 安全写出与发布结果 |
| 修订 | `workload.py` | `__call__`、`_execute` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/io/publish</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `coordinator.py` | `_render_validate_commit`、`replace_validated_artifact`、`_backup_if_required` | S04、S09B 安全写出与发布结果 |
| 修订 | `guards.py` | `__init__`、`commit` | S04、S09B 安全写出与发布结果 |
| 修订 | `plugin_bundle.py` | `publish`、`_validate`、`_commit` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/local_logs</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `__init__.py` | 包导出 | S08、S10 本地日志保护和保留 |
| 新增 | `events.py` | `safe_text`、`_protect`、`snapshot` | S08、S10 本地日志保护和保留 |
| 新增 | `group.py` | `LogGroup`、`start_group`、`bind_group` | S08、S10 本地日志保护和保留 |
| 新增 | `guide.py` | `ensure_guide` | S08、S10 本地日志保护和保留 |
| 新增 | `paths.py` | `_identity`、`assistant_directory`、`_component` | S08、S10 本地日志保护和保留 |
| 新增 | `protection.py` | `_plain_stat`、`plain_file`、`check_directory` | S08、S10 本地日志保护和保留 |
| 新增 | `retention.py` | `CleanupReport`、`_Group`、`_directories` | S08、S10 本地日志保护和保留 |
| 新增 | `runtime.py` | `logging_incomplete`、`report_missing`、`log_root` | S08、S10 本地日志保护和保留 |
| 新增 | `session_deletion.py` | `is_deleted`、`_persist`、`_write_marker` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/application/preflight</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `operation.py` | `OperationPreflightResult`、`DomainPreflightResult`、`evaluate` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/application/projects</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `lifecycle.py` | `ProjectLifecycleService` | S03、S09B 工程归属和写入证据 |
| 修订 | `provisioning.py` | `ProjectProvisioningService` | S03、S09B 工程归属和写入证据 |
| 修订 | `snapshots.py` | `restore`、`_restore` | S03、S09B 工程归属和写入证据 |
| 新增 | `import_log.py` | `begin_import`、`_target`、`record_source` | S03、S09B 工程归属和写入证据 |
| 新增 | `operation_log.py` | `receipt`、`observe_save`、`storage_write` | S03、S09B 工程归属和写入证据 |

</details>

<details>
<summary>src/transbridge/application/security</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `diagnostic_logging.py` | `protect_client_credentials`、`protect_credential_echo`、`application_record` | S08、S10 本地日志保护和保留 |
| 修订 | `redaction.py` | 敏感字段匹配规则 | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/application/sync</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `download_merge.py` | `publish_results`、`_receipt` | S09A 同步证据及确认结果 |
| 修订 | `download_view.py` | `source_feedback` | S09A 同步证据及确认结果 |
| 修订 | `project_download.py` | `__init__`、`compare`、`_compare` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>src/transbridge/application/sync_log</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `__init__.py` | 包导出 | S09A 同步证据及确认结果 |
| 新增 | `download.py` | `DownloadLog`、`_entry`、`_snapshot` | S09A 同步证据及确认结果 |
| 新增 | `scope.py` | `TransferLog`、`failure`、`cancelled` | S09A 同步证据及确认结果 |
| 新增 | `upload.py` | `upload_log`、`_selection`、`wire_mapping` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>src/transbridge/application/tasks</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `activity.py` | `TaskNavigationIntent`、`has_partial_outcome`、`activity_from_snapshot` | S01 状态、动作和技术详情 |
| 修订 | `models.py` | `JobSpec` | S01 状态、动作和技术详情 |
| 修订 | `result_application.py` | `acknowledge` | S06 翻译进度、合并和恢复 |
| 修订 | `runtime.py` | `try_commit` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>src/transbridge/application/tasks/actions</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `contracts.py` | `TaskCenterItem` | S01 状态、动作和技术详情 |
| 修订 | `task_center.py` | `execute`、`validate_preparation`、`_history_item` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>src/transbridge/application/tasks/history</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `record.py` | `TaskHistoryRecord`、`__post_init__`、`from_terminal_event` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>src/transbridge/application/terminology_sync</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `display_text.py` | `outcome_reason` | S05 术语范围、确认和反馈 |
| 修订 | `result_rows.py` | `_row` | S05 术语范围、确认和反馈 |
| 修订 | `service.py` | `activate_mapping`、`issue_mapping_replacement_confirmation`、`_mapping_request_hash` | S05 术语范围、确认和反馈 |
| 新增 | `preflight.py` | `MappingStatus`、`mapping_status`、`TerminologySyncPreflight` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>src/transbridge/application/translation</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `proofread_log_recovery.py` | `recover_proofread_logs`、`_recover`、`_request_messages` | S08 调用记录及离线找回 |
| 修订 | `saved_candidates.py` | `commit_saved_candidates`、`apply_saved_candidates` | S06 翻译进度、合并和恢复 |

</details>

<details>
<summary>src/transbridge/bootstrap</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `terminology_sync_inputs.py` | `preflight`、`_inspect`、`_account_status` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>src/transbridge/config</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `storage_location.py` | `active_storage_root` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/infra</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `anthropic_client.py` | `AnthropicClient`、`_chat`、`_chat_stream` | S08 调用记录及离线找回 |
| 修订 | `anthropic_tool_calling.py` | `_run_stream` | S08 调用记录及离线找回 |
| 修订 | `openai_client.py` | `OpenAICompatibleClient`、`_chat`、`_chat_stream` | S08 调用记录及离线找回 |
| 修订 | `openai_responses_structured.py` | `validate_structured_response`、`consume_structured_response_stream` | S08 调用记录及离线找回 |
| 修订 | `openai_tool_calling.py` | `_consume_stream`、`send` | S08 调用记录及离线找回 |
| 新增 | `llm_call_log.py` | `WorkflowChannel`、`workflow_channel`、`_Call` | S08 调用记录及离线找回 |
| 新增 | `llm_log_projection.py` | `tool_schemas`、`protected_arguments`、`visible_request` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/paratranz</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `batch_download_snapshot.py` | `_read_source_files` | S07、S09A 远端操作和送达核对 |
| 修订 | `file_publication.py` | `diagnostic_context`、`_request`、`_decode_response` | S07、S09A 远端操作和送达核对 |
| 修订 | `management_queries.py` | `message_records`、`read_issue_detail` | S07、S09A 远端操作和送达核对 |
| 修订 | `paratranz_client.py` | `ParatranzClient`、`_status_error`、`_request` | S07、S09A 远端操作和送达核对 |
| 修订 | `project_upload.py` | `compare`、`_compare` | S07、S09A 远端操作和送达核对 |
| 修订 | `sync_diagnostics.py` | `log_sync_diagnostics`、`_context`、`_emit` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>src/transbridge/paratranz/api</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `paratranz_issues_api.py` | `reply_issue` | S07、S09A 远端操作和送达核对 |
| 修订 | `paratranz_mails_api.py` | `ParatranzMailsAPI`、`send_mail` | S07、S09A 远端操作和送达核对 |

</details>

<details>
<summary>src/transbridge/persistence</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `session_lifecycle.py` | `load` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/persistence/project_store</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `archive.py` | `export_project`、`_export`、`import_project` | S03、S09B 工程归属和写入证据 |
| 修订 | `lifecycle.py` | `_provision`、`_save` | S03、S09B 工程归属和写入证据 |
| 修订 | `opening.py` | `open_path`、`prepare_path`、`_prepare_path` | S03、S09B 工程归属和写入证据 |

</details>

<details>
<summary>src/transbridge/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `tool_logging.py` | `step_trace`、`ToolAttempt`、`tool_attempt` | S08、S10 本地日志保护和保留 |
| 新增 | `turn_logging.py` | `for_binding`、`record_reply` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/ui</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `app.py` | `_RuntimeLogHandler`、`_close_logging`、`handleError` | S08、S10 本地日志保护和保留 |
| 修订 | `drop_review.py` | `__init__`、`review` | S02、S11 桌面提示与入口复查 |
| 修订 | `drop_router.py` | `resolve`、`_inspect_directory`、`_inspect_file` | S02、S11 桌面提示与入口复查 |
| 修订 | `main_window.py` | `_cleanup`、`start_foreground_task` | S02、S11 桌面提示与入口复查 |
| 修订 | `project_recovery.py` | `__init__` | S03 编辑目标和恢复保护 |
| 修订 | `project_rows.py` | `capture_migration_rows`、`read` | S03 编辑目标和恢复保护 |
| 修订 | `settings_dialog.py` | `__init__`、`apply_draft`、`_save_text_encodings` | S02、S11 桌面提示与入口复查 |
| 修订 | `workers.py` | `ParaTranzOperation`、`run` | S02、S11 桌面提示与入口复查 |
| 新增 | `paratranz_feedback.py` | `rejected`、`service_feedback` | S07、S09A 远端操作和送达核对 |
| 新增 | `project_feedback.py` | `project_diagnostic`、`project_failure` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/ui/coordinators</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `guided_project_coordinator.py` | `can_submit`、`_finish_transport_error`、`_fail_result` | S03 编辑目标和恢复保护 |
| 修订 | `migration_coordinator.py` | `run_migration`、`prepare`、`publish` | S03、S09B 工程归属和写入证据 |
| 修订 | `open_file_coordinator.py` | `start`、`prepare`、`done` | S03 编辑目标和恢复保护 |
| 修订 | `parse_coordinator.py` | `apply_migration`、`submit`、`_run_parse_esp` | S03 编辑目标和恢复保护 |
| 修订 | `parse_migration.py` | `prepare_parse_migrations` | S03 编辑目标和恢复保护 |
| 修订 | `profile_variant_save.py` | `_failed` | S03 编辑目标和恢复保护 |
| 修订 | `project_coordinator.py` | `failed`、`_start_current_project_open`、`_open_operation` | S03 编辑目标和恢复保护 |
| 修订 | `project_creation_operation.py` | `start`、`run`、`unavailable` | S04、S09B 安全写出与发布结果 |
| 修订 | `project_management_coordinator.py` | `_show_failure` | S03 编辑目标和恢复保护 |
| 修订 | `project_open_operation.py` | `start`、`run`、`refresh` | S04、S09B 安全写出与发布结果 |
| 修订 | `project_text_encoding_coordinator.py` | `start`、`fail`、`_diagnostics` | S03 编辑目标和恢复保护 |
| 修订 | `project_transfer_coordinator.py` | `failed`、`restore`、`_restore_snapshot` | S03 编辑目标和恢复保护 |
| 修订 | `source_input_coordinator.py` | `_dispatch`、`_preview`、`_check` | S03 编辑目标和恢复保护 |
| 修订 | `source_update_coordinator.py` | `failed`、`_dispatch`、`_check` | S03 编辑目标和恢复保护 |
| 修订 | `variant_coordinator.py` | `switch_variant`、`_finish_v2_variant_operation` | S03 编辑目标和恢复保护 |
| 新增 | `legacy_source_restore.py` | `LegacySourceRestore` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/ui/dialogue</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `consistency.py` | `synchronize_translation` | S03 编辑目标和恢复保护 |
| 修订 | `controller.py` | `apply` | S03 编辑目标和恢复保护 |
| 修订 | `editing.py` | `commit_drafts` | S03 编辑目标和恢复保护 |
| 修订 | `record_browser.py` | `present`、`_failed` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/ui/foundation/components</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `status_feedback.py` | `set_summary` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/guidance</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `state_machine.py` | `build_guidance_state` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>src/transbridge/ui/i18n</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `messages.pot` | 建项和帮助文案 | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/i18n/locales/zh-CN/LC_MESSAGES</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `transbridge.po` | 建项和帮助文案 | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/operations</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `coordinator.py` | `_failure`、`begin_retry`、`_begin` | S04、S09B 安全写出与发布结果 |
| 修订 | `execution_dialog.py` | `__init__` | S04、S09B 安全写出与发布结果 |
| 修订 | `execution_result.py` | `execution_receipt` | S04、S09B 安全写出与发布结果 |
| 修订 | `facade.py` | `__init__`、`can_retry_write`、`retry_write` | S04、S09B 安全写出与发布结果 |
| 修订 | `mappers.py` | `OperationPlanDraft` | S04、S09B 安全写出与发布结果 |
| 修订 | `plan_dialog.py` | `__init__`、`render_plan`、`render_preflight` | S04、S09B 安全写出与发布结果 |
| 修订 | `plan_presenter.py` | `preflight` | S04、S09B 安全写出与发布结果 |
| 修订 | `plan_view.py` | `OperationPlanViewState` | S04、S09B 安全写出与发布结果 |
| 修订 | `preflight_view.py` | `OperationObjectStatus`、`failed_refs` | S04、S09B 安全写出与发布结果 |
| 修订 | `production.py` | `write_encodings`、`fomod_checks`、`submit_fomod` | S04、S09B 安全写出与发布结果 |
| 修订 | `runtime_adapter.py` | `OperationRunContext`、`publish_commit_guard`、`OperationTaskRequest` | S04、S09B 安全写出与发布结果 |
| 修订 | `scheme_comparison_controller.py` | `open_comparison`、`failed`、`export_failed` | S05 术语范围、确认和反馈 |
| 修订 | `write_dialog.py` | `__init__`、`bind_write_actions`、`start_retry` | S04、S09B 安全写出与发布结果 |
| 修订 | `write_feature.py` | `checked_outputs`、`create_write`、`create_native_write` | S04、S09B 安全写出与发布结果 |
| 新增 | `write_actions.py` | `needs_result_view`、`add_write_actions`、`requires_overwrite` | S04、S09B 安全写出与发布结果 |
| 新增 | `write_retry.py` | `_identity`、`WriteScope`、`target_fingerprints` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>src/transbridge/ui/paratranz</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `config_dialog.py` | `_verify_and_save` | S07、S09A 远端操作和送达核对 |
| 修订 | `export_tab.py` | `_on_error`、`_trigger_export` | S07、S09A 远端操作和送达核对 |
| 修订 | `files_tab.py` | `load_files`、`_run_file_op`、`_upload_new` | S07、S09A 远端操作和送达核对 |
| 修订 | `history_pager.py` | `show_error` | S07、S09A 远端操作和送达核对 |
| 修订 | `issues_tab.py` | `__init__`、`_active`、`_account_changed` | S07、S09A 远端操作和送达核对 |
| 修订 | `mail_presentation.py` | `_user_name`、`mail_contacts`、`mail_row` | S07、S09A 远端操作和送达核对 |
| 修订 | `mails_dialog.py` | `MailsDialog`、`for_account`、`__init__` | S07、S09A 远端操作和送达核对 |
| 修订 | `members_tab.py` | `load_members`、`_add_member`、`_remove_member` | S07、S09A 远端操作和送达核对 |
| 修订 | `overview_tab.py` | `_on_error`、`_edit_project`、`_delete_project` | S07、S09A 远端操作和送达核对 |
| 修订 | `project_panel.py` | `_on_validated`、`_bind_selected_project`、`_create_project` | S07、S09A 远端操作和送达核对 |
| 修订 | `string_detail_dialog.py` | `_on_error`、`_load_page`、`release` | S07、S09A 远端操作和送达核对 |
| 修订 | `string_stage_actions.py` | `run` | S07、S09A 远端操作和送达核对 |
| 修订 | `strings_tab.py` | `_on_error`、`_run_write_op`、`execute` | S07、S09A 远端操作和送达核对 |
| 修订 | `terms_tab.py` | `load_terms`、`_add_term`、`_edit_term` | S07、S09A 远端操作和送达核对 |
| 修订 | `user_dialog.py` | `_init_ui`、`_load_full_user`、`_save_profile` | S07、S09A 远端操作和送达核对 |
| 新增 | `delivery_review.py` | `MessageAccount`、`DeliveryReview` | S07、S09A 远端操作和送达核对 |
| 新增 | `new_issue_dialog.py` | `NewIssueDialog` | S07、S09A 远端操作和送达核对 |

</details>

<details>
<summary>src/transbridge/ui/project_management_dialogs</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `snapshot_history.py` | `__init__`、`_queue_refresh`、`_clear_snapshots` | S03、S09B 工程归属和写入证据 |

</details>

<details>
<summary>src/transbridge/ui/settings</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `advanced_page.py` | `__init__`、`apply_to_draft` | S02、S11 桌面提示与入口复查 |
| 修订 | `center_layout.py` | `build_settings_center`、`_appearance_page`、`_add_page` | S02、S11 桌面提示与入口复查 |
| 修订 | `dictionary_import_dialog.py` | `_ImportInputError`、`_build_request`、`_start_import` | S02、S11 桌面提示与入口复查 |
| 修订 | `dictionary_page.py` | `__init__`、`showEvent`、`_build_ui` | S02、S11 桌面提示与入口复查 |
| 修订 | `page_common.py` | `spin_box` | S02、S11 桌面提示与入口复查 |
| 修订 | `task_results_page.py` | `__init__` | S01 状态、动作和技术详情 |
| 修订 | `text_encoding_page.py` | `__init__` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/shell</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `action_catalog.py` | `IntentId` | S02、S11 桌面提示与入口复查 |
| 修订 | `assistant_project_navigation.py` | `session_project_labels` | S08、S10 本地日志保护和保留 |
| 修订 | `command_palette.py` | `CommandActivation`、`activate` | S02、S11 桌面提示与入口复查 |
| 修订 | `command_palette_qt.py` | `__init__`、`open_palette`、`_render` | S02、S11 桌面提示与入口复查 |
| 修订 | `context_help_topics.py` | `build_default_help_topics` | S02、S11 桌面提示与入口复查 |
| 修订 | `dictionary_commands.py` | `_start`、`_result`、`_error` | S02、S11 桌面提示与入口复查 |
| 修订 | `file_desk_actions.py` | `_import`、`failed` | S02、S11 桌面提示与入口复查 |
| 修订 | `intent_composition.py` | `menu_callbacks`、`_register_handlers`、`_has_task_runtime` | S01 状态、动作和技术详情 |
| 修订 | `intent_router.py` | `availability` | S01 状态、动作和技术详情 |
| 修订 | `menu_builder.py` | `MenuCallbacks`、`build` | S02、S11 桌面提示与入口复查 |
| 修订 | `notification_view.py` | `_retry` | S01 状态、动作和技术详情 |
| 修订 | `project_creation_form.py` | `__init__`、`_refresh_back_icon`、`render` | S03 编辑目标和恢复保护 |
| 修订 | `project_save.py` | `request`、`saved`、`_launch` | S03 编辑目标和恢复保护 |
| 修订 | `save_recovery.py` | `_authority`、`_stamp`、`verified` | S03 编辑目标和恢复保护 |
| 修订 | `start_center.py` | `__init__`、`_build_draft_page` | S02、S11 桌面提示与入口复查 |
| 修订 | `start_center_controller.py` | `start`、`_open_recent_in_new_window`、`_source_selection_draft` | S02、S11 桌面提示与入口复查 |
| 修订 | `start_center_directory.py` | `progress_error_message`、`read_start_center_directory`、`_failed` | S02、S11 桌面提示与入口复查 |
| 修订 | `start_center_landing.py` | `_render_status` | S02、S11 桌面提示与入口复查 |
| 修订 | `start_page_actions.py` | `toggle_workspace_theme`、`toggle_theme` | S02、S11 桌面提示与入口复查 |
| 修订 | `task_close.py` | `TaskDrainFailed`、`TaskDrainTimeout`、`_CloseAttempt` | S01 状态、动作和技术详情 |
| 修订 | `task_navigation.py` | `resolve`、`prepare_retry`、`_intent` | S01 状态、动作和技术详情 |
| 修订 | `tool_windows.py` | `failed`、`show_ui_settings`、`show_user` | S02、S11 桌面提示与入口复查 |
| 修订 | `update_controller.py` | `_show_previous_install_error`、`_on_check_error`、`_on_download_error` | S02、S11 桌面提示与入口复查 |
| 修订 | `update_handoff.py` | `_handoff_script` | S02、S11 桌面提示与入口复查 |
| 新增 | `log_folder.py` | `open_log_folder`、`_warning` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>src/transbridge/ui/shell/file_desk_controller</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `controller.py` | `_toggle_theme` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/shell/task_center</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `controller.py` | `__init__`、`start`、`refresh_catalogs` | S01 状态、动作和技术详情 |
| 修订 | `panel.py` | `_state_label`、`_activity_label`、`__init__` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>src/transbridge/ui/shell/window_lifecycle</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `lifecycle.py` | `_ready_to_dispose`、`_start_recovery`、`finished` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/ui/tools</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `dictionary_lookup.py` | `__init__`、`_context_changed`、`refresh_scope` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/tools/ai_translator</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `_llm_log_viewer.py` | `_loaded`、`_read_failed`、`_show_read_failure` | S08 调用记录及离线找回 |
| 修订 | `_polish_preview_dialog.py` | `_init_ui`、`_failed` | S06 翻译进度、合并和恢复 |
| 修订 | `_report_history_dialog.py` | `_populate`、`_on_double_click`、`_open_report` | S06 翻译进度、合并和恢复 |
| 修订 | `custom_profile_view.py` | `build_custom_profile_view`、`render_profile_error` | S06 翻译进度、合并和恢复 |
| 修订 | `embedding_download_worker.py` | `run` | S06 翻译进度、合并和恢复 |
| 修订 | `embedding_model_controller.py` | `manage_models` | S06 翻译进度、合并和恢复 |
| 修订 | `embedding_model_dialog.py` | `refresh_models`、`_path_matches_selected`、`_on_download_progress` | S06 翻译进度、合并和恢复 |
| 修订 | `llm_log_reader.py` | `LogSnapshot`、`read_log_snapshot`、`_read_snapshot` | S08 调用记录及离线找回 |
| 修订 | `project_terminology_controller.py` | `run`、`refresh` | S05 术语范围、确认和反馈 |
| 修订 | `scope_presenter.py` | `estimate` | S06 翻译进度、合并和恢复 |
| 修订 | `source_execution.py` | `execute`、`_activity`、`_translate` | S06 翻译进度、合并和恢复 |
| 修订 | `source_reference_review.py` | `review_source_references` | S06 翻译进度、合并和恢复 |
| 修订 | `task_activity.py` | `concise_event` | S06 翻译进度、合并和恢复 |
| 修订 | `task_adapter.py` | `require_active`、`commit_mutation` | S06 翻译进度、合并和恢复 |
| 修订 | `task_completion.py` | `failed`、`save`、`TaskCompletion` | S06 翻译进度、合并和恢复 |
| 修订 | `task_history_dialog.py` | `refresh`、`loaded`、`read` | S06 翻译进度、合并和恢复 |
| 修订 | `task_launch.py` | `start`、`_capture`、`_captured` | S06 翻译进度、合并和恢复 |
| 修订 | `task_merge_dialog.py` | `__init__`、`_refresh`、`_refresh_rows` | S06 翻译进度、合并和恢复 |
| 修订 | `task_merge_review.py` | `TaskMergeReview`、`can_resolve`、`refresh` | S06 翻译进度、合并和恢复 |
| 修订 | `task_name_preparation.py` | `_prepare_source` | S06 翻译进度、合并和恢复 |
| 修订 | `task_outcome_dialog.py` | `__init__` | S06 翻译进度、合并和恢复 |
| 修订 | `task_progress.py` | `__init__`、`_refresh`、`_refresh_source_progress` | S06 翻译进度、合并和恢复 |
| 修订 | `task_progress_presentation.py` | `reset`、`project_names`、`finish` | S06 翻译进度、合并和恢复 |
| 修订 | `task_record_persistence.py` | `save` | S06 翻译进度、合并和恢复 |
| 修订 | `task_record_writer.py` | `write`、`_start`、`save` | S06 翻译进度、合并和恢复 |
| 修订 | `task_recovery_binding.py` | `configure_recovery`、`open_recovery`、`__init__` | S06 翻译进度、合并和恢复 |
| 修订 | `task_recovery_prompt.py` | `_failed` | S06 翻译进度、合并和恢复 |
| 修订 | `task_registry.py` | `failed`、`_retire_terminal_owner`、`record_errors` | S06 翻译进度、合并和恢复 |
| 修订 | `task_result_dialog.py` | `__init__`、`_populate`、`_projected` | S06 翻译进度、合并和恢复 |
| 修订 | `task_result_flow.py` | `ApplicationFailure`、`_apply_prepared`、`_commit_prepared` | S06 翻译进度、合并和恢复 |
| 修订 | `task_run.py` | `__init__`、`can_retry`、`can_apply_success` | S06 翻译进度、合并和恢复 |
| 修订 | `task_session.py` | `_initialize`、`can_save`、`_application_keys` | S06 翻译进度、合并和恢复 |
| 修订 | `task_session_merge.py` | `operation`、`accept_result`、`apply_result` | S06 翻译进度、合并和恢复 |
| 修订 | `task_source_selection.py` | `require_recoverable_task`、`recover_task_sources` | S06 翻译进度、合并和恢复 |
| 修订 | `task_term_closure.py` | `fail_task_term_closure`、`_close_source` | S05 术语范围、确认和反馈 |
| 修订 | `workflow_log_store.py` | `__init__`、`reserve_call`、`write_chunk` | S08 调用记录及离线找回 |
| 修订 | `workflow_log_writer.py` | `__init__`、`WorkflowLogWriter`、`written_files` | S08 调用记录及离线找回 |
| 修订 | `workflow_logging_client.py` | `__init__`、`chat`、`chat_prepared` | S08 调用记录及离线找回 |
| 新增 | `task_merge_record.py` | `PendingMergeRecord`、`_failure_message`、`finish_merge_record` | S06 翻译进度、合并和恢复 |
| 新增 | `workflow_outcomes.py` | `_translations`、`_polish`、`log_translations` | S06 翻译进度、合并和恢复 |

</details>

<details>
<summary>src/transbridge/ui/tools/history_search</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `history_view.py` | `_reject_probe`、`refresh_index`、`_check_refresh` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>src/transbridge/ui/tools/terminology</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `async_row_filter.py` | `_search`、`_error` | S05 术语范围、确认和反馈 |
| 修订 | `conflict_review_controller.py` | `_failed` | S05 术语范围、确认和反馈 |
| 修订 | `conflict_review_dialog.py` | `save_failed` | S05 术语范围、确认和反馈 |
| 修订 | `conflict_review_pane.py` | `__init__`、`set_details`、`set_loading` | S05 术语范围、确认和反馈 |
| 修订 | `draft_interactions.py` | `_edit_ready`、`_batch_ready` | S05 术语范围、确认和反馈 |
| 修订 | `draft_write_queue.py` | `draft_failure_message`、`__init__`、`submit` | S05 术语范围、确认和反馈 |
| 修订 | `export_controller.py` | `_ExportUnavailable`、`__init__`、`start` | S05 术语范围、确认和反馈 |
| 修订 | `extraction_cache_actions.py` | `_failed` | S05 术语范围、确认和反馈 |
| 修订 | `preflight_presentation.py` | `preflight_failed` | S05 术语范围、确认和反馈 |
| 修订 | `presenter.py` | `_capture_preflight`、`page_loader`、`_commands` | S05 术语范围、确认和反馈 |
| 修订 | `save_close.py` | `allow_close`、`_drained` | S05 术语范围、确认和反馈 |
| 修订 | `schemes_controller.py` | `create_from_source`、`create_from_paratranz`、`_confirm_import` | S05 术语范围、确认和反馈 |
| 修订 | `source_context_loader.py` | `_failed` | S05 术语范围、确认和反馈 |
| 修订 | `sync_copy.py` | `target_text`、`confirmation_copy`、`impact_text` | S05 术语范围、确认和反馈 |
| 修订 | `sync_details.py` | `__init__`、`_render`、`SyncDetailsTable` | S05 术语范围、确认和反馈 |
| 修订 | `sync_presenter.py` | `TerminologySyncViewState`、`can_review`、`can_execute` | S05 术语范围、确认和反馈 |
| 修订 | `sync_view.py` | `__init__`、`render_sync`、`_plan` | S05 术语范围、确认和反馈 |
| 修订 | `term_edit_dialog.py` | `save_failed` | S05 术语范围、确认和反馈 |
| 修订 | `view_models.py` | `business_diagnostic`、`_business_notice` | S05 术语范围、确认和反馈 |
| 修订 | `workbench_window.py` | `__init__`、`_preflight_failed`、`_show_command_error` | S05 术语范围、确认和反馈 |
| 修订 | `workflow_controller.py` | `__init__`、`build_completed` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>src/transbridge/ui/tools/terminology_profiles</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `import_preview_model.py` | 模块声明与用例参数 | S05 术语范围、确认和反馈 |
| 修订 | `manager_dialog.py` | `__init__`、`_reload_profiles`、`select_profile` | S05 术语范围、确认和反馈 |
| 修订 | `source_import_controller.py` | `run`、`_complete_import` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>src/transbridge/ui/workbench</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `_project_bar.py` | `_on_project_menu` | S03 编辑目标和恢复保护 |
| 修订 | `inline_edit.py` | `__init__`、`_commit`、`_retain` | S03 编辑目标和恢复保护 |
| 修订 | `project_paging.py` | `_load_resident`、`finished`、`_request_statistics` | S03 编辑目标和恢复保护 |
| 修订 | `terminology_alignment.py` | `__init__`、`_launch`、`render` | S05 术语范围、确认和反馈 |
| 修订 | `terminology_preview.py` | `message`、`capture_projector`、`_discard_stale` | S05 术语范围、确认和反馈 |
| 修订 | `terminology_profile_controller.py` | `write_error`、`_loaded_identity`、`capture_write_projection` | S05 术语范围、确认和反馈 |
| 修订 | `translation_reset.py` | `__init__`、`_states`、`run` | S03 编辑目标和恢复保护 |
| 修订 | `translation_stage_action.py` | `__init__`、`TranslationStageAction`、`_entries_unchanged` | S03 编辑目标和恢复保护 |
| 新增 | `entry_state_commit.py` | `_failure_reason`、`EntryStateCommit` | S03 编辑目标和恢复保护 |

</details>

<details>
<summary>src/transbridge/ui/workbench/cards</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `write_card.py` | `_begin_planned` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>tests/application</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `test_local_log_retention.py` | `_group`、`_size`、`test_expiry_then_quota_use_end_time_globally_and_protect_latest_complete_task` | S08、S10 本地日志保护和保留 |
| 新增 | `test_local_logs.py` | `logs`、`test_restore_protocol_inputs_after_mutation_and_cross_call_dedup`、`test_secrets_and_unsafe_transport_fields_are_not_persisted` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>tests/application/sessions</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_gui_session_scope.py` | `test_ownerless_history_is_rejected_without_writes`、`test_ownerless_preview_rejects_bound_records_too` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>tests/application/terminology_sync</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_service.py` | `activate_mapping`、`ReplacementContext`、`preflight` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>tests/application/translation</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_proofread_log_recovery.py` | `test_truncated_last_event_keeps_prior_complete_calls_available` | S08 调用记录及离线找回 |

</details>

<details>
<summary>tests/bootstrap</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_desktop_investigations.py` | `test_desktop_defaults_share_tasks_and_withdraw_project_before_delete`、`test_configured_desktop_never_reads_retired_agent_directory`、`checked` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>tests/config</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_storage_location.py` | `test_unreadable_storage_record_explains_action_without_raw_error` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>tests/contracts/paratranz</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_project_download_use_case.py` | `test_local_record_links_original_selection_to_actual_merge_and_preserves_unchanged`、`test_local_conflict_logs_the_new_current_translation_only_at_publication` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_sync_diagnostics_logging.py` | `test_local_group_links_resolved_choice_and_every_equivalent_candidate`、`test_known_credential_is_protected_before_technical_preview_is_cut_and_in_business_log` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>tests/contracts/tasks</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_activity_history_recovery.py` | `test_history_preserves_partial_outcome_but_not_payload_or_live_title` | S01 状态、动作和技术详情 |
| 修订 | `test_operation_task_adapter.py` | `partial`、`test_partial_result_retry_uses_failed_subset_fresh_preflight_and_new_run` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>tests/infra</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_anthropic_tool_calling.py` | `test_log_preserves_converted_parameters_and_excludes_thinking_and_write_only_fields` | S08 调用记录及离线找回 |
| 修订 | `test_openai_tool_calling.py` | `test_local_log_replays_each_sdk_attempt_and_preserves_interrupted_tool_json`、`test_ten_rounds_replay_only_retained_messages_and_tool_versions` | S08 调用记录及离线找回 |

</details>

<details>
<summary>tests/integration/bootstrap</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `test_terminology_sync_inputs.py` | `wired`、`test_missing_source_unavailable_storage_and_missing_permission_cannot_offer_association`、`test_changed_binding_between_review_and_local_storage_cannot_be_activated` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>tests/integration/gui</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_project_paged_workbench.py` | `test_import_handles_a_save_before_its_workbench_projection_arrives` | S03 编辑目标和恢复保护 |
| 修订 | `test_ui_foundation_startup.py` | `test_gui_entrypoint_creates_foundation_before_window_and_closes_it_before_runtime`、`test_gui_entrypoint_keeps_business_window_available_when_foundation_startup_fails` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>tests/paratranz</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_openapi_070_contract.py` | `test_mail_errors_exclude_all_remote_echoes`、`test_unconfirmed_writes_do_not_replay_after_failure_or_redirect`、`test_accepted_for_processing_is_not_confirmation_of_delivery` | S07、S09A 远端操作和送达核对 |
| 新增 | `transfer_logs.py` | `capture_transfer`、`read_transfer`、`detail_rows` | S09A 同步证据及确认结果 |

</details>

<details>
<summary>tests/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 新增 | `test_assistant_local_logs.py` | `logs`、`_read`、`test_secret_schema_preserves_business_keys_and_undeclared_attempts` | S08、S10 本地日志保护和保留 |

</details>

<details>
<summary>tests/ui</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_accessibility_contracts.py` | `test_task_center_escape_never_stops_task_and_stop_description_names_object_and_recovery`、`test_safe_drop_review_enter_confirms_candidate_and_escape_dismisses_without_confirmation` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_background_gui_operations.py` | `test_authoritative_hydration_failure_is_visible_and_keeps_existing_slots` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_command_palette_help.py` | `test_disappeared_dynamic_result_cannot_activate_from_an_old_snapshot`、`test_qt_palette_refreshes_stale_selection_without_redirecting_an_old_click`、`candidate` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_desktop_task_navigation.py` | `test_terminal_result_routes_from_task_center_through_real_action_and_receipt`、`test_identical_background_failures_keep_distinct_diagnostics_and_only_one_catalog_refresh`、`test_stale_result_updates_actions_once_and_only_in_task_center` | S01 状态、动作和技术详情 |
| 修订 | `test_dialogue_consistency.py` | `test_missing_authoritative_snapshot_cannot_commit` | S03 编辑目标和恢复保护 |
| 修订 | `test_dialogue_draft_focus.py` | `test_apply_error_keeps_focus_and_full_text_without_exposing_exception`、`fail` | S03 编辑目标和恢复保护 |
| 修订 | `test_dictionary_commands.py` | `test_desktop_command_failure_and_worker_error_show_warning_dialog` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_dictionary_settings_page.py` | `test_dictionary_error_is_shown_inline_only_when_settings_page_is_visible`、`delayed_failure` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_file_desk_actions.py` | `test_import_notice_scope_and_reset_on_new_action`、`run_migration`、`test_export_check_failure_only_notifies_the_original_file` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_file_desk_integration.py` | 模块声明与用例参数 | S02、S11 桌面提示与入口复查 |
| 修订 | `test_help_and_about.py` | `test_log_folder_opens_only_the_local_root_and_never_overwrites_a_guide`、`test_log_folder_failure_shows_one_selectable_path_and_esc_closes` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_inline_edit_recovery.py` | `test_commit_exception_keeps_input_and_diagnostic`、`test_unreadable_entry_still_keeps_a_copyable_draft`、`test_failed_edit_cannot_retry_during_recovery_and_stays_copyable` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_intent_router.py` | `test_router_reports_unregistered_and_closed_actions`、`test_desktop_composition_registers_every_catalog_action` | S01 状态、动作和技术详情 |
| 修订 | `test_legacy_migration_safety.py` | `test_stale_xml_draft_never_overwrites_current_state`、`test_failed_second_xml_source_does_not_publish_first_source`、`test_rejected_xml_commit_leaves_projection_and_paths_unchanged` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_logging_setup.py` | `isolated_logging`、`_log_text`、`test_file_logging_retains_credential_protection` | S08、S10 本地日志保护和保留 |
| 修订 | `test_main_window_shell.py` | `test_foreground_failure_releases_workbench_without_exposing_exceptions`、`start`、`_callbacks` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_notification_recovery.py` | `test_recovery_exception_preserves_original_context_and_logs_diagnostics_only`、`fail` | S01 状态、动作和技术详情 |
| 修订 | `test_open_file_workflow.py` | `test_open_file_uses_source_filename_with_custom_display_name` | S06 翻译进度、合并和恢复 |
| 修订 | `test_paratranz_auth_notice.py` | `test_current_401_shows_one_user_initiated_login_action_and_ignores_late_results`、`test_service_errors_keep_local_type_and_message_without_requesting_login`、`test_export_denied_metadata_keeps_local_permission_error_and_refresh` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_paratranz_discussion_mail_pagination.py` | `test_disconnect_after_post_never_replays_or_infers_success_from_body`、`test_late_send_on_previous_account_cannot_clear_draft_or_fetch_as_new_account`、`test_unconfirmed_draft_visible_only_for_original_account` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_paratranz_management_context.py` | `test_current_term_history_retries_after_error_and_displays_once` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_paratranz_project_binding_validation.py` | `test_binding_failure_keeps_internal_diagnostics_out_of_dialog`、`failed` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_paratranz_query_context.py` | `answer`、`test_pending_and_failed_query_clears_old_rows_and_can_retry` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_paratranz_secondary_state.py` | `_Context`、`_Worker`、`test_mail_failure_retains_draft_and_retry_uses_original_recipient` | S07、S09A 远端操作和送达核对 |
| 修订 | `test_parse_migrations.py` | `test_wrong_xml_format_is_reported_instead_of_registering_completed_migration` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_project_creation_file_workflow.py` | `test_form_creates_and_installs_real_source_once`、`test_plugin_named_xml_is_rejected_by_the_real_preparer` | S06 翻译进度、合并和恢复 |
| 修订 | `test_project_creation_form.py` | `test_back_arrow_tracks_palette_changes_while_creation_form_is_hidden`、`test_appending_a_different_file_does_not_force_picker_format_on_existing_sources`、`test_ordinary_source_picker_rejects_non_plugin_without_changing_draft` | S03 编辑目标和恢复保护 |
| 修订 | `test_project_creation_reuse.py` | `test_reusing_active_plugin_opens_draft_and_creates_independent_project` | S03 编辑目标和恢复保护 |
| 修订 | `test_project_editing_boundary.py` | `test_entry_actions_keep_selection_and_draft_without_retry`、`reject` | S03 编辑目标和恢复保护 |
| 修订 | `test_project_management_dialogs.py` | `test_history_discards_old_result_and_reloads_original_version_once`、`test_history_returns_to_original_version_with_scroll_and_only_a_valid_selection`、`test_history_read_failure_and_busy_rejection_allow_a_retry` | S03、S09B 工程归属和写入证据 |
| 修订 | `test_project_management_integration.py` | `test_history_list_creates_restores_and_deletes_real_snapshots` | S03 编辑目标和恢复保护 |
| 修订 | `test_project_open_guards.py` | `test_legacy_restore_only_reloads_missing_view_once`、`test_project_failure_shows_one_actionable_message`、`launch` | S03 编辑目标和恢复保护 |
| 修订 | `test_project_open_operation.py` | `test_late_install_cannot_disable_a_newer_valid_workbench`、`test_late_callback_can_repair_a_newer_empty_failed_view_without_replaying_open`、`test_paged_install_reloads_once_without_reactivating` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_project_recovery.py` | `test_recovery_table_is_read_only_and_copies_exact_saved_state` | S03 编辑目标和恢复保护 |
| 修订 | `test_record_fields_view.py` | `test_record_browser_failure_keeps_selected_entry_and_offers_retry` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_runtime_task_shutdown.py` | `test_unfinished_or_failed_rollback_keeps_window_and_projection_open` | S01 状态、动作和技术详情 |
| 修订 | `test_safe_drop_router.py` | `test_ambiguous_json_requires_explicit_format_choice`、`test_probe_budget_rejects_large_file_before_reading_it`、`test_large_unknown_plugin_offers_file_picker_after_reading_prefix` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_save_completion_state.py` | `test_failed_automatic_save_remains_retryable_and_retry_completes`、`test_late_save_failure_does_not_pollute_new_version`、`fail` | S03 编辑目标和恢复保护 |
| 修订 | `test_save_recovery.py` | `reject`、`test_recovery_error_keeps_dirty_data_and_window_open`、`test_save_worker_start_failure_preserves_dirty_and_completes_callback` | S03 编辑目标和恢复保护 |
| 修订 | `test_settings_component_presentation.py` | `test_settings_editors_and_environment_credentials_keep_their_roles` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_settings_keyboard_navigation.py` | `test_missing_optional_pages_do_not_leave_empty_sections_or_broken_links` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_source_input_batch_coordinator.py` | `test_available_supplement_hands_committed_view_to_recovery` | S03 编辑目标和恢复保护 |
| 修订 | `test_source_update.py` | `test_failed_prepare_surfaces_diagnostic_and_does_not_commit` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_start_center_guided_project.py` | `test_returning_to_landing_keeps_restore_error_until_another_project_opens`、`test_start_center_controller_reports_new_window_launch_failure`、`test_creation_capability_remains_disabled_after_landing_rerender` | S03 编辑目标和恢复保护 |
| 修订 | `test_start_center_multi_plugin.py` | `test_failed_creation_closes_progress_and_allows_retry` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_start_center_primary_contrast.py` | `test_start_page_theme_button_switches_and_persists_both_schemes`、`display` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_step2_incremental_rendering.py` | `test_translation_edit_survives_synchronous_table_rebuild`、`test_translation_projection_update_does_not_restart_full_render` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_string_detail_navigation.py` | `test_real_http_error_restores_paging_without_external_service`、`list_strings` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_structured_migration_import.py` | `test_failed_real_v2_json_migration_leaves_variant_and_slot_unchanged` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_task_center.py` | `test_task_center_tracks_runtime_events_and_only_enables_real_actions`、`test_same_named_agent_jobs_control_only_selected_run_and_keep_live_names_private`、`test_task_center_renders_and_routes_only_catalog_available_actions` | S01 状态、动作和技术详情 |
| 修订 | `test_task_result_settings.py` | `test_failed_preference_save_keeps_dialog_and_draft` | S06 翻译进度、合并和恢复 |
| 修订 | `test_translation_reset.py` | `test_authoritative_stage_batch_failure_is_atomic`、`test_authoritative_failure_keeps_visible_and_stored_translations` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_update_controller.py` | `test_failed_handoff_is_reported_on_next_start`、`test_update_failures_keep_raw_service_details_out_of_dialogs`、`test_handoff_failure_is_visible_and_saved` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_update_download_flow.py` | `test_known_release_opens_one_window_and_retains_notes_while_downloading` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_update_handoff_execution.py` | `test_install_and_restart_control_flow` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_v2_project_transfer.py` | `host_for`、`test_legacy_package_refusal_preserves_active_project_and_original_bytes`、`test_main_window_startup_package_intent_does_not_restore_last_project` | S03 编辑目标和恢复保护 |
| 修订 | `test_workbench_translation_import.py` | `test_import_dialog_rejects_target_changed_before_submit`、`test_import_dialog_does_not_apply_old_source_to_another_variant` | S03 编辑目标和恢复保护 |
| 新增 | `test_project_export_records.py` | `records`、`test_blocked_export_stops_before_render`、`test_replacement_is_distinct_from_durability` | S03、S09B 工程归属和写入证据 |
| 新增 | `test_project_import_records.py` | `test_creation_records_original_and_persisted_translation_without_copying_xml`、`test_import_matches_source_and_changed_values`、`test_partial_open_lists_only_registered_sources` | S03、S09B 工程归属和写入证据 |

</details>

<details>
<summary>tests/ui/foundation</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_locale_service.py` | `test_source_template_covers_menu_catalog_and_critical_settings_msgids`、`test_creation_labels_and_theme_feedback_use_source_fallback` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>tests/ui/guidance</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_state_matrix.py` | `test_guidance_matrix_has_one_stable_primary_and_recovery`、`test_failure_without_retry_evidence_never_invents_retry` | S01 状态、动作和技术详情 |

</details>

<details>
<summary>tests/ui/operations</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_batch_output_conflicts.py` | `_assert_blocked_without_publication` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_execution_result_ui.py` | `test_partial_publication_never_claims_the_file_is_complete`、`test_batch_result_preserves_recovery_without_recommending_full_replay`、`test_diagnostics_are_opt_in_and_business_paths_are_unchanged` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_file_upload_production.py` | `test_local_detail_tracks_exact_translation_parts_confirmed_before_failure`、`test_parallel_writes_retain_each_request_and_unexpected_successful_response_identity`、`test_unusable_log_path_neither_replays_upload_nor_changes_receipt` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_fomod_execution_feedback.py` | `test_cancelling_confirmation_restores_not_started`、`test_changed_output_cannot_use_earlier_confirmation`、`test_parent_and_plan_show_the_same_terminal_result` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_operation_plan_coordinator_async.py` | `test_unexpected_check_failure_keeps_internal_details_out_of_window`、`worker_factory`、`fail` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_plugin_transfer_ui.py` | `test_transfer_preflight_is_deferred_and_submit_reuses_frozen_check` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_production_facade.py` | `test_encoding_failure_explains_how_to_retry_without_exposing_raw_exception`、`fail` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_scheme_comparison.py` | `test_compare_errors_remain_in_the_current_step`、`fail`、`test_compare_from_export_without_output_directory_then_save_workbook` | S05 术语范围、确认和反馈 |
| 修订 | `test_strict_write_routes.py` | `test_legacy_card_refuses_missing_publication_context_without_running_writers`、`test_card_reports_failed_export_setup_without_exception_text`、`fail` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_target_plugin_workflow.py` | `test_selected_esp_uses_background_preview_and_preserves_project` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_write_execution_feedback.py` | `test_write_reports_terminal_result_with_real_runtime` | S04、S09B 安全写出与发布结果 |
| 修订 | `test_write_window_layout.py` | `test_write_geometry_stays_stable_through_overwrite_and_execution` | S04、S09B 安全写出与发布结果 |
| 新增 | `test_write_failed_subset.py` | `_wait_until`、`desktop`、`_intercept` | S04、S09B 安全写出与发布结果 |

</details>

<details>
<summary>tests/ui/tools</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_ai_background_read_projections.py` | `test_read_failure_is_visible_and_explicit_refresh_recovers` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_history_result_interactions.py` | `test_long_result_metadata_and_source_fit_narrow_window_across_themes`、`test_result_empty_and_filtered_states_explain_next_action_and_clear_search`、`test_result_failure_hides_internal_identifiers_and_errors` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_project_name_preparation.py` | `test_name_preparation_keeps_logs_in_its_task_run_directory` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_project_terminology.py` | `test_empty_unpublished_and_failed_states_are_distinct`、`test_missing_project_or_service_does_not_claim_terms_are_loaded` | S05 术语范围、确认和反馈 |
| 修订 | `test_ai_reference_review_stage.py` | `test_unchanged_translation_pending_review_commits_stage_and_exports_mark` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_result_background.py` | `test_version_change_after_commit_keeps_applied_evidence_and_reports_error`、`test_missing_merge_receipt_cannot_mark_requested_results_applied`、`missing` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_result_lifecycle.py` | `test_manual_merge_retries_recording_without_replaying_the_confirmation`、`test_review_close_waits_for_pending_confirmation_and_reopens_with_restore_evidence`、`test_partial_review_retries_only_the_original_record` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_secondary_dialog_safety.py` | `test_failed_report_delete_preserves_row_for_retry_and_reports_cause`、`test_report_open_failure_hides_technical_details_and_missing_file_refreshes`、`test_partial_report_failure_keeps_only_failed_selection` | S08 调用记录及离线找回 |
| 修订 | `test_ai_task_action_flow.py` | `test_running_actions_logs_pause_and_cancel_follow_worker_lifecycle`、`test_save_failure_prioritizes_save_without_rerunning_or_reapplying`、`test_preparation_failure_explains_new_task_path_and_close_is_not_cancel` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_activity.py` | `test_activity_kind_is_independent_of_language_icons_and_batch_prefixes`、`test_legacy_messages_have_no_authority_over_event_kind_or_batch`、`test_source_activity_retains_protected_detail_only_in_workflow_log` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_async_apply.py` | `test_lost_receipt_after_project_mutation_blocks_second_merge`、`test_post_merge_evidence_failure_keeps_receipt_and_does_not_repeat_merge`、`without_receipt` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_history_ui.py` | `test_task_center_missing_history_does_not_open_another_tasks_result`、`test_refresh_does_not_replace_removed_selection_even_after_timer_ticks`、`test_export_keeps_running_after_window_close_and_can_retry_failure` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_launch_background.py` | `test_completed_recovery_releases_launch_if_window_refresh_fails`、`test_continue_recovery_keeps_real_window_alive_until_async_launch_finishes`、`test_version_change_during_preparation_blocks_late_publication` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_progress_layout.py` | `_project_progress`、`test_legacy_rows_and_terminal_results_replace_stale_source_progress` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_session.py` | `test_save_current_project_does_not_mark_replaced_ai_result_durable` | S06 翻译进度、合并和恢复 |
| 修订 | `test_ai_task_term_closure.py` | `test_review_exception_after_partial_draft_commit_rolls_back_and_marks_pending`、`test_lookup_failure_is_pending_review_without_failing_existing_translation`、`test_global_closure_failure_invalidates_ready_translation_and_polish_candidates` | S05 术语范围、确认和反馈 |
| 修订 | `test_custom_profile_presenter.py` | `test_invalid_internal_profile_file_keeps_builtin_window_modes_available` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_embedding_model_dialog.py` | `test_model_list_and_download_errors_are_inline_without_exception_details`、`fail` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_embedding_retrieval_config.py` | `test_model_manager_reports_an_invalid_catalog_without_opening_dialog` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_full_task_recovery_ui.py` | `test_damaged_result_isolated_and_explained_in_history` | S01 状态、动作和技术详情 |
| 修订 | `test_history_search_interactions.py` | `test_changed_or_failed_query_cannot_copy_old_rows_and_retry_restores_selection` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_live_llm_logs.py` | `test_viewer_does_not_expand_a_large_request_archive_on_every_refresh` | S08 调用记录及离线找回 |
| 修订 | `test_llm_log_popup.py` | `test_read_failure_hides_exception_and_does_not_show_another_files_content`、`fail` | S08 调用记录及离线找回 |
| 修订 | `test_narrow_terminology_surfaces.py` | `test_history_narrow_search_and_long_scope_keep_query_copy_flow` | S05 术语范围、确认和反馈 |
| 修订 | `test_polish_preview_dialog.py` | `test_preview_failure_preserves_choices_and_keeps_actions_disabled`、`fail` | S06 翻译进度、合并和恢复 |
| 修订 | `test_recovery_lazy_loading.py` | `test_selected_result_failure_preserves_other_summaries_and_reports_error` | S02、S11 桌面提示与入口复查 |
| 修订 | `test_task_recovery_discovery.py` | `test_direct_resume_rejects_bad_config_without_starting` | S01 状态、动作和技术详情 |
| 修订 | `test_task_review_background_reads.py` | `test_changes_while_reading_do_not_publish_stale_current_values`、`test_continuous_edits_stop_after_one_automatic_read`、`test_auto_read_preserves_latest_user_selection_only_for_same_task_and_version` | S01 状态、动作和技术详情 |
| 修订 | `test_terminology_profile_edit_protection.py` | `editor`、`test_duplicate_rename_keeps_editor_and_reports_only_in_place`、`test_failed_list_read_keeps_previous_selection_and_input` | S05 术语范围、确认和反馈 |
| 修订 | `test_terminology_source_import_controller.py` | `test_read_task_returns_success_and_actionable_failure_through_signals` | S05 术语范围、确认和反馈 |
| 修订 | `test_terminology_source_import_dialog.py` | `test_ambiguous_import_explains_the_applicable_range_and_keeps_plugin_names` | S05 术语范围、确认和反馈 |
| 修订 | `test_unified_task_progress.py` | `test_preview_and_save_exceptions_are_visible_without_escaping_qt_slot`、`test_history_write_failure_can_retry_without_rerunning_or_unapplying`、`test_save_failure_offers_retry_without_losing_applied_result` | S01 状态、动作和技术详情 |
| 修订 | `test_unified_task_runtime.py` | `test_session_construction_failure_releases_controller_and_keeps_window_open`、`test_project_directory_lookup_failure_keeps_configuration_and_releases_run`、`test_activity_construction_failure_releases_run_guard` | S01 状态、动作和技术详情 |
| 修订 | `test_workflow_log_lifecycle.py` | `test_parallel_clients_share_call_sequence_and_redact_cross_client_echo`、`test_foreign_file_in_managed_group_is_not_overwritten_or_claimed` | S08 调用记录及离线找回 |
| 修订 | `test_workflow_logging_client.py` | `test_provider_error_records_diagnostics_and_redacts_credentials`、`test_concurrent_providers_replay_real_parameters_and_salvage_from_group`、`test_workflow_stream_interruption_records_complete_fragments_without_exposing_split_key` | S08 调用记录及离线找回 |

</details>

<details>
<summary>tests/ui/tools/smart_assistant</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_session_management_actions.py` | `test_delete_menu_warns_when_logs_cannot_be_removed_without_restoring_session`、`test_delete_menu_displays_failure_and_keeps_session_selectable` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>tests/ui/tools/terminology</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_async_row_filter.py` | `test_background_index_failure_is_visible_and_retains_original_error`、`test_small_query_failure_stops_progress_and_recovers_on_reload`、`fail` | S05 术语范围、确认和反馈 |
| 修订 | `test_browsing_failures.py` | `test_profile_switch_invalidates_old_page_even_when_asset_refresh_fails` | S05 术语范围、确认和反馈 |
| 修订 | `test_conflict_evidence_panel.py` | `test_failed_detail_read_is_visible_and_refresh_retries` | S05 术语范围、确认和反馈 |
| 修订 | `test_conflict_review_controller.py` | `test_failed_read_stops_loading_and_allows_reselection`、`fail`、`test_failed_exclude_stays_on_same_term_and_can_retry` | S05 术语范围、确认和反馈 |
| 修订 | `test_conflict_review_save_lifecycle.py` | `test_failed_conflict_write_preserves_choice_for_retry_until_success`、`test_context_switch_keeps_review_inputs_and_parent_close_respects_discard` | S05 术语范围、确认和反馈 |
| 修订 | `test_context_save_switching.py` | `test_context_switch_drains_original_writes_and_opens_a_fresh_window` | S05 术语范围、确认和反馈 |
| 修订 | `test_draft_interactions.py` | `test_stale_draft_selection_refreshes_once_without_opening_or_writing_another_term` | S05 术语范围、确认和反馈 |
| 修订 | `test_exports.py` | `test_export_failure_is_visible_without_success_message`、`test_write_failure_keeps_destination_without_technical_information`、`fail` | S05 术语范围、确认和反馈 |
| 修订 | `test_extraction_cache_actions.py` | `test_cleanup_busy_guard_failure_retry_and_empty_result` | S05 术语范围、确认和反馈 |
| 修订 | `test_operation_feedback.py` | `test_command_failure_is_visible_on_the_current_terms_page`、`test_command_and_task_errors_keep_diagnostics_out_of_normal_feedback` | S05 术语范围、确认和反馈 |
| 修订 | `test_preflight_context.py` | `test_failed_checks_distinguish_zero_sources_from_unknown_count`、`test_preflight_exception_is_only_in_details` | S05 术语范围、确认和反馈 |
| 修订 | `test_presenter.py` | `test_unavailable_terminology_operations_describe_the_affected_action`、`test_terminology_error_is_not_misclassified_by_log_substring` | S05 术语范围、确认和反馈 |
| 修订 | `test_save_close.py` | `test_failed_save_cancels_automatic_close_and_keeps_original_reason`、`test_discard_cannot_hide_a_write_failure_while_confirmation_is_open`、`choose` | S05 术语范围、确认和反馈 |
| 修订 | `test_schemes_view.py` | `test_invalid_target_diagnostics_never_appear_in_import_tooltip_or_warning`、`failed`、`test_async_read_error_restores_both_import_entries` | S05 术语范围、确认和反馈 |
| 修订 | `test_source_context_loader.py` | `test_read_failure_hides_exception_and_can_be_reopened`、`fail` | S05 术语范围、确认和反馈 |
| 修订 | `test_sync_lifecycle.py` | `test_open_panel_receives_background_success_and_failure_on_gui_thread` | S05 术语范围、确认和反馈 |
| 修订 | `test_sync_presenter.py` | `test_missing_access_cannot_be_overridden_by_mapping_words_in_a_message` | S05 术语范围、确认和反馈 |
| 修订 | `test_sync_review_details.py` | `test_approval_refreshes_changed_impact_without_writing_then_requires_one_fresh_confirmation`、`test_conflicting_changes_have_an_impact_summary_but_cannot_be_submitted`、`test_partial_result_pages_keep_term_names_failure_reason_and_retry_recovery` | S05 术语范围、确认和反馈 |
| 修订 | `test_sync_view.py` | `test_mapping_action_uses_evidence_and_resumes_review_after_one_click`、`Contexts`、`Service` | S05 术语范围、确认和反馈 |
| 修订 | `test_term_edit_context_change.py` | `test_context_switch_during_editor_save_keeps_failed_inputs_and_finishes_success` | S05 术语范围、确认和反馈 |
| 修订 | `test_term_editing.py` | `test_complete_form_validates_without_losing_inputs_and_waits_for_save` | S05 术语范围、确认和反馈 |
| 修订 | `test_workflow_routes.py` | `fail`、`test_later_success_does_not_erase_failed_write_summary` | S05 术语范围、确认和反馈 |

</details>

<details>
<summary>tests/ui/ux</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_current_user_journeys.py` | `test_ui_settings_without_foundation_reports_stable_unavailability` | S02、S11 桌面提示与入口复查 |

</details>

<details>
<summary>tests/ui/workbench</summary>

| 操作 | 文件 | 涉及位置 | 关联任务和目的 |
|---|---|---|---|
| 修订 | `test_profile_refresh_async.py` | `test_failed_reread_retains_preview_only_within_the_same_variant_and_blocks_writes`、`fail`、`test_close_rejects_queued_completion_and_read_errors_are_actionable` | S03 编辑目标和恢复保护 |
| 修订 | `test_terminology_alignment.py` | `test_preparation_failure_retains_preview_and_allows_retry`、`test_scope_failure_exposes_a_retry_only_for_the_affected_scheme`、`fail` | S05 术语范围、确认和反馈 |
| 修订 | `test_terminology_preview_async.py` | `test_collection_revision_context_and_close_isolate_in_flight_results`、`test_worker_failure_is_visible_and_retry_can_finish`、`test_real_app_context_revision_change_rejects_frozen_old_text` | S05 术语范围、确认和反馈 |
| 修订 | `test_terminology_profile_switching.py` | `test_failed_switch_retains_exact_published_rows_and_exposes_failure`、`test_controller_creates_published_scheme_from_source_without_selecting_it` | S05 术语范围、确认和反馈 |

</details>
