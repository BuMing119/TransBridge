# 连接 TransBridge 窗口并切换工程和翻译版本

2027-01-02 · Epic `workbench-python-api` · [S24](../../../../plans/workbench-python-api/plan.md) · [FR36](../../../requirements/workbench-python-api.md) · [ADR-060 提议](../../../adr/060-workbench-python-api.md) · [业务对照](../../../../plans/workbench-python-api/coverage.md)

本轮开始时已有 156 项跟踪文件差异和 98 个未跟踪文件。本记录只描述 S24 的增量。下文源代码路径相对于 `src/transbridge/`，测试路径相对于 `tests/`。保留智能助手、现有模型供应商及独立的模型请求环境。

## 入口与工作区

- 新增 `ui/shell/open_in_codex.py` 的 `open_in_codex_button`。修改 `ui/main_window.py` 传递启动动作，`ui/shell/start_center.py` 和 `ui/shell/start_center_landing.py` 在「打开已有工程」旁接入，`ui/workbench/workflow_actions_view.py` 在「AI 翻译」旁复用。每页只显示一个入口。
- 修改 `ui/coordinators/codex_launcher.py` 的 `open` 和 `ui/coordinators/codex_launch.py` 的模板选择与 `prepare_launch`。无工程时只预填窗口连接、实时核对和等待用户指定工程的要求。有工程时附启动时的名称和对应资料路径。命令由用户在新对话中发送。更新 `ui/shell/context_help_topics.py` 的帮助、`ui/i18n/messages.pot` 和 `ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po` 的界面文案。
- 修改 `ui/coordinators/codex_workspace.py` 允许不创建任何工程资料目录就准备共用工作区。用 `project_knowledge_path` 只读查找当前工程资料，导航完成后在后台用 `ensure_project_knowledge` 准备资料。沿用系统文档目录下的 `TransBridge\Codex\TransBridge 工作台`，保留旧目录及用户文件。只将核实过的旧资料复制到对应工程的 `legacy/`。不保存公共的当前工程指针。
- 扩展 `ui/test_help_and_about.py`、`ui/test_start_center_responsive_layout.py`、`ui/test_start_creation_panel.py`，检查说明、布局及开始页交互。修改 `ui/tools/smart_assistant/test_codex_workspace.py`、`ui/tools/smart_assistant/test_codex_launch.py` 和 `integration/gui/test_external_launcher.py`，检查双语预填、空窗口、目录隔离及生命周期。扩展 `integration/workbench_api/test_desktop_handoff.py` 验证空窗口的真实 Windows 启动请求及独立脚本回连。

## 窗口连接与业务目标

- 修改 `ui/workbench/external_control/state_reader.py` 区分空窗口、加载中和可操作的工程，修改 `ui/workbench/external_control/state_observer.py` 同步通知目标变化，`ui/workbench/external_control/port.py` 返回当前资料目录。修改 `ui/coordinators/workbench_bridge.py` 在目标改变时保留监听器，释放旧目标的编辑和任务。关闭窗口或在同窗口再次启动时撤销原命令。
- 修改 `application/workbench_api/scopes.py` 的 `Grant`。每次进入工程、切换翻译版本、重载或手动更换文件时更新业务归属。修改 `ui/coordinators/workbench_target.py` 观察手动变化及来源登记，受控的同版本来源切换更新目标标识和来源代次，保留该版本内的任务成果。修正 `ui/coordinators/mod_tasks.py` 的迁移注释，说明刷新时结束的是原工程访问。
- 修改 `application/workbench_api/session.py`，握手返回窗口范围，快照返回 `target_id`。变更业务归属后，词条操作须先成功获取当前快照。旧引用、捕获、游标、启动选区和视图请求不跨目标。相同任务请求只查有效回执。修改 `application/workbench_api/ports.py` 和 `ui/coordinators/workbench_tasks.py`，回包编码后再次核对归属，撤销旧目标的翻译、同步和队列任务，阻止迟到结果进入新工程。
- 修改 `sdk/_schema.py` 和 `sdk/tasks.py`，`tasks.start` 支持单独的 `expected_target` 参数。四个改变工程或版本的操作总是需要核对。业务归属改变后，除工程目录、状态和版本列表以外的任务也要求此参数。初始目标上的旧脚本保持兼容。
- 更新 `integration/gui/test_external_workbench_state.py`、`integration/workbench_api/test_switch.py`、`integration/workbench_api/test_source_tasks.py`、`integration/workbench_api/test_workbench_scripts.py`，验证窗口命令继续有效、手动切换与受控切换的区别，拒绝旧引用和旧标识。

