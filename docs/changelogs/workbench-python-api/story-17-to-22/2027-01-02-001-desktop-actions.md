# 在共用的 Codex 工作台中操作 TransBridge 翻译工程

2027-01-02 · Epic `workbench-python-api` · [S17～S22](../../../../plans/workbench-python-api/plan.md) · [FR36](../../../requirements/workbench-python-api.md) · [ADR-060 提议](../../../adr/060-workbench-python-api.md)

用户从原工作台发起对话，脚本用本次命令连接。翻译仍由 TB 按当前设置和范围运行。前两阶段实现的 Codex 模型供应商与这条控制通路分开，模型请求未获得工作台工具。此次保留智能助手。

开始前已有 62 个跟踪文件的修改和 40 个未跟踪文件。下文只列第三阶段的变更，共用文件只记录相关段落。源文件相对于 `src/transbridge/`。

## S17　入口和工作区

- 修改 `ui/main_window.py`、`ui/workbench/widget.py` 和 `workflow_actions_view.py`，传入启动回调与语言服务，将唯一按钮放在 AI 翻译旁，窄窗口允许压缩文件选择框。修改 `ui/shell/tool_windows.py`、`assistant_navigation.py` 及 `ui/tools/smart_assistant/panel.py`、`panel_header.py`，移除助手入口和回调，保留原助手。
- 修改 `ui/coordinators/codex_workspace.py` 的目录分配。所有窗口复用系统文档目录下的 `TransBridge\Codex\TransBridge 工作台`。资料按工程标识的 UTF-8 字节做十六进制编码，避开名称冲突、大小写折叠和路径分隔符。修改 `codex_migration.py`，首次将核实身份的旧目录或早期 AppData 目录复制到该工程的 `legacy/`，不改动原件。遇到同名异物不覆盖，拒绝链接和目录替换。
- 修改 `codex_launch.py`、`codex_launcher.py`，共用英文说明和脚本目录，保留手改指南。每次通过深链新建对话，按界面语言给出本次工程、版本、文件、资料目录和连接命令。修改 `resources/codex/check.py` 返回核对目标所需的标识。共享文件中没有当前工程指针和启动命令。
- 修改 `ui/shell/context_help_topics.py`、`ui/i18n/messages.pot` 与 `ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po` 的工作台入口和预填文案。更新根目录 `README.md`、`README_EN.md` 的启动、重连、资料与信任说明。

## S18　目标、队列与本地操作

- 修改 `application/workbench_api/scopes.py` 的 Grant，区分会话与来源代次。`session.py` 固定选区与行引用，在来源变更后释放游标和旧视图，相同操作重试只取回执。`ports.py` 传递已解析的目标，`queries.py` 和 `sdk/_schema.py` 提供完整词条身份，`sdk/tasks.py` 说明动作发现和查询。
- 修改 `ui/coordinators/workbench_bridge.py` 绑定窗口和任务。新增 `workbench_target.py` 区分受控切换、登记和外部变化，`workbench_tasks.py` 在窗口队列中固定目标并撤销所属作业，`workbench_execution.py` 通过原 GUI 调度执行短操作。修改 `application/mod_tasks/catalog.py`、`queue.py` 复用参数校验、执行、回执和预览生命周期。
- 修改 `ui/workbench/external_control/state_reader.py`、`port.py` 和 `edit_flow.py` 处理空工程、目标核对和旧编辑释放。`entry_reader.py` 与 `ui/context.py` 使用冻结的标签索引与修订，后台读取刚登记的大文件。原有数据库分页仍走原路径。
- 新增 `desktop_actions/__init__.py`、`catalog.py`、`scope.py` 声明可调用的业务和参数，`project.py` 分页列出工程、来源、统计并处理标签。新增 `application/workbench_overview.py` 并修改 `application/workbench_labels.py`，与 `smart_assistant/tools/tool_default.py`、`_editor_labels.py` 共用查询结果和标签校验。

## S19　翻译与保存成果

