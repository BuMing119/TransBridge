# 稳定状态反馈、选择底栏与高频操作区

- **日期** 2026-12-04
- **Epic** `ui-layout-stability`
- **关联计划** [动态内容布局稳定](../../../../plans/ui-layout-stability/plan.md)
- **范围** 布局审计中指定的 13 项及 P2-02。P2-02 在 P0-03 后复测仍有位移，本批固定传输进度槽。

## 几何验收

数值使用 Windows Qt 离屏逻辑像素。修复前数据来自原审计和修复前补测，P2-02 以完成 P0-03 的工作区作为基线。修复后对控件左上角和尺寸做相等断言，专项覆盖常规窗口与窄窗 14 pt。

- **P1-16 · 术语工具选择栏** 修复前草稿表下移 40 px；生效表视口缩短 26 px。修复后 0 px，比较草稿／生效表头与视口矩形。
- **P1-01 · 工作台预览与读取诊断** 修复前筛选区、表头每条单行提示下移 20 px。修复后 0 px，比较表头及视口矩形；故障优先。
- **P1-03 · 工作台折叠配置** 修复前表格下移并缩短 20 px。修复后 0 px，比较状态徽记、表头与视口矩形。
- **P2-01 · 工作台完成度** 修复前表头下移 18 px。修复后 0 px，比较不同统计状态下表头与视口矩形。
- **P2-02 · ParaTranz 文件传输** 修复前P0 后仍使表格视口缩短 23 px，详情上移 23 px。修复后 0 px，比较表头、视口和详情分栏矩形。
- **P1-06 · ParaTranz 词条详情** 修复前原文区下移 134 px，译文区下移 79 px。修复后 0 px，比较长短词条切换时两个编辑区矩形。
- **P1-05 · ParaTranz 异步查询** 修复前表格下移 76 px，创建键下移 38 px。修复后 0 px，比较表头、视口、创建和查询键矩形；动作槽位置。
- **P1-09 · 文件台进度错误** 修复前工作台入口左移 198 px、下移 6 px。修复后 0 px，比较工作台入口及详情矩形。
- **P2-04 · 对话编辑确认动作** 修复前相邻按钮右移 6 px，确认键宽度缩短 6 px。修复后 0 px，比较六种确认文案下的相邻按钮矩形。
- **P1-10 · 启动中心后台打开工程** 修复前项目列表下移 30 px。修复后 0 px，比较项目列表视口、状态按钮和浏览按钮矩形。
- **P1-11 · 任务中心长错误与操作** 修复前列表视口缩短 126 px。修复后 0 px，比较列表视口、暂停／继续槽和停止键矩形。
- **P1-12 · 设置反馈** 修复前表单视口缩短 145 px。修复后 0 px，比较表单视口、应用按钮矩形及滚动量。
- **P1-13 · 解析与译文导入校验** 修复前解析确认键下移 20 px，导入确认键下移 24 px。修复后 0 px，比较确认键矩形及弹窗尺寸。
- **P1-17 · 助手待接纳输入** 修复前聊天正文下移并缩短 28 px。修复后 0 px，比较消息视口和会话菜单矩形。

## 改动落点

- `foundation/components/status_feedback.py` 提供有界单行状态、可聚焦的详情按钮、可滚动复制的只读文本和按字体预留宽度的按钮。`foundation/components/selection_footer.py` 支持按资格配置批量动作，并为术语草稿的数量文案预留宽度。
- `tools/terminology/draft_view.py`、`effective_view.py`、`pagination_bar.py` 将批量动作接入分页底栏的等高槽，窄窗由溢出菜单复用现有回调。
- `workbench/step2.py`、`project_paging.py`、`selection_actions_bar.py` 将译名预览与工程读取错误接到表格底栏，读取错误优先，详情保留两段诊断。重新打开工程仍走现有键盘可达的工程操作。
- `workbench/widget.py`、`project_configuration_view.py` 在项目行安放等宽译名状态徽记，收起配置保持收起。顶部进度轨道区分未统计与零条。
- `paratranz/files_tab.py` 将文件传输进度与选择操作放在同一底栏行，保留进度启动和结束时的空间。`strings_tab.py`、`string_query_feedback.py` 用等高槽显示查询状态及取消／重登动作。
- `paratranz/string_detail_panels.py`、`string_detail_dialog.py` 固定 Key 与上下文行，详情显示原始多行值，「复制 Key」保留原始空白。
- `shell/file_desk_view.py` 将图例、统计错误和重试操作放入左侧状态槽，固定工作台入口。`dialogue/view.py` 为六种确认文案统一预留宽度。
- `shell/start_center_projects.py`、`start_center_landing.py`、`start_center.py` 将工程打开与恢复状态移到项目标题同行。`main_window.py`、`coordinators/project_open_operation.py` 转发打开失败详情，保留到下次尝试。
- `shell/task_center.py` 固定任务列表和操作栏，暂停和继续共用一槽，停止独立，重试、恢复、结果和诊断经「更多」访问。
- `settings/center_layout.py`、`settings_dialog.py`、`workbench/_parse_config_dialog.py`、`translation_import_dialog.py` 使用紧凑反馈槽，长诊断在详情中保留。
- `tools/smart_assistant/conversation_presentation.py` 将待接纳计数合并到聊天头栏的任务按钮，显示至 99+，无障碍说明保留完整计数。