## 工程与版本

- 修改 `desktop_actions/catalog.py` 和 `desktop_actions/project.py`。增加 `project.create`、`project.open`、`project.variants`、`project.create_variant`、`project.switch_variant`。空窗口可查状态和目录、创建或打开工程。打开工程和切换版本使用准确 ID。新版本默认空白，显式指定 `copy_active` 才复制当前版本。
- 新增 `ui/coordinators/workbench_projects.py` 的 `WindowProjects` 和 `_Navigation`，沿用窗口串行队列。只有本次导航的回执能随切换进入新目标。未结束的编辑阻止导航，未保存修改默认阻止切换。显式选择 `save_current` 时先异步保存，失败或目标改变即停止。成功切换后资料目录不可用也不会重复新建工程。
- 新增 `ui/coordinators/workbench_project_ops.py`，复用创建准备、提交、打开预读和身份核对。新增 `ui/coordinators/workbench_variant_ops.py`，负责翻译版本创建、复制、激活和提交后刷新。修改 `ui/coordinators/project_coordinator.py` 的 `open_workbench_project` 和 `refresh_created_project`，修改 `ui/coordinators/project_creation_operation.py` 与 `ui/coordinators/project_open_operation.py`，允许使用已有后台流程并在激活前核对，保留手动操作的交互。已提交的工程继续完成安装，避免旧词条显示为新版本。
- 新增 `desktop_actions/test_project_navigation.py` 验证动作、参数、分页与状态。新增 `ui/test_workbench_project_ops.py` 和 `ui/test_workbench_variant_ops.py` 覆盖取消、提交边界、传错身份、刷新失败及原界面保护。
- 新增 `integration/workbench_api/test_window_projects.py`，通过真实 Windows 命名管道及进程内连接，用同一个 SDK 脚本从空窗口新建甲、创建审校版、切回初稿、新建乙再打开甲，核对资料隔离、退出后重连和手动切换。新增 `integration/workbench_api/test_window_isolation.py`，验证复制版本和往返工程后旧操作、撤销、排队写入、翻译任务和迟到回执不能复用，保存失败保留修改。
- 修改根目录 `README.md`、`README_EN.md`、`resources/codex/API.md` 说明窗口命令、操作前核对和保存规则。更新 `docs/requirements.md`、FR36、ADR-060、`plans/INDEX.md`、实施计划及业务对照。修改 `contracts/workbench_api/test_guide.py` 校验英文指南和 88 个工作台动作。保留 87 个助手工具的业务对照。

## 验证

