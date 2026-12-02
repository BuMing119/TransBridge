# 工作台词条表改用「字段」列、平铺行背景与左侧状态色条

2026-12-02 · unplanned / workbench-ui-polish

调整标准工作台词条表的信息密度与视觉呈现：移除最右侧 `类型 / 状态` 胶囊列中的中文分类与文字状态后缀，改为只展示 ESP/ESM 解析出的原始记录字段代码（如 `FLOR:RNAM`、`INFO:NAM1`），列标题命名为「字段」并移至 `Key` 与 `原文` 之间（避免与自定义 `标签` 列重名）；关闭隔行斑马纹，改以 1px 浅分隔线配合 7 种 ParaTranz 状态的极浅整行底色与行最左侧 3px 实色状态条呈现翻译状态，并在顶部状态筛选按钮旁增加对应色点图例。

## 文件变更

- 新增 [stage_row_palette.py](../../../../src/transbridge/ui/workbench/stage_row_palette.py)：定义 `StageRowStyle`、`FieldBadgeStyle`、`TableStagePalette`、`stage_palette_for_scheme` 与 `is_dark_theme_snapshot`，集中管理浅色/深色两套 7 状态整行底色、左侧 3px 状态条、已隐藏弱化文字、半透明中性字段徽章及行底部分隔线配色（未翻译 `0` 无整行染色；已翻译 `1` 浅蓝 `#EFF6FF` / `#3B82F6`、深色 `#1B2838` / `#60A5FA`；有疑问 `2` 浅琥珀 `#FFF7E0` / `#D97706`、深色 `#31281B` / `#FBBF24`；已检查 `3` 浅青 `#ECFAFB` / `#0891B2`、深色 `#182D32` / `#22D3EE`；已审核 `5` 浅绿 `#EDFBF2` / `#16A34A`、深色 `#1A2E25` / `#4ADE80`；已锁定 `9` 浅红 `#FEF0F0` / `#DC2626`、深色 `#331F22` / `#F87171`；已隐藏 `-1` 浅灰 `#F3F5F8` / `#94A3B8` + `#64748B` 文字、深色 `#252931` / `#64748B` + `#8591A0` 文字）。
- 修改 [translation_cell_text.py](../../../../src/transbridge/ui/workbench/translation_cell_text.py)：新增 `entry_field_code(entry)`，截取 `entry.context` 中 `|` 前的 `XXXX:YYYY` 字段标识。
- 修改 [translation_table_columns.py](../../../../src/transbridge/ui/workbench/translation_table_columns.py)：将 `COL_CONTEXT` 调整至 `COL_KEY`（3）之后、`COL_ORIGINAL`（5）之前，新列序为 `COL_CHECK=0, COL_INDEX=1, COL_MARK=2, COL_KEY=3, COL_CONTEXT=4, COL_ORIGINAL=5, COL_TRANSLATION=6`。
- 修改 [translation_model.py](../../../../src/transbridge/ui/workbench/translation_model.py)：将 `_HEADERS` 更新为 `("", "#", "标签", "Key", "字段", "原文", "译文")`；`COL_CONTEXT` 的 `DisplayRole` 返回 `entry_field_code(entry)` 并居中对齐，`ToolTipRole` 展示完整字段/上下文、中文分类、文字状态及译名方案提示，`AccessibleDescriptionRole` 返回文字状态与术语提示。
- 修改 [translation_table.py](../../../../src/transbridge/ui/workbench/translation_table.py)：在 `_configure` 中关闭隔行变色（`setAlternatingRowColors(False)`），将 `COL_CHECK` 设为 32px、`COL_CONTEXT` 设为 `Interactive` 104px；在 `_on_header_context_menu` 中将右键开关项改为 `"显示字段列"`。
- 修改 [translation_table_sorting.py](../../../../src/transbridge/ui/workbench/translation_table_sorting.py)：将 `COL_CONTEXT` 排序键由中文分类改为 `(entry_field_code(entry).casefold(), entry.stage)`，同步更新表头排序提示。
- 修改 [translation_table_delegate.py](../../../../src/transbridge/ui/workbench/translation_table_delegate.py)：在 `TranslationThemeDelegate` 中接入 `TableStagePalette`，支持整行状态底色（未选中时直接铺底，选中时保留主题高亮色并在 `COL_CHECK` 左侧叠加绘制 3px 实色状态条）、1px 行底分隔线、`STAGE_HIDDEN` 弱化文字（保留 `HighlightedText`）、等宽中性半透明「字段」徽章，以及 `row_background_color` / `accent_bar_color` 查询接口。
- 修改 [workflow_actions_view.py](../../../../src/transbridge/ui/workbench/workflow_actions_view.py) 与 [step2.py](../../../../src/transbridge/ui/workbench/step2.py)：为 `StatisticsSummaryView` 接入 `theme_view`，通过 `_legend_dot_icon` 为 `"untranslated"`（空心灰环）、`"review"`（琥珀实点）、`"completed"`（蓝实点）添加 8×8 图例色点，并在 `_sync_button_widths` 中计入图标宽度。
- 修改 [test_workbench_ui_polish.py](../../../../tests/ui/workbench/test_workbench_ui_polish.py)、[test_workbench_theme_migration.py](../../../../tests/ui/test_workbench_theme_migration.py)、[test_modern_workbench_visual_shell.py](../../../../tests/ui/test_modern_workbench_visual_shell.py)、[test_accessibility_contracts.py](../../../../tests/ui/test_accessibility_contracts.py)、[test_translation_table_sorting.py](../../../../tests/ui/test_translation_table_sorting.py)、[test_step2_incremental_rendering.py](../../../../tests/ui/test_step2_incremental_rendering.py) 与 [test_translation_reset.py](../../../../tests/ui/test_translation_reset.py)：同步新的列序、「字段」表头、Tooltip/无障碍状态、字段排序预期，并新增 7 种状态浅/深色渲染像素回归测试（含选中行状态条保留）与筛选图例圆点测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_workbench_theme_migration.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_accessibility_contracts.py tests/ui/test_translation_table_sorting.py tests/ui/test_translation_table_model.py tests/ui/test_translation_table_reading.py tests/ui/test_entry_refresh.py tests/ui/test_step2_incremental_rendering.py tests/ui/test_translation_reset.py tests/ui/foundation/test_visual_style.py -q
.venv\Scripts\python.exe -m pytest tests/ui/workbench/ -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 聚焦工作台 UI 回归套件（11 个测试文件共 133 项）：全部通过（`133 passed`），包含浅色/深色 7 状态像素级渲染及选中行色条断言、`10k` 行切换性能预算（`<= 0.250s`）与样式表无 hex 校验。
- `tests/ui/workbench/` 全目录（99 项）：95 项通过；`test_profile_variant_save.py` 中 4 项在沙箱内因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 失败。
- `ruff check src tests` 与 `ruff format --check src tests`（2851 个文件）：全部通过。
- 未完成项与环境说明：
  - 可选辅助技能 `pyqt-widgets` 与 `pyqt-styling` 在当前环境不可访问，未加载使用，本次沿用仓库现有 `ThemeService` 与 `TranslationThemeDelegate` 模式实现。
  - `tests/ui/test_dialogue_editor.py` 中 1 项与 `tests/ui/foundation/test_accessibility_theme_matrix.py` 中 3 项因同上沙箱 `storage-location.json` `PermissionError` 未能在沙箱内通过（两文件中不依赖该文件的其余测试均通过，且未在最后一行格式微调后重跑）。
  - UI 测试运行于 Qt `offscreen` 平台，实机桌面窗口的视觉观感与鼠标悬停反馈仍建议本地启动确认。
