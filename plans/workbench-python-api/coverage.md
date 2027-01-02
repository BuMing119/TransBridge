# FR36　从助手业务到工作台 SDK

[实施计划](plan.md) · [英文脚本指南](../../src/transbridge/resources/codex/API.md) · [需求与验收](../../docs/requirements/workbench-python-api.md)

2027-01-02 在开发环境调用 [register_all](../../src/transbridge/smart_assistant/tools/__init__.py)，将实际注册的全部命名空间交给 [build_native_tool_definitions](../../src/transbridge/smart_assistant/native_tools.py)。87 个注册工具均可用，其中含本次增加的工程迁移状态查询，下表按桌面用户能完成的业务核对。额外生成的 `propose_plan` 用于会话内提案，与聊天、权限卡片、代理编排和私有会话一起留在助手中。

Codex 使用 [SDK](../../src/transbridge/sdk/) 和 [工作台连接](../../src/transbridge/application/workbench_api/)。表中任务名交给 `app.ops.tasks.start`，具体参数和写入属性见 `app.ops.tasks.actions()`。88 个动作中，61 个由[桌面动作](../../src/transbridge/desktop_actions/)接入，归档、FOMOD、Nexus 共 27 个由[模组任务](../../src/transbridge/application/mod_tasks/)接入。工程与翻译版本管理的 5 个新增动作由 SDK 独有。助手注册表仅用于核对清单。是否真正执行成功以任务回执、工作台状态和测试记录为准。

## 工程与词条

完成首次初始化后也能从 Codex 自动发现和启动 TB。每个对话独立连接所选窗口，未开工程也可以连接。关闭工程、切换工程、版本或文件后保留原命令，关闭窗口使其全部命令失效，重按入口只替换上一次按钮命令。脚本重连或目标变化后先取 `app.context.snapshot()`，核对工程、版本、文件和目标标识。资料只用当前 `knowledge_dir`，为空时不读取任何工程资料。切换工程或版本、重载工程或手工切换文件后旧任务引用作废，切回也不恢复。

四个新建与切换工程、版本的动作始终要求将 `expected_target=state.target_id` 作为 `tasks.start` 的独立关键字参数。工程、版本变化或手动更换目标后，除下表中的工程列表、状态和版本列表查询，其他任务也要求提供该参数。目标不符时停止，不自动换标识重试。

| 用户目标 | 原助手工具 | Codex 入口与验收要点 |
|---|---|---|
| 确认工程、版本与文件 | `get_app_state`、`get_current_project`、`list_local_projects` | `project.state`、`project.list`、`app.context.snapshot()`。未开工程可查，同名工程按 ID 核对。 |
| 新建或打开本地工程 | SDK 独有 | `project.create`、`project.open`。按名称新建或按 ID 打开。核对工程、版本和资料目录。 |
| 查看、新建或切换翻译版本 | SDK 独有 | `project.variants`、`project.create_variant`、`project.switch_variant`。分页查询，按 ID 切换。新建时仅按要求复制当前版本。工程和版本导航均不丢弃未保存修改，明确同意后才用 `save_current=True` 保存当前工程。 |
| 查看并切换来源 | `list_collections`、`switch_collection` | `project.files`、`project.switch`。传当前工程版本的准确文件键。脚本或手工切换后重读，原文件的引用、选区、游标和迟到操作失效。 |
| 核对筛选、统计与能力 | `get_current_filters`、`get_statistics`、`get_tool_help` | `project.state`、`project.statistics`、`app.info`、`app.ops.tasks.actions()`。分别核对全文件、筛选和选区。 |
| 搜索、选择和检查上下文 | `set_filters`、`get_visible_entries`、`select_entries` | `app.ops.workbench.filter/select/focus/show_results/restore_view`、`app.data.entries.scan`。用 `original_known` 区分原文缺失与空字符串。跨页按引用选中，术语和关联对话分别用 `app.data.terminology.lookup`、`app.data.dialogue.context` 核对。 |
| 编辑译文或阶段 | `edit_translation`、`set_stage` | 完整读取可编辑选区后用 `app.ops.translation.apply`，冲突整批拒绝。用 `app.ops.history.status/undo` 核对和撤销，保留后续手改。 |
| 查询和批量管理标签 | `list_labels`、`manage_entry_labels` | `labels.list`、`labels.create`、`labels.assign`、`labels.remove`。用唯一名称或 ID 指定标签，批量操作显式提供范围或引用。移除成员关系保留标签定义。 |