新增 `tests/ui/test_selected_layout_shift.py`。更新启动中心、文件台、任务中心、设置、解析校验、工作台、ParaTranz 查询、术语草稿与助手会话入口的现有回归断言。

## 验证

### Qt 几何

几何与既有布局组通过 59 项，其中新增的常规窗口和窄窗 14 pt 专项通过 28 项。助手的 480 px 窄窗和大计数回归位于会话入口测试内。任务中心的空格键详情回归校验原始多行文本可完整读取。

### 模块回归

工作台 253 项，对话编辑器 145 项，ParaTranz 主组 342 项及独立认证／批量操作组 80 项，壳层及设置 114 项均通过。聚焦复验覆盖工作台、启动中心和两个输入弹窗 115 项，ParaTranz 查询与几何 63 项，任务中心与无障碍 13 项，术语草稿、生效词库、编辑及分页 44 项，助手会话入口、布局与请求生命周期 65 项。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/test_selected_layout_shift.py tests/ui/test_layout_stability.py tests/ui/test_paratranz_layout_stability.py tests/ui/workbench/test_selection_actions_bar.py tests/ui/operations/test_operation_plan_layout_stability.py tests/ui/operations/test_sync_review_layout.py -q --tb=short

$tbWorkbenchTests = @(Get-ChildItem tests/ui -Filter 'test_*.py' | Where-Object { $_.Name -match 'workbench|^test_interaction_filters|^test_parse_dialog|^test_remote_target|translation_import' } | Select-Object -ExpandProperty FullName)
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/workbench tests/ui/characterization/test_workbench_contract.py $tbWorkbenchTests -q --tb=short -m 'not integration and not llm'

$tbDialogueTests = @(Get-ChildItem tests/ui -Filter 'test_dialogue*.py' | Select-Object -ExpandProperty FullName)
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider $tbDialogueTests -q --tb=short -m 'not integration and not llm'

$tbParaTests = @(Get-ChildItem tests/ui -Filter 'test_paratranz*.py' | Where-Object { $_.Name -notmatch 'account_refresh|async_lifecycle|auth|batch_stage|config_dialog|delete_confirmation|layout_stability' } | Select-Object -ExpandProperty FullName)
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider $tbParaTests tests/ui/test_string_detail_navigation.py -q --tb=short -m 'not integration and not llm'

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/test_task_center.py tests/ui/test_start_center_guided_project.py tests/ui/test_background_gui_operations.py tests/ui/test_shell_theme_migration.py tests/ui/test_file_desk_integration.py tests/ui/test_accessibility_contracts.py tests/ui/test_ui_settings_dialog.py tests/ui/test_settings_responsive_layout.py -q --tb=short -m 'not integration and not llm'

$tbParaAuthTests = @(Get-ChildItem tests/ui -Filter 'test_paratranz*.py' | Where-Object { $_.Name -match 'account_refresh|async_lifecycle|auth|batch_stage|config_dialog|delete_confirmation' } | Select-Object -ExpandProperty FullName)
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider $tbParaAuthTests -q --tb=short -m 'not integration and not llm'

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/terminology/test_term_editing.py tests/ui/tools/terminology/test_term_edit_context_change.py tests/ui/tools/terminology/test_draft_interactions.py tests/ui/tools/terminology/test_effective_browsing.py tests/ui/tools/terminology/test_manual_pagination.py tests/ui/tools/terminology/test_browsing_failures.py tests/ui/tools/terminology/test_workbench_simplification.py -q --tb=short --show-capture=no

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/smart_assistant/test_conversation_chrome.py tests/ui/tools/smart_assistant/test_conversation_layout.py tests/ui/tools/smart_assistant/test_request_lifecycle_panel.py -q --tb=short --show-capture=no

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/test_selected_layout_shift.py tests/ui/test_workbench_context_layout.py tests/ui/test_parse_dialog_feedback.py tests/ui/test_translation_import_dialog.py tests/ui/test_start_center_guided_project.py tests/ui/test_background_gui_operations.py tests/ui/workbench/test_workbench_ui_polish.py -q --tb=short --show-capture=no

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/test_task_center.py tests/ui/test_accessibility_contracts.py -q --tb=short

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/test_paratranz_string_query_recovery.py tests/ui/test_paratranz_query_context.py tests/ui/test_selected_layout_shift.py -q --tb=short

uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/smart_assistant/test_palette_surface_refresh.py tests/ui/tools/smart_assistant/test_message_chrome.py -q --tb=short -m 'not integration and not llm' --show-capture=no
```

工程和助手测试夹具在沙箱内创建 NTFS 硬链接遇到 `WinError 5`，相关分组使用获批的沙箱外临时目录复跑。额外将两个工具目录合跑时，消息悬停组出现一次失败，随后进程停在主题刷新组并手动中止。将相关用例拆组后通过，修复前源码和当前源码的 44 项对照子集均通过，未定位合跑异常的具体原因。Qt 与第三方库的既有弃用警告仍会出现。未执行全仓测试、真实 ParaTranz 联网、原生实窗多 DPI 人工验收和安装包构建。

### Ruff 和差异检查

```powershell
uv run --no-sync --offline --no-cache ruff check src tests --no-cache
uv run --no-sync --offline --no-cache ruff format --check src tests --no-cache
git -c core.safecrlf=false diff --check
```
