# 工作台 QA 第一批修复

2026-12-02 · maintenance/ui-workflow-chain-closure · 基线 `cd518331`

- **主题切换**。两个样式编译器 `start_center_style.py`、`file_desk_style.py` 通过调色板生成相同的全局 QSS。卡片保留渐变，主按钮和品牌图标使用纯强调色。`translation_progress_legend.py` 统一绘制阶段图例，`file_desk_view.py`、`start_current_project.py`、`start_translation_progress.py` 共用阶段颜色，`start_project_row.py` 从当前调色板取得图标底色。`test_visual_style.py` 和 `test_start_translation_progress.py` 覆盖双向换肤、实际像素和图例。万行工作台契约及 shell 源码颜色检查通过。
- **连续审核**。`dialogue/controller.py` 分辨索引预览和最终结果。最终结果为空时回到记录视图，并刷新导航与草稿。`test_dialogue_continuous_review.py` 用真实 RACE 插件验证首条提交、下一条、返回再编辑，以及索引加载期间记录移除。
- **分类上传**。`categorized_upload_dialog.py` 在异步读取结束时依次处理改选、主动取消和真正的失败。`test_categorized_upload_dialog.py` 包含 A 抛取消异常后自动加载 B，以及主动取消后停止两条路径。
- **AI 翻译范围**。`file_desk_actions.py`、`tool_windows.py`、`workbench/widget.py`、`ai_translator_window.py` 将来源及预设传到 AI 窗口初始化，延期打开也保留参数。`test_file_desk_actions.py`、`test_file_desk_integration.py` 验证两个工作台入口生成的实际候选词条。
- **外置 Strings**。`file_desk_source.py`、`project_store/catalog.py` 共同定位工程及来源。`plugin_localized_sources.py`、`source_extraction.py`、`source_fields.py`、`project_store/archive_native.py` 记录和校验每个实际选用的 loose 表或 BSA 成员的格式、存储类型和 SHA-256。只存摘要即可在重新打开时检测内容变化，无需在工程中保留游戏文件。`localized_resources.py`、`source_hydration_cache.py` 共用路径授权，`write_inputs.py` 的精确匹配用于核对旧工程。`test_file_desk_source.py` 验证新建、复用、旧译文、多个候选来源和授权。旧库没有伴随文件摘要，只能核对已保存的原文、上下文和 String ID。旧表发生字节变化但解析结果完全相同时，旧库无法追溯这类变化。

## 验证

以下两组 pytest 共通过 304 项。使用真实临时 SQLite 工程、本地插件与 Qt 窗口，未发起线上 ParaTranz 或 LLM 请求。

```powershell
$targets = @(
    'tests/ui/foundation/test_visual_style.py'
    'tests/ui/foundation/test_theme_service.py'
    'tests/ui/test_workbench_theme_migration.py'
    'tests/ui/test_shell_theme_migration.py'
    'tests/ui/test_start_center_primary_contrast.py'
    'tests/ui/test_file_desk_view.py'
    'tests/ui/test_dialogue_continuous_review.py'
    'tests/ui/test_dialogue_lazy_index.py'
    'tests/ui/test_dialogue_paged_first_use.py'
    'tests/ui/test_dialogue_draft_focus.py'
    'tests/ui/test_dialogue_quest_search.py'
    'tests/ui/test_dialogue_reopen.py'
    'tests/integration/gui/test_project_dialogue_catalog_reopen.py'
    'tests/ui/operations/test_categorized_upload_dialog.py'
    'tests/ui/test_file_desk_actions.py'
    'tests/ui/test_file_desk_integration.py'
    'tests/ui/tools/test_ai_project_task_scope.py'
    'tests/ui/tools/test_ai_task_empty_source.py'
    'tests/ui/ux/test_current_user_journeys.py'
    'tests/ui/test_file_desk_source.py'
    'tests/application/test_source_reference_preflight.py'
    'tests/parser/test_localized_capture_boundaries.py'
    'tests/persistence/project_store/test_source_references.py'
    'tests/integration/bootstrap/test_project_source_reference_lifecycle.py'
    'tests/persistence/v2/test_project_archive.py'
    'tests/persistence/project_store/test_source_extraction.py'
    'tests/persistence/project_store/test_archive.py'
    'tests/parser/test_localized_resource_capture.py'
    'tests/contracts/io/test_bsa_source_leases.py'
)
uv run --offline --no-sync --no-cache pytest -q -rs -o addopts= --tb=short @targets
$additional = @(
    'tests/ui/test_start_translation_progress.py'
    'tests/ui/foundation/test_components.py'
    'tests/contracts/ui/test_theme_provider_contract.py'
    'tests/ui/tools/test_ai_translator_story08.py'
    'tests/ui/characterization/test_ai_translator_contract.py'
)
uv run --offline --no-sync --no-cache pytest -q -o addopts= --tb=short @additional
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

两组分别通过 261 项与 43 项。全库 Ruff 检查、格式检查和 Git 空白检查通过。扩大回归另复现两项既有失败：对话排序助手测试预期编辑后的阶段为 0、实际为 1，帮助菜单三个文案缺少本地化模板条目。未运行全仓 pytest。

## 主题切换耗时

按原 QA 的 48 行工作台和多个工具窗口离屏测量。每轮预热浅色和深色各一次，再交替切换 8 次，计入应用主题偏好和处理 Qt 事件的耗时。历史窗口前基线 `fa44e871` 两轮中位数为 0.18–0.66 秒。

最终版本在两个独立进程中的中位数分别为 176.35 毫秒、191.11 毫秒。合并 16 次的中位数为 180.77 毫秒，全局 `QApplication.setStyleSheet` 调用为 0 次。
