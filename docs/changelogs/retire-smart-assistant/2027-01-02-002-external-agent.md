# 外部 Agent 共用工作台

2027-01-02 · [第四阶段](../../../plans/retire-smart-assistant/plan.md) · [FR36](../../requirements/workbench-python-api.md) · [ADR-060](../../adr/060-workbench-python-api.md)

与[前三阶段](2027-01-02-001-desktop-and-sdk.md)结束时的工作区快照比较。只记录本阶段的接入与任务归属变更。原有工作区和模型设置不迁移。

## 工作台与连接

以下路径相对 `src/transbridge/`。

| 文件 | 操作与原因 |
|---|---|
| `ui/coordinators/codex_workspace.py` → `agent_workspace.py` | 移入文档目录定位，解除对 Codex 启动器的反向依赖。沿用原目录、登记、锁及资料迁移。 |
| `ui/coordinators/codex_guides.py` → `agent_guides.py` | 识别旧版默认指南，保留用户修改和换行符。指定窗口失效时停止。 |
| `ui/coordinators/agent_setup.py`、`codex_launch.py` | 从后者抽出解释器、SDK 命令、资料和指南初始化及修复，新增按窗口 ID 生成命令。原入口保留预填消息和深度链接。 |
| `resources/codex/AGENTS.template.md`、`API.md` | 注明两种初始化方式和单次连接后的标识复用。 |
| `ui/coordinators/workbench_bridge.py`、`workbench_discovery.py` | 读取已就绪的公开窗口标识，无需提前申请会话，避免替换 Codex 按钮连接。 |
| `ui/workbench/external_control/port.py`、`ui/coordinators/workbench_projects.py` | 改用共享资料目录，工程导航队列沿用每次激活的独立归属。 |
| `ui/shell/action_catalog.py`、`menu_builder.py`、`intent_composition.py` | 登记外部连接操作并在 Windows 接入视图菜单和命令面板。 |
| `ui/shell/tool_windows.py`、新增 `agent_connection_dialog.py` | 管理单个非模态窗口，后台准备工作区，显式复制路径和命令。 |
| `ui/shell/context_help_topics.py`、`ui/i18n/messages.pot`、`ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po` | 补充手动连接说明、菜单与对话框文本。 |

## 任务归属

- `application/tasks/desktop_scope.py` 定义 `workbench`，以原身份核对历史 `codex` 记录及会话、工程、版本。新连接不能继承旧任务。
- `application/mod_tasks/queue.py`、`ui/coordinators/mod_tasks.py`、`workbench_tasks.py` 更新排队、撤权和任务请求。外部请求副本移除 GUI 和全局任务管理权限，保留业务字段权限。
- `application/sync/download_task_results.py` 保存下载来源，`application/translation/task_merge_evidence.py` 保留旧合入回执读取。
- `desktop_actions/reports.py`、`term_sync.py`、`translation.py` 更新报告范围、术语作业和批量控制。执行目录 `desktop_actions/execution/` 下的 `translation_task_merge.py`、`translation_task_results.py` 对新旧来源均执行目标检查和冲突保护。

## 测试与说明

以下测试名相对 `tests/`。同一目录下的名称省略重复路径。

- 新增 `ui/test_agent_connection.py`，验证独立初始化、显式复制、异步关闭、错误处理、原目录复用和旧指南精确升级。`ui/test_codex_launch.py`、`test_codex_workspace.py` 及 `integration/gui/test_external_launcher.py` 将解释器和路径夹具移到共享模块。
- `integration/workbench_api/test_auto_connections.py` 从菜单复制的命令参数启动独立 SDK，连续触发 Codex 按钮后检查两个手动会话。`test_auto_process.py`、`_auto_process.py` 从通用初始化验证冷启动与重连。`test_codex_workflow.py`、`test_desktop_connection.py`、`test_desktop_handoff.py`、`test_navigation_wait.py`、`test_window_isolation.py`、`test_window_projects.py` 使用隔离目录。`test_source_tasks.py`、`test_terminology_actions.py` 核对任务归属和权限。
- `contracts/tasks/test_desktop_scope.py`、`test_close_drain.py`，`application/workbench_api/test_translation_reports.py`，`application/mod_tasks/test_mod_task_archive.py`、`test_queue.py`、`test_queue_admission.py`、`test_release_artifacts.py` 覆盖历史归属、队列及归档。
- `desktop_actions/` 下的 `test_batch_control.py`、`test_export.py`、`test_file_publication.py`、`test_term_sync.py`、`test_transfer.py`、`test_translation.py` 调整外部身份夹具。`integration/gui/test_task_storage_history.py`、`ui/test_dictionary_actions.py`、`ui/test_task_center.py`、`ui/tools/test_run_request_preparation.py` 核对桌面任务边界。
- `README.md`、`README_EN.md` 说明两种入口。`docs/requirements.md`、`docs/requirements/workbench-python-api.md`、`docs/adr/060-workbench-python-api.md` 更新 FR36 和任务归属。`plans/INDEX.md`、`plans/retire-smart-assistant/plan.md` 和本日志索引记录阶段范围与进度。

## 验证

Windows 离屏 Qt，SQLite 硬链接和本机凭据测试在沙箱外的独立目录运行。首轮手动连接测试直接比较编码网址和原始路径，修正为解码后核对。以下三组分别通过 177、654、214 项，包括工作台动作契约。两项真实 Codex 草稿测试跳过，四项按标记排除。未跑全仓测试、真实第三方客户端和模型调用。Ruff 及 Git 空白检查通过。模块审计仍报告原有 `ui/tools/ai_translator/task_launch.py:353` 访问私有 `_ctx`，退出码 1。工作区与启动器间的循环导入已解除。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api tests/integration/gui/test_external_launcher.py tests/integration/gui/test_task_storage_history.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-agent4/root-sdk --tb=short -m "not llm and not slow" -rs
uv run --offline --no-sync --no-cache pytest tests/desktop_actions tests/contracts/workbench_api tests/application/workbench_api tests/application/mod_tasks tests/contracts/tasks tests/contracts/paratranz/test_project_download_use_case.py tests/contracts/paratranz/test_local_download_candidate.py tests/contracts/paratranz/test_download_application_views.py tests/contracts/paratranz/test_batch_download.py tests/packaging/test_package_baseline.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-agent4/root-tasks --tb=short -m "not llm and not slow" -rs
uv run --offline --no-sync --no-cache pytest tests/ui/test_agent_connection.py tests/ui/test_intent_router.py tests/ui/test_main_window_shell.py tests/ui/foundation/test_locale_service.py tests/ui/test_command_palette_help.py tests/ui/test_help_and_about.py tests/ui/test_codex_launch.py tests/ui/test_codex_workspace.py tests/ui/test_dictionary_actions.py tests/ui/test_task_center.py tests/ui/tools/test_run_request_preparation.py tests/ui/operations/test_unified_download_service.py tests/ui/test_workbench_context_layout.py tests/ui/test_start_creation_panel.py -q -p no:cacheprovider -o addopts= --basetemp=.tmp-agent4/root-ui --tb=short -m "not llm and not slow" -rs
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git -c core.safecrlf=false diff --check
uv run --offline --no-sync --no-cache python scripts/audit_modularity.py
```

**待确认**　离屏检查了默认及窄窗口布局。用户对手动连接对话框提出异议，尚未确认界面。保留现状，未再调整。