- 新增 `desktop_actions/translation_config.py` 和 `translation_workflow.py`，共用范围、预检、分组和启动。修改 `application/translation/task_scope.py`、`smart_assistant/tools/translation_scope.py`、`translation_settings.py`、`tool_translator.py` 与 `tool_proofreader.py`。按完整身份校验目标，空选区不扩为全文件。SDK 可调业务参数与术语输入，供应商和地址留在统一设置，避免将原凭据发送到脚本提供的主机。
- 新增 `desktop_actions/translation.py`、`application/tasks/desktop_scope.py`，区分作业、成果和调用方。修改 `smart_assistant/tools/types/execution_context.py`、`task_source_identity.py` 冻结版本和来源，`task_control.py`、`task_manager.py`、`task_runtime_bridge.py` 核对控制权限，随终态发布回执并释放工作负载。
- 修改同目录 `translation_task_run.py`、`translation_task_results.py`、`translation_task_merge.py` 和 `application/translation/task_merge_evidence.py`，保存后按原来源合入，迟到结果可在主动切回后明确重合入，保留后续手改。修改 `application/sync/download_task_results.py` 按调用方记录下载成果。
- 新增 `application/tasks/translation_reports.py`、`desktop_actions/reports.py`，修改 `application/tasks/history_service.py`，按本次会话和版本查询历史、质量、失败及逐条决定，保留助手原有报告入口。

## S20　导入、词典和写出

- 将 `smart_assistant/tools/_source_import.py` 移至 `desktop_actions/source_import.py` 并调整 `tool_parser.py`。新增 `desktop_actions/sources.py` 和 `paths.py`，按明确文件路径解析、登记及追加。修改 `ui/source_hydration.py`，零词条时从快照恢复来源身份。
- 新增 `desktop_actions/dictionary.py` 并修改 `smart_assistant/tools/_dictionary_application.py`，共用套用、存入和提交前检查，保留无关条目。
- 新增 `desktop_actions/export.py`、`application/io/write_back.py`，修改 `application/projects/write_inputs.py`、`smart_assistant/tools/write_back_preparation.py`、`tool_writer.py`，按修订冻结写出输入，复用原格式校验、备份、显式覆盖、批量任务和逐文件回执。

## S21　ParaTranz 与正式术语

- 新增 `desktop_actions/paratranz.py`、`paratranz_account.py`。修改 `config/paratranz.py`、`paratranz/project_binding.py`、`management_queries.py` 及 `smart_assistant/tools/tool_paratranz.py`，共用查询和绑定目标，凭据变化使预览失效，导出前重新核对目标。
- 新增 `desktop_actions/transfer/__init__.py`、`actions.py`、`upload.py`、`download.py`。修改 `smart_assistant/tools/_project_upload.py`、`_project_download.py` 与 `paratranz/project_upload.py` 共用传输。新增 `application/file_upload_review.py`，修改 `application/file_upload.py`、`file_upload_execution.py`，发布前复核文件身份及远端实际词条，同样数量的不同内容也须重新预览。
- 新增 `desktop_actions/term_review.py`、`term_sync.py`，修改 `smart_assistant/tools/tool_terminology_sync.py` 复用计划和入站预览。修改 `application/terminology_sync/service.py`、`task_adapter.py`、`executor.py`，提交、重试和核对都传递撤销状态，阻止重复在途恢复，保留已经发生的远端操作证据。入站应用只写草稿。

## S22　业务核对和验证

