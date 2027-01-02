# 补齐 Codex 工作台与智能助手之间的业务差异

2027-01-02 · Epic `workbench-python-api` · [S23](../../../../plans/workbench-python-api/plan.md) · [FR36](../../../requirements/workbench-python-api.md) · [ADR-060 提议](../../../adr/060-workbench-python-api.md) · [业务对照](../../../../plans/workbench-python-api/coverage.md)

本轮开始时已有 140 项跟踪文件差异和 92 个未跟踪文件。只记录 S23 对相应文件的增量。下文源代码路径相对于 `src/transbridge/`，测试路径相对于 `tests/`。保留智能助手及其旧会话。使用 Codex 操作工作台不需要启动智能助手，翻译模型请求仍不开放工作台工具。

## 配置与质量报告

- 新增 `desktop_actions/translation_endpoint.py`，由 `prepare_api` 校验供应商、服务地址、模型和用户确认。只允许 HTTPS 或本机回环 HTTP。目的地变更涉及已有凭据时要求复用授权及配置修订，包含 Anthropic 环境凭据。修改 `config/llm.py` 的 `api_key_configured`，区分已配置、未配置和存储不可读。
- 修改 `desktop_actions/translation_config.py` 和 `smart_assistant/tools/translation_settings.py`，共用配置读写。返回已保存的 API 摘要及修订，只展示地址主机。修改 API 配置保留当前 Codex 选择。扩展 `desktop_actions/test_translation_config.py`，新增 `integration/workbench_api/test_translation_endpoint.py`，验证拒绝过期授权、密钥保护及下一次模拟请求的配置。
- 修改 `ai_translator/report_history.py`，按时间及路径稳定排序，新增 `exported_report_page`，仅分页返回工作簿文件名、类型、插件名、时间和大小。修改 `smart_assistant/tools/tool_proofreader.py` 和 `desktop_actions/reports.py` 接入同一查询。新增 `integration/workbench_api/test_exported_reports.py` 核对跨工程目录与任务隔离。
- 修改 `smart_assistant/tools/translation_task_results.py` 的 `pending_result_snapshots`、`application/tasks/translation_reports.py` 的 `TranslationReports` 及 `desktop_actions/reports.py`。按连接、工程和版本读取保存失败的内存候选，标记 `durable=false`。增加 `translation.merge_history` 只读查询应用记录、逐行回执、冲突及证据。扩展 `application/workbench_api/test_translation_reports.py`，新增 `integration/workbench_api/test_translation_merge_history.py`，验证重连和存储恢复后查询不会重新保存、合入或调用模型。

## 合入与批量控制

- 修改 `desktop_actions/translation.py` 的 `_merge` 以及 `smart_assistant/tools/translation_task_merge.py` 的 `merge_saved_results`。默认保留手改。显式选择 `prefer_incoming` 时要求确认和核对时的版本修订，校验任务归属、原来源及编辑占用。修改 `application/translation/saved_candidates.py`，按核对修订区分新的决定，重复请求仍复用原回执。
- 修改 `application/projects/gui_facade.py` 的已有合入入口，仅增加可选修订参数的转交。修改 `application/projects/result_merge.py` 在每次读取权威快照时核对修订，防止提交冲突重试覆盖核对后发生的手改。扩展 `desktop_actions/test_translation.py`、`application/projects/test_project_result_merge.py` 和 `integration/workbench_api/test_codex_workflow.py`，覆盖拒绝、再次核对、重复合入与无重算。
- 修改 `smart_assistant/tools/task_control.py` 的 `_ScopedTasks`、`control_tasks` 与 `get_scoped_task_status`，允许按调用入口筛选任务和注入当前窗口的运行时视图。修改 `desktop_actions/translation.py` 的 `_track` 和状态投影。可指定单项、唯一活跃根任务或显式选择全部。先固定目标，再按各自修订执行，分别报告成功、失败与状态。明确指定 `include_terminology` 才纳入同连接正式术语同步作业，同步只支持查询和停止。
- 新增 `desktop_actions/test_batch_control.py`，扩展 `integration/workbench_api/test_terminology_actions.py`，验证跨窗口、跨连接、批量部分失败、并发新增和同步取消，防止通过展示元数据冒充任务类型。

## 补充核对