## 翻译、成果与文件

| 用户目标 | 原助手工具 | Codex 入口与验收要点 |
|---|---|---|
| 查看和调整翻译配置 | `get_translation_config`、`set_translation_config`、`set_term_config` | `translation.config`、`translation.set_config`、`translation.set_terms`。可调温度、输出上限、目标语言和已保存的 API 模型。明确确认后可一并修改 API 供应商、服务地址与模型。变更已有密钥的目的地还须核对配置修订，明确同意复用密钥。不会切换已选中的 Codex 模型。翻译时的动态术语与正式术语同步分开。 |
| 设置范围并预览 | `set_scope`、`get_scope_preview` | `translation.set_scope`、`translation.preview`。按指定词条、实际选区、筛选或来源，核对阶段、分类、标签及工作流可处理数，预览不调用模型。 |
| 批量翻译、混合、润色与严格校对 | `start_translation`、`start_polish` | `translation.start`。沿用当前供应商和桌面执行器。严格校对使用 `mode=polish`、`strategy=strict`。按工程处理时逐文件完成并核对合入。 |
| 跟踪、暂停、继续和停止 | `get_task_status`、`stop_task` | `translation.status`、`translation.control`。启动动作结束后仍按返回的 `task_id` 跟踪翻译。脚本重连可查，可指定任务或省略目标控制唯一活跃根任务。明确要求全部时用 `all_tasks=true`。可用 `include_terminology=true` 一并查询和停止术语同步作业。同步作业不支持暂停或继续。逐项核对成功、失败与状态。 |
| 查逐条结果、合入或重新合入 | `get_task_result`、`merge_task_result` | `translation.history`、`translation.results`、`translation.merge_history`、`translation.merge`。可查未落盘成果、应用回执和冲突依据。在原来源合入，不重算。默认保留手改，另可延后或明确确认以新译文和阶段解决冲突。核对后的新改动受修订保护。 |
| 查质量和报告历史 | `get_quality_report`、`list_quality_reports` | `translation.quality`、`translation.history`（`ended_only=True`）、`translation.exported_reports`。逐页按完整 `identity` 对回工作台的 `ref` 展示问题。任务报告按连接、工程和版本隔离。两个入口均可列出全局导出 Excel 文件摘要。 |
| 解析和登记来源，或追加译文 | `parse_esp`、`parse_eet`、`parse_xt`、`parse_sst`、`import_json` | `sources.inspect`、`sources.register`、`sources.append`。空工程可登记首个来源。追加仅处理当前文件的匹配行，JSON 有歧义时明确格式。 |
| 套用与存入词典 | `apply_dictionary`、`save_dictionary` | `dictionary.apply`、`dictionary.save`。套用只填空白未译，区分记录匹配与纯文本匹配。存入只取可采纳的非空译文。 |
| 单文件或批量写出 | `write_back` | `export.write_back`、`export.json`。按来源键选择原格式或明确目标，替代插件可明确要求记入工程。核对备份、校验、覆盖许可和每个文件的回执。 |

## ParaTranz 与正式术语

