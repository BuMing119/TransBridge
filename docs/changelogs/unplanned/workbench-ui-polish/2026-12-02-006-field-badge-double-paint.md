# 修复工作台「字段」列文字重影

2026-12-02 · unplanned / workbench-ui-polish · 006

验证[字段列与状态行配色变更](2026-12-02-005-workbench-table-field-column-and-stage-row-colors.md)时发现，关闭徽章绘制后，单元格中仍能看到字段代码。以 `FLOR:RNAM` 为例，Qt 离屏图像与同状态空字段的对照图像仍有 196 个内部像素不同。默认委托会在绘制前从模型重新取回文字，半透明徽章随后在其上叠画同一段文字。

## 变更

- 修改 [translation_table_delegate.py](../../../../src/transbridge/ui/workbench/translation_table_delegate.py) 的 `TranslationThemeDelegate.paint`。字段列先保留字段代码并清空样式选项中的文字，再调用控件样式的 `drawControl(CE_ItemViewItem)` 绘制单元格，最后由 `_paint_field_badge` 绘制字段代码一次。
- 在 [test_workbench_ui_polish.py](../../../../tests/ui/workbench/test_workbench_ui_polish.py) 新增 `test_field_text_is_drawn_only_by_the_badge`。测试比较同一翻译状态下有字段与空字段的离屏图像。正常绘制时两图不同，临时关闭徽章后两图应逐像素相同。

## 验证

修复前，新增回归在关闭徽章后的图像相等断言处失败。修复后，同一命令通过。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/workbench/test_workbench_ui_polish.py::test_field_text_is_drawn_only_by_the_badge -q --disable-warnings
```

使用项目虚拟环境的 `python -m pytest` 运行以下扩展用例。两轮均使用 Qt 离屏平台和临时的 `LOCALAPPDATA`，每轮 258 项，257 项通过，1 项超过性能阈值。

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/workbench `
    tests/ui/test_accessibility_contracts.py tests/ui/test_modern_workbench_visual_shell.py `
    tests/ui/test_step2_incremental_rendering.py tests/ui/test_translation_reset.py `
    tests/ui/test_translation_table_sorting.py tests/ui/test_workbench_theme_migration.py `
    tests/ui/test_translation_table_model.py tests/ui/test_translation_table_reading.py `
    tests/ui/test_entry_refresh.py tests/ui/foundation/test_visual_style.py `
    tests/ui/foundation/test_accessibility_theme_matrix.py tests/ui/test_dialogue_editor.py -q --disable-warnings
```

以下三项检查均通过，Ruff 格式检查覆盖 2851 个文件。

```powershell
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check -- src/transbridge/ui/workbench/translation_table_delegate.py tests/ui/workbench/test_workbench_ui_polish.py
```

## 遗留项

[万行表格主题切换测试](../../../../tests/ui/test_workbench_theme_migration.py) 的上限为 250 毫秒。两轮整组运行分别测得 282 和 279 毫秒。在内存中恢复修复前的绘制逻辑，排除新增测试并按相同顺序运行，也测得 295 毫秒。修复后单独运行以下用例通过。此次验证限于相关 UI 回归，未运行全仓测试或实机桌面目测。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_workbench_theme_migration.py::test_10k_model_rows_switch_theme_without_model_rebuild -q --disable-warnings
```