- 修改 `application/preflight/inputs.py` 统一 `original_available`。在 `ui/source_input_state.py`、`smart_assistant/tools/input_prerequisites.py` 和 `application/workbench_api/queries.py` 复用，`sdk/_schema.py` 增加可选字段 `original_known`。扩展 `contracts/workbench_api/test_protocol.py`、`integration/workbench_api/test_entry_scan.py`，区分空原文与缺少原文。
- 修改 `desktop_actions/export.py` 及 `smart_assistant/tools/write_back_preparation.py` 的写回预检。Codex 显式指定 `remember_plugins` 时可登记已校验的替代插件，默认仅使用一次。扩展 `desktop_actions/test_export.py` 验证批量部分失败、并发更正路径及撤销连接。
- 修改 `application/mod_tasks/archive.py`，增加 `archive.page` 读取原比较和过滤任务的完整明细。显式授权时可复用空目录或在备份和核对旧内容后覆盖压缩包。扩展 `application/mod_tasks/test_mod_task_archive.py` 验证分页、备份及目标发生变化时停止替换。
- 修改 `desktop_actions/term_sync.py` 的入站预览参数，在消息字节限额内整批处理审核决定。扩展 `desktop_actions/test_term_sync.py` 验证 101 项混合决定一次预览。
- 在 `application/mod_tasks/migration.py` 新增 `CommittedMigration` 和 `nexus.migration_status`。修改 `ui/coordinators/mod_migration.py` 的刷新记录、`ui/coordinators/mod_tasks.py` 的清理路径。迁移刷新后，新连接可在原窗口同工程、版本和账号下核对备份与版本数。查询不到记录不能据此重做迁移。修改 `smart_assistant/tools/tool_mod_tasks.py` 让两边均可查询，扩展 `application/mod_tasks/test_migration_refresh.py` 验证隔离。
- 更新根目录 `README.md`、`README_EN.md`、`resources/codex/API.md` 的入口说明、命令参数和授权边界。同步 `docs/requirements.md`、FR36 细则、ADR-060、`plans/INDEX.md`、实施计划及业务对照表。扩展 `contracts/workbench_api/test_guide.py`，以实际助手工具和工作台动作检查对照表，英文指南继续校验动作和示例。

## 验证

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/desktop_actions/test_translation.py tests/application/projects/test_project_result_merge.py tests/integration/workbench_api/test_codex_workflow.py tests/smart_assistant/tools/test_translation_task_lifecycle.py -m "not llm" -q --tb=short -p no:cacheprovider -o addopts=
uv run --offline --no-sync --no-cache pytest tests/config tests/contracts/config tests/contracts/io tests/contracts/projects tests/contracts/tasks tests/contracts/translation tests/contracts/terminology_sync tests/ai_translator tests/application tests/smart_assistant tests/persistence tests/nexus tests/paratranz tests/integration/entrypoints tests/integration/bootstrap -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/integration/gui/test_project_paged_workbench.py tests/test_fomod_archive_policy.py tests/security tests/ui/workbench tests/ui/tools/smart_assistant tests/ui/test_workbench_context_layout.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_task_recovery_binding.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/application/workbench_api tests/application/mod_tasks tests/application/projects/test_project_result_merge.py tests/smart_assistant/test_mod_task_tools.py tests/smart_assistant/test_request_task_control.py tests/smart_assistant/test_task_control_scope.py tests/smart_assistant/tools/test_translation_task_lifecycle.py tests/smart_assistant/tools/test_translation_settings.py tests/smart_assistant/tools/test_safe_write_back.py tests/smart_assistant/tools/test_source_input_prerequisites.py tests/smart_assistant/tools/test_archive_catalog_parity.py tests/test_fomod_archive_policy.py tests/security/test_archive_attack_corpus.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
$env:QT_QPA_PLATFORM='windows'; uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_window_native_interaction.py tests/integration/workbench_api/test_translation_endpoint.py tests/integration/workbench_api/test_exported_reports.py tests/integration/workbench_api/test_translation_merge_history.py tests/integration/workbench_api/test_terminology_actions.py tests/integration/workbench_api/test_codex_workflow.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache ruff check src tests --no-cache
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache
git diff --check
git diff --cached --stat
~~~

- 合入聚焦检查 47 项通过。应用、配置、助手、翻译与存储回归 8,065 项通过、2 项跳过，另有 17 个子测试通过。工作台、桌面、SDK、安全和 UI 回归 1,316 项通过、16 项跳过。上述两组各排除 5 项。
- 整合后的聚焦复测 688 项通过、1 项跳过、4 项排除。Windows 原生窗口复测 22 项通过，覆盖先前离屏模式跳过的 12 项助手窗口检查和 10 项 SDK 业务检查。各轮有重叠，不累计。Ruff 检查通过，3,768 个文件格式合规。Git 差异检查通过，无暂存改动。
- 调用 `register_all`、`build_native_tool_definitions` 和两份任务目录核对。87 个助手注册工具和 83 个 SDK 任务动作均出现在对照表中。部分用户目标由 SDK 的直接查询、定位、编辑和撤销等接口实现。内部提案工具 `propose_plan` 留在助手中。清单检查验证业务入口对应关系，具体行为由各流程的测试验证。

## 验证边界

两组回归中剩余跳过项为 3 项 Windows 符号链接权限、2 项 Windows 路径限制、1 项会新建 Codex 草稿的可选联调。本轮用合成工程、测试窗口、SDK 连接及模拟外部请求，未启用真实模型与慢测，未重开 Codex 草稿或测试安装包，未更改用户服务配置、上传或发布。此前独立桌面与模型联调见 [S17～S22 记录](../story-17-to-22/2027-01-02-001-desktop-actions.md)。