- 更新 `docs/requirements.md`、`docs/requirements/workbench-python-api.md`、`docs/adr/060-workbench-python-api.md`、`plans/INDEX.md`、`plans/workbench-python-api/plan.md`，统一共享目录、空工程、受控切换、批量任务和远端确认约束。新增[业务对照表](../../../../plans/workbench-python-api/coverage.md)，按实际注册的 86 个助手工具核对桌面业务。更新[英文 SDK 指南](../../../../src/transbridge/resources/codex/API.md)和 `docs/changelogs/INDEX.md`。
- `tests/ui/test_workbench_context_layout.py`、`tests/ui/tools/smart_assistant/test_codex_launch.py`、`test_codex_workspace.py` 及 `tests/integration/gui/test_external_launcher.py` 更新入口、布局、预填、旧目录和降级断言。`tests/contracts/workbench_api/test_guide.py` 新增动作与指南示例校验。
- 在 `tests/integration/workbench_api/` 修改 `test_desktop_connection.py` 和 `test_entry_scan.py`，核对两个窗口的命名管道、独立脚本和新登记来源翻页。新增 `desktop.py` 共用分页工程夹具，`test_switch.py` 覆盖往返切换、排队误写与迟到提交，`test_project_actions.py` 和 `test_translation_scope.py` 覆盖工程、标签与翻译范围。新增 `test_source_tasks.py`、`test_dictionary_tasks.py` 核对空工程登记、追加、选中和词典。新增 `test_paratranz_management.py`、`test_paratranz_transfer.py`、`test_terminology_actions.py` 覆盖远端操作和撤销。
- 同目录新增 `test_codex_workflow.py`、`test_desktop_handoff.py`，分开验证 Qt 业务链、Windows 客户端交接和实际模型调用。模拟模型场景在两个编号重复的来源各套用一次词典，翻译未译对话、严格校对、取回质量报告并在原表格选中问题行。每一步重新连接，保留四项历史。共享运行时的两个窗口不能互查、合入或取消对方的任务。
- 新增 `tests/desktop_actions/` 下的 `test_project.py`、`test_translation_config.py`、`test_translation.py`、`test_export.py`、`test_paratranz.py`、`test_transfer.py` 和 `test_term_sync.py`，覆盖目标、暂停恢复、成果冲突、备份、部分失败、确认、远端内容变化和重试。新增 `tests/application/workbench_api/test_translation_reports.py` 核对报告与调用方隔离。
- 更新 `tests/smart_assistant/test_operation_change_preview.py` 及该目录下 `tools/test_eet_workflow.py`、`test_file_import_parity.py`、`test_sst_append.py`、`test_project_download.py`，以共用的业务入口验证旧行为。

### 运行结果

使用仓库既有 uv 环境。Windows 临时工程需要硬链接，沙箱阻止时在获准的本机环境重跑。以下各轮单独计数，复测包含先前用例。

| 检查 | 结果 |
|---|---|
| 应用、模型、助手、远端和契约 | 6,704 通过，5 跳过，8 未选，另有 23 个子测试通过 |
| 工作台、窗口、模型设置和任务恢复 | 1,070 通过，13 跳过，4 未选 |
| CLI、MCP、Nexus、文件格式、SDK 组装和窗口 | 1,070 通过，1 跳过，3 未选 |
| 补充的队列、来源、合入与传输测试 | 37 通过 |
| 最终聚焦回归 | 1,681 通过，1 跳过，4 未选，另有 6 个子测试通过 |
| 全仓 Ruff 与 Git | 检查通过，3,763 个文件格式正确，差异检查通过 |
| 动作发现 | 新增 54 个，原有 25 个，发现时未载入助手工具注册表 |

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/infra tests/ai_translator tests/application tests/config tests/security tests/paratranz tests/integration/translation tests/integration/bootstrap tests/smart_assistant tests/desktop_actions tests/contracts/workbench_api tests/contracts/terminology_sync -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider --basetemp=.tmp-fr36-run
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/integration/gui/test_project_paged_workbench.py tests/ui/workbench tests/ui/test_workbench_context_layout.py tests/ui/tools/smart_assistant tests/ui/tools/test_codex_proofread.py tests/ui/tools/test_codex_task_service.py tests/ui/tools/test_codex_workflow_log.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_task_recovery_binding.py tests/ui/test_codex_workflow_service.py tests/ui/test_dictionary_actions.py tests/ui/foundation/test_locale_service.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider --basetemp=.tmp-fr36-ui
uv run --offline --no-sync --no-cache pytest tests/integration/entrypoints tests/nexus tests/contracts/io tests/packaging/test_workbench_sdk.py tests/ui/test_parse_hydration_authority.py tests/ui/test_file_desk_actions.py tests/ui/test_main_window_coordinators.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_switch.py tests/integration/workbench_api/test_source_tasks.py tests/desktop_actions/test_translation.py tests/integration/workbench_api/test_paratranz_transfer.py -q --tb=short -p no:cacheprovider -o addopts=
uv run --offline --no-sync --no-cache pytest tests/application/workbench_api tests/application/mod_tasks tests/application/terminology_sync tests/desktop_actions tests/contracts/workbench_api tests/contracts/terminology_sync tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/smart_assistant/tools tests/paratranz tests/ui/test_workbench_context_layout.py tests/ui/tools/smart_assistant/test_codex_launch.py tests/ui/tools/smart_assistant/test_codex_workspace.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache python -c "import sys; from transbridge.desktop_actions import catalog;from transbridge.application.mod_tasks import catalog as mods; print(len(catalog.describe()), len(mods.describe()), 'transbridge.smart_assistant.tool_registry' in sys.modules)"
uv run --offline --no-sync --no-cache ruff check src tests --no-cache
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache
git diff --check
~~~

