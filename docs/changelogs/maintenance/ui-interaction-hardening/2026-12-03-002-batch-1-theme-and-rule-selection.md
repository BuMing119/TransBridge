# UI 统一性审查 Batch 1

2026-12-03 · 归属 `maintenance/ui-interaction-hardening`

## 本批修复

- `src/transbridge/ui/tools/smart_assistant/skill_launcher.py` 中的 `SkillLaunchDialog` 改用统一输入框、主次按钮和次级文字样式。打开的编辑器从应用继承当前主题，切换主题时保留同一个文档、光标、选区和焦点。
- `src/transbridge/ui/tools/ai_translator/_rule_editor_widget.py` 中的 `_RuleEditorWidget` 根据真实选区更新上移、下移和删除按钮。移动处理函数分别校验首末行及当前行是否选中，防止清空选区后索引被用来交换规则。多选时仍可移动当前已选行或批量删除选中行。
- `src/transbridge/ui/foundation/visual_style.py` 将 `::drop-down` 和 `::down-arrow` 两个选择器同时限定到 `tbCustomArrow`。Fusion 在下拉子控件的边框和宽度被接管后也可能省略原生箭头。普通及可编辑组合框现在由 Fusion 按当前调色板绘制箭头。
- `src/transbridge/ui/foundation/components/elided_combo_box.py` 的 `ElidedComboBox` 声明自绘箭头，并在绘制组合框本体时排除箭头子控件，继续按实际可用宽度省略长文字。
- `src/transbridge/ui/shell/navigation_button.py` 的 `NavigationButton.paintEvent` 直接使用强调色绘制选中指示条，通过画笔透明度叠加动画进度。绘制完成后恢复透明度，保留强调色本身的 alpha。

## 回归证据

- 更新 `tests/ui/tools/smart_assistant/test_skill_launch_design.py`。同一技能窗保留未提交的双行草稿，在浅色 → 深色 → 浅色之间切换，实测输入区底色等于主题底色，正文字形与底色的像素对比度至少为 4.5∶1。
- 更新 `tests/ui/tools/test_ai_rule_editor.py`。验证无当前行和保留当前行但已清空选区两种情况下，点击或直接调用移动、删除都保留规则顺序且不发出变更信号。另覆盖首末行、单行、多选、删除和移动后的优先级。
- 新增 `tests/ui/foundation/test_combo_indicators.py`。同一控件切换浅深主题后，按实际绘制的邻近底色检查至少 3∶1 的连通箭头像素，同时单独绘制 Qt 样式层。普通及可编辑组合框由原生层提供唯一箭头，长文本省略框和导出格式框的原生层没有可见箭头。
- 更新 `tests/ui/test_navigation_rail_visual_polish.py`。在浅色与深色主题下使用半透明强调色，校验动画中途指示条与底色的合成像素。`tests/ui/test_shell_theme_migration.py` 的源码扫描沿用原正则。

## 验证命令

在仓库根目录执行以下 PowerShell 命令。跨模块回归共 267 项通过，覆盖基础主题、导航、智能助手、AI 规则编辑、工作台、导出、设置及 ParaTranz 面板。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$suites = @(
    'tests/ui/foundation'
    'tests/ui/test_shell_theme_migration.py'
    'tests/ui/test_navigation_rail_visual_polish.py'
    'tests/ui/tools/smart_assistant/test_skill_launch_design.py'
    'tests/ui/tools/smart_assistant/test_theme_migration.py'
    'tests/ui/tools/smart_assistant/test_palette_surface_refresh.py'
    'tests/ui/tools/test_ai_rule_editor.py'
    'tests/ui/tools/test_mixed_default_rules.py'
    'tests/ui/tools/test_ai_translator_theme_migration.py'
    'tests/ui/tools/test_filter_popup_height.py'
    'tests/ui/operations/test_write_save_as.py'
    'tests/ui/workbench/test_workbench_ui_polish.py'
    'tests/ui/test_open_file_dialog.py'
    'tests/ui/test_settings_responsive_layout.py'
    'tests/ui/test_paratranz_panel_polish.py'
)
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-batch1-ui-qa-31207 @suites
```

另在 125%、150%、175% 和 200% 缩放下分别运行 7 项像素回归，四组均通过。

```powershell
$pixels = @(
    'tests/ui/foundation/test_combo_indicators.py'
    'tests/ui/test_navigation_rail_visual_polish.py::test_page_activation_blends_from_the_rail_surface'
    'tests/ui/tools/smart_assistant/test_skill_launch_design.py::test_open_skill_request_preserves_its_draft_and_painted_contrast_across_theme_switches'
)
foreach ($scale in '1.25', '1.5', '1.75', '2') {
    $env:QT_SCALE_FACTOR = $scale
    uv run --offline --no-sync --no-cache pytest -p no:cacheprovider -q @pixels
}
```

全库 `ruff check` 通过，格式检查确认 2864 个文件符合规范。

```powershell
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```

验证使用 Windows 上的 Qt offscreen 和应用默认的 Fusion 样式。真实显示器之间的 DPI 切换、系统高对比度模式及第三方主题仍需实机验证。
