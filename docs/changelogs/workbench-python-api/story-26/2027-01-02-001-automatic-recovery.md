# 工作台自动等待、恢复连接和核实操作结果

2027-01-02 · FR36 S26 · [需求](../../../requirements/workbench-python-api.md) · [ADR-060](../../../adr/060-workbench-python-api.md) · [计划](../../../../plans/workbench-python-api/plan.md)

本次审查覆盖从窗口发现到业务结果的处理过程。SDK 在能确定原目标和执行阶段时处理暂态。确实无法区分的业务目标、保存未提交内容、覆盖和远端写入仍由用户决定。未修改开发仓库或用户工作台的 AGENTS.md，未删除智能助手。

## 连接和会话

以下源码路径相对于 *src/transbridge/*。本次只记录 S26 修改，包含在先前尚未提交的文件上继续完成的改动。

- 修改全局说明 README.md、README_EN.md 以及工作区说明 resources/codex/API.md、ui/coordinators/codex_guides.py。说明如何结合请求匹配目标、处理失效和查回结果。去掉轻微视图刷新也要询问的规定。
- 修改 ui/coordinators/codex_launcher.py，按钮在工作台加载时通过单次定时器等待。修改 codex_launch.py、codex_workspace.py，原工作区登记通过身份检查后才修复受管指南，不覆盖手改，不跳过首次初始化。
- 修改 sdk/__main__.py、_auto.py、_startup.py、_rendezvous.py，新增 window_readiness.py。支持组合名称及只查指定窗口，等待加载但不猜测前台窗口。保留旧桌面发现字段，兼容旧版错误文本。脚本未捕获的 SDK 异常以 JSON 输出到标准错误。
- 新增 sdk/_reservation.py 和 infra/workbench_ipc/availability.py。修改该目录的 discovery.py、listener.py 以及 ui/coordinators/workbench_bridge.py、workbench_connection.py、workbench_discovery.py。保留统一管道与认证，自动会话在自己的私有登记目录记录所属窗口。未认证申请超过 60 秒可在后续分配时收回。监听压力下暂停空闲管道，唤醒只用原窗口、原授权和原凭据。每窗口最多 32 个自动监听，另设 128 个自动会话记录的内存保护上限。按钮保持原有替换规则，不能挤掉其他对话。
- 修改 sdk/__init__.py、client.py、_pipe.py、session.py、protocol.py。区分授权失效与传输中断，复用原授权时遵循调用时限。异常保留操作及请求标识。过期脚本不切换到另一个窗口运行。

## 读取、操作与恢复

- 新增 application/workbench_api/read_wait.py，修改该目录的 live_context.py、ports.py、queries.py、references.py、scopes.py，以及 sdk/context.py、entries.py。短暂等待查询发布，过期范围、已消费页面和不完整分页不能自动改用新内容。
- 修改 ui/workbench/external_control 下的 state_reader.py、state_observer.py、entry_reader.py、references.py、port.py、navigation.py、result_request.py 和 application/workbench_api/view_operations.py。识别同一筛选条件的延迟发布，保留用户改选或改筛选引起的失效。只等待操作前检查或操作后计数，不能重复执行视图修改。
- 新增 ui/coordinators/workbench_navigation.py，修改 workbench_target.py、workbench_tasks.py、workbench_projects.py、workbench_project_ops.py、workbench_variant_ops.py、project_open_operation.py。短暂占用时后台等待，重新校验取消、身份和保存范围。来源登记与切换只准入一次。区分未提交、已提交但未显示和结果未知。
- 修改 sdk/_schema.py、operations.py、tasks.py 和 application/workbench_api/session.py，按原请求标识核实丢失的任务、译文和撤销回执，不能认领重名旧请求。修改 application/mod_tasks/queue.py，只有 Codex 传输工作线程可短暂等待入队。
- 修改 application/workbench_api 下的 commit.py、history.py、operations.py、proposals.py，ui/workbench/external_control 的 commit.py、edit_flow.py 及 persistence/workbench_operations 的 store.py、connection.py。区分目标变化、授权失效、写入待核实和已确定未提交。保留手改及草稿保护。

## 业务动作

- 新增 desktop_actions/source_read.py，修改 project.py、translation_config.py。同来源统计、标签和范围预览有限重读。修改 catalog.py、paths.py、sources.py、source_import.py、export.py、translation_endpoint.py 的参数诊断与状态说明，区分已登记、已激活和收尾失败。
- 修改 desktop_actions/translation.py、reports.py、application/translation/task_recovery_lease.py、application/tasks/translation_reports.py 和 smart_assistant/tools/translation_task_results.py。先取得成果租约再读候选，明确区分当前会话内任务未结束和无权访问。等待超时不覆盖、不重算。
- 修改 desktop_actions/term_sync.py、paratranz.py、paratranz_account.py、paratranz_diagnostics.py、transfer/actions.py 和 application/sync/artifact.py。术语状态按当前归属找回，导出轮询失联可按已验证的导出回执查状态。未知远端结果不自动再次提交。
- 修改 application/mod_tasks/archive.py、migration.py 和 ui/coordinators/mod_tasks.py、mod_migration.py。按归档后缀选择格式，显式冲突仍拒绝。迁移等待临时占用后复核目标。FOMOD、词典和现有业务确认保护通过原路径回归。

## 验证

- 新增与更新 contracts/workbench_api 下的自动启动、窗口发现、CLI 和任务回执测试，以及 application/workbench_api 的读取、报告测试和 application/mod_tasks 的队列、归档、迁移测试。
- integration/workbench_api 增加 test_edit_reconnect.py、test_task_reconnect.py、test_navigation_wait.py、test_query_wait.py 和 test_view_admission.py。扩展 test_auto_connections.py、test_source_tasks.py 与 desktop_actions、ui/tools/smart_assistant 的相关用例。覆盖两个同名工程按版本或文件匹配、单监听轮换、遗失申请、启动修复、在途取消、真实管道及模拟断线。
- 首次合跑发现普通按钮向测试监听器传入了可选的自动会话参数。恢复两个参数的按钮调用后，入口单测和整组回归均通过。单独复查中 Windows 沙箱阻止硬链接和目录联接，使用正常令牌复跑 42 项通过。

以下各组有重叠，不合计。使用现有 uv 环境和合成数据。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_historical_source_restore_recovery.py tests/integration/gui/test_source_replacement_recovery.py tests/integration/gui/test_ui_foundation_startup.py tests/packaging/test_workbench_sdk.py tests/application/workbench_api tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/integration/gui/test_project_paged_workbench.py tests/test_fomod_archive_policy.py tests/security tests/application/mod_tasks tests/ui/test_help_and_about.py tests/ui/test_start_center_responsive_layout.py tests/ui/test_start_creation_panel.py tests/ui/test_workbench_project_ops.py tests/ui/test_workbench_variant_ops.py tests/ui/test_assistant_project_navigation.py tests/ui/test_v2_variant_hydration.py tests/ui/test_background_gui_operations.py tests/ui/test_partial_save_open.py tests/ui/test_project_open_operation.py tests/ui/test_project_creation_reuse.py tests/ui/workbench tests/ui/tools/smart_assistant tests/ui/test_workbench_context_layout.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_task_recovery_binding.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
$env:QT_QPA_PLATFORM='windows'; uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_external_launcher.py tests/ui/tools/smart_assistant/test_window_native_interaction.py tests/ui/tools/smart_assistant/test_keyboard_navigation.py tests/ui/tools/smart_assistant/test_codex_launch.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_source_tasks.py tests/integration/workbench_api/test_navigation_wait.py tests/integration/workbench_api/test_codex_workflow.py tests/smart_assistant/tools tests/application/mod_tasks -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_auto_connections.py tests/integration/workbench_api/test_auto_process.py tests/integration/workbench_api/test_task_reconnect.py tests/integration/workbench_api/test_operation_recovery.py tests/contracts/workbench_api tests/desktop_actions tests/ui/tools/smart_assistant/test_codex_launch.py tests/ui/tools/smart_assistant/test_codex_workspace.py tests/integration/gui/test_external_launcher.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_auto_connections.py tests/integration/workbench_api/test_task_reconnect.py tests/integration/workbench_api/test_edit_reconnect.py tests/integration/workbench_api/test_source_tasks.py tests/integration/workbench_api/test_query_wait.py tests/integration/workbench_api/test_view_admission.py tests/contracts/workbench_api tests/application/workbench_api  -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/contracts/workbench_api/test_guide.py tests/ui/tools/smart_assistant/test_codex_workspace.py -o addopts= -q --tb=short -p no:cacheprovider
uv run --offline --no-sync --no-cache ruff check src tests --no-cache
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache
git diff --check
git diff --cached --stat
~~~

- 联合回归 1,834 项通过、18 项跳过、5 项未选。原生 Windows 组 48 项通过，覆盖其中 12 项原生窗口测试。来源、助手工具及模组任务 526 项通过、1 项未选，另有 6 个子测试通过。自动连接和桌面业务复验 429 项通过，最后的连接、查询、编辑和视图组 325 项通过。
- Ruff 检查和格式检查通过，3,805 个文件格式合规。Git 差异检查通过，无暂存内容。

## 验证边界

真实 Windows 命名管道、独立 Python 进程、离线 Qt 启动及原生窗口均有覆盖。未新开真实 Codex 草稿或发送消息，未进行真实模型调用、联网写入或发布。两项真实草稿、一个缺少离线 Python 包的打包测试和三个受 Windows 路径条件限制的测试未运行。常规联合测试排除 llm 与 slow，不据此判断大工程性能。工作台不能凭脚本退出推断对话已结束，保留已使用的授权直到窗口关闭。