### 单独启用的联调

- Windows 原生 Qt 窗口使用临时文档目录和合成工程，未打开智能助手。点击按钮后，系统接受真实深链。用户截图显示 Codex 输入框中的工程 A、默认版本和 A.esp，首条消息未发送。窗口最小化后，另一个 Python 进程用同一命令通过真实管道读到正确目标，关闭测试连接后命令失效。客户端自行执行脚本、信任提示处理不在本次验证内。实际系统文档目录下的正式工作区会在正常启动时准备。
- 模型联调另用 SDK 回环传输和合成工程，替换深链跳转，保留真实 TB 任务和 Codex App Server。先命中词典，再由本机 `gpt-6.3-astra` 翻译 “Open the window.”，实际返回“把窗户打开。”。重连后逐条结果与窗口合入内容一致。两项分别通过 1 项。

~~~powershell
$env:TRANSBRIDGE_CODEX_DESKTOP_SMOKE='1'; $env:QT_QPA_PLATFORM='windows'; uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_desktop_handoff.py -q --tb=short
$env:TRANSBRIDGE_CODEX_WORKBENCH_SMOKE='1'; $env:PYTHONIOENCODING='utf-8'; uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_codex_workflow.py -k test_live_codex_translation_from_the_desktop_sdk -q -s --tb=short
~~~

### 边界和遗留

- 批量回归排除慢测与付费模型组。真实模型只验了合成普通翻译，严格校对及双来源组合流程使用模拟回答。未指定离线嵌入式 Python ZIP，组装实测跳过。未构建正式安装包，干净安装、信任拒绝与升级仍在发行验收范围。
- ParaTranz 与 Nexus 的写入和发布均用模拟。场景夹具初调时发现空环境仍可能取用系统凭据并尝试读取 ParaTranz 账号，已改用隔离凭据。没有向真实远端写入或发布。
- 共享目录不提供文件访问隔离。手改指南和旧工作区原件保留。新登记的内存来源可能不支持临时结果视图，指南在这种情况下按当前筛选选中问题行，报告隐藏数量。会话没有倒计时，操作记录和队列仍有容量限制。
- 职责复查覆盖已有大文件。主窗口和工作台控件只传参并布局，AppContext 从原统计中抽出只读标签快照，TaskManager 在既有状态转换内一并提供回执，术语执行与服务只传递和检查取消信号。保持现有调用和信号顺序，避免在本轮重排这些生命周期。若再扩展标签索引、任务终态或撤销策略，应先分别拆出对应所有者，并回归信号时序、暂停与撤权。新增业务集中在独立模块。