以下命令使用现有 uv 环境，各组测试有交集。原生窗口与真实深链在独立 PowerShell 环境执行。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/application/workbench_api tests/contracts/workbench_api tests/integration/workbench_api/test_switch.py tests/integration/workbench_api/test_workbench_scripts.py tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_workbench_state.py tests/integration/workbench_api/test_source_tasks.py tests/integration/workbench_api/test_codex_workflow.py tests/integration/workbench_api/test_project_actions.py  -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_workbench_state.py tests/integration/workbench_api/test_switch.py tests/integration/workbench_api/test_workbench_scripts.py tests/integration/workbench_api/test_window_projects.py tests/integration/workbench_api/test_window_isolation.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_external_launcher.py tests/integration/workbench_api/test_source_tasks.py tests/integration/gui/test_external_workbench_state.py tests/integration/workbench_api/test_switch.py tests/integration/workbench_api/test_workbench_scripts.py tests/integration/workbench_api/test_window_projects.py tests/integration/workbench_api/test_window_isolation.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/config tests/contracts/config tests/contracts/io tests/contracts/projects tests/contracts/tasks tests/contracts/translation tests/contracts/terminology_sync tests/ai_translator tests/application tests/smart_assistant tests/persistence tests/nexus tests/paratranz tests/integration/entrypoints tests/integration/bootstrap -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/ui/test_workbench_project_ops.py tests/ui/test_workbench_variant_ops.py tests/ui/test_assistant_project_navigation.py tests/ui/test_v2_variant_hydration.py tests/ui/test_background_gui_operations.py tests/ui/test_partial_save_open.py tests/ui/test_project_open_operation.py tests/ui/test_project_creation_reuse.py tests/integration/gui/test_historical_source_restore_recovery.py tests/integration/gui/test_source_replacement_recovery.py tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/integration/gui/test_project_paged_workbench.py tests/test_fomod_archive_policy.py tests/security tests/ui/workbench tests/ui/tools/smart_assistant tests/ui/test_workbench_context_layout.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_task_recovery_binding.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_historical_source_restore_recovery.py tests/integration/gui/test_source_replacement_recovery.py tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_navigation.py tests/integration/gui/test_external_workbench_state.py tests/integration/gui/test_project_paged_workbench.py tests/test_fomod_archive_policy.py tests/security tests/ui/test_workbench_project_ops.py tests/ui/test_workbench_variant_ops.py tests/ui/test_assistant_project_navigation.py tests/ui/test_v2_variant_hydration.py tests/ui/test_background_gui_operations.py tests/ui/test_partial_save_open.py tests/ui/test_project_open_operation.py tests/ui/test_project_creation_reuse.py tests/ui/workbench tests/ui/tools/smart_assistant tests/ui/test_workbench_context_layout.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_task_recovery_binding.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs -x
$env:QT_QPA_PLATFORM='windows'; uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_external_launcher.py tests/integration/workbench_api/test_switch.py tests/integration/workbench_api/test_window_projects.py tests/integration/workbench_api/test_window_isolation.py tests/ui/test_workbench_project_ops.py tests/ui/test_workbench_variant_ops.py tests/ui/tools/smart_assistant/test_window_native_interaction.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
$env:TRANSBRIDGE_CODEX_DESKTOP_SMOKE='1'; $env:QT_QPA_PLATFORM='windows'; uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_desktop_handoff.py -k empty-window -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_window_projects.py tests/integration/workbench_api/test_switch.py -x -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs
uv run --offline --no-sync --no-cache pytest tests/desktop_actions tests/contracts/workbench_api tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_external_workbench_state.py tests/application/workbench_api tests/ui/test_workbench_project_ops.py tests/ui/test_workbench_variant_ops.py tests/ui/test_start_center_responsive_layout.py tests/ui/test_start_creation_panel.py tests/ui/test_help_and_about.py tests/ui/tools/smart_assistant/test_codex_workspace.py tests/ui/tools/smart_assistant/test_codex_launch.py -m "not llm and not slow" -o addopts= -q --tb=short -p no:cacheprovider -rs -x
uv run --offline --no-sync --no-cache ruff check src tests --no-cache
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache
git diff --check
git diff --cached --stat
~~~

- 首轮聚焦 214 项通过，4 项失败、6 项错误、1 项未选。更新仍假定空窗口不能启动、切换即断开的旧测试和准备流程。两轮定向复验分别通过 30 项和 53 项。增加手动操作场景后，窗口与来源组 8 项通过。
- 业务、助手、翻译及应用层回归 8,070 项通过，另有 17 个子测试通过，2 项因符号链接权限跳过，5 项未选。
- 桌面回归首次将 UI 用例分散在其他目录前后，756 项通过，704 项因找不到 `own_window` 测试夹具而报错。将同一批 UI 测试路径连续排列后复跑，1,449 项通过，17 项跳过，5 项未选。跳过项包含 12 个原生窗口用例、2 个真实深链用例及 3 个受 Windows 路径和权限限制的用例。
- 原生 Windows 窗口组首次 43 项通过，加入手动切换和保存失败回归后重跑 45 项通过，含上述 12 个原生用例。最终工作台专项 528 项通过，2 个真实深链用例按默认开关跳过，4 项未选。
- 单独启用空窗口真实深链用例，1 项通过，1 项未选。使用合成数据和临时文档目录。Windows 接受 Codex 启动请求，独立 Python 进程用预填命令连接最小化的 TB 窗口并确认无工程、版本和文件，选中数为零。未发送草稿，未检查客户端视觉呈现。项目内启动用例本轮未重复发起真实深链。
- Ruff 检查和格式检查通过，Git 差异检查通过，无暂存内容。

## 验收边界

工程与版本切换通过 SDK 连接真实 Qt 主窗口验收。未让在线模型接管用户对话，未执行真实远端写入、发布、安装包验收或长时间性能测试。共享资料目录不能充当文件访问隔离，客户端仍可能要求信任目录。