| 用户目标 | 原助手工具 | Codex 入口与验收要点 |
|---|---|---|
| 检查项目和本地绑定 | `list_projects`、`get_project_info`、`get_paratranz_project`、`switch_paratranz_project` | `paratranz.projects`、`paratranz.project`、`paratranz.binding`、`paratranz.bind`、`paratranz.unbind`。浏览不改变绑定。绑定校验当前账号和成员关系。 |
| 比较、上传和核对历史 | `compare_with_remote`、`upload_entries`、`get_upload_history` | `paratranz.compare_files`、`paratranz.upload`、`paratranz.history`。仅提交已确认比较结果中的完整文件，目标或差异变化须重新预览。结果不明先核对。 |
| 下载匹配并保存 | `download_entries` | `paratranz.preview_download`、`paratranz.download`。核对来源、冲突策略和批量导出副作用，确认后处理。检查已保存、待处理数量和重试提示。多来源成果按当前来源逐个重合入，保留其余来源。 |
| 导出与获取压缩包 | `export_artifact` | `paratranz.preview_export`、`paratranz.export`、`paratranz.export_status`。区分触发新导出和下载已有 ZIP，等待时查询原任务。 |
| 预检与设置映射 | `terminology_sync_preflight`、`terminology_sync_activate_mapping`、`terminology_sync_mapping_confirmation` | `terms.preflight`、`terms.activate_mapping`。先展示账号、版本、目标和替换影响，再按明确指令启用映射。 |
| 审阅计划与确认执行 | `terminology_sync_plan`、`terminology_sync_plan_page`、`terminology_sync_authorize`、`terminology_sync_execute` | `terms.plan`、`terms.plan_page`、`terms.confirm`、`terms.execute`。分页读完计划，确认绑定具体预览和账号，只交付任务编号。 |
| 进度、失败重试与核对 | `terminology_sync_status`、`terminology_sync_retry`、`terminology_sync_reconcile` | `terms.status`、`terms.retry`、`terms.reconcile`。使用 `job_id` 和 `run_id`，先核对未知结果，再按用户要求重试允许的失败项。 |
| 审核并应用入站变更 | `terminology_sync_inbound`、`terminology_sync_inbound_get`、`terminology_sync_inbound_preview`、`terminology_sync_inbound_commit` | `terms.inbound`、`terms.inbound_get`、`terms.inbound_preview`、`terms.inbound_commit`。在协议字节限额内整批预览接受、拒绝或编辑的逐项选择，确认后只写待发布草稿。 |

## 归档、FOMOD 与 Nexus

| 用户目标 | 原助手工具 | Codex 入口与验收要点 |
|---|---|---|
| 处理归档 | `extract_archive`、`pack_archive`、`diff_directories`、`filter_files` | `archive.extract`、`archive.pack`、`archive.diff`、`archive.filter`、`archive.page`。可分页读取全部明细。复用空目录与备份覆盖已有压缩包都须明确指定。 |
| 增量翻译与复核 | `fomod_analyze`、`fomod_translate`、`fomod_review`、`fomod_resume` | `fomod.analyze`、`fomod.translate`、`fomod.review`、`fomod.resume`。分析不调用模型。待审校与本地成品分开核对。 |
| 检查版本和下载 | `get_nexus_status`、`nexus_check`、`nexus_team`、`nexus_lookup`、`nexus_download` | `nexus.status`、`nexus.check`、`nexus.team`、`nexus.lookup`、`nexus.download`。区分缓存、联网与手动下载。 |
| 管理关联和迁移原版 | `nexus_bindings`、`nexus_bind`、`nexus_unbind`、`nexus_adapt`、`nexus_preview_migration`、`nexus_migrate`、`nexus_migration_status` | `nexus.bindings`、`nexus.bind`、`nexus.unbind`、`nexus.adapt`、`nexus.preview_migration`、`nexus.migrate`、`nexus.migration_status`。跨版本迁移需备份与确认，刷新后重读快照，核对当前窗口的迁移状态与备份。 |
| 打包、发布与核对 | `nexus_preview_package`、`nexus_package`、`nexus_preview_release`、`nexus_publish`、`nexus_releases`、`nexus_verify_release` | `nexus.preview_package`、`nexus.package`、`nexus.preview_release`、`nexus.publish`、`nexus.releases`、`nexus.verify_release`。打包、预览与公开发布分开，发布仅用模拟验证。 |
| 跟踪和取消队列动作 | `mod_task_status`、`mod_task_cancel` | `app.ops.tasks.status`、`app.ops.tasks.cancel`。按原操作 ID 查询，不自动重做，不将取消当作回滚。 |
