# 修复导航按钮悬停变黑、选中闪灰和高 DPI 像素取样

2026-12-02 · unplanned / navigation-rail-polish · 002

在[导航栏视觉调整](2026-12-02-001-fluent-navigation-rail-plan-a.md)的离屏验证中，浅色主题下「设置」悬停时呈近黑色，切换到 ParaTranz 页时选中背景会短暂变灰。150% 缩放下另有四项断言因取样位置偏移而失败。

## 变更

- 修改 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py) 的导航按钮 QSS，移除会改写按钮调色板的背景声明。自绘按钮从主题表面色派生悬停和按压背景。
- 修改 [navigation_button.py](../../../../src/transbridge/ui/shell/navigation_button.py) 的 `NavigationButton.paintEvent`，依次绘制中性交互背景与选中背景。每层由 Qt 按动画透明度合成一次，消除了中间帧重复乘透明度导致的变暗。
- 更新 [test_navigation_rail_visual_polish.py](../../../../tests/ui/test_navigation_rail_visual_polish.py)。指示条、按钮圆角、图标位置和更新圆点均按截图设备像素比取样。浅深主题下增加了悬停终点与选中中间帧的颜色断言，采样点位于导航栏截图中的按钮留白处。

## 验证

修复绘制前，150% 缩放下两种主题的悬停色和选中中间帧断言均失败。修复后，浅色「设置」悬停色为 `#F0F2F3`，ParaTranz 选中动画在 0、36、180 毫秒分别测得 `#FFFFFF`、`#F4F7FE`、`#E7EEFD`。深色主题对应三帧为 `#20242B`、`#242C36`、`#293542`。

- Qt 离屏模式下分别设置 `QT_SCALE_FACTOR` 为 `1`、`1.25`、`1.5`、`2`，运行 `uv run --offline --no-sync --no-cache pytest tests/ui/test_navigation_rail_visual_polish.py -q --disable-warnings`，每档 10 项通过。200% 的一次并行运行遇到 Windows 异常 `0xc0000008`，单独复跑同一命令通过。
- 默认缩放下，以临时 `LOCALAPPDATA` 和 Qt 离屏平台运行以下扩展回归，139 项全部通过。

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/test_navigation_rail_visual_polish.py `
    tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_navigation_raster_scaling.py `
    tests/ui/test_update_button.py tests/ui/test_update_controller.py tests/ui/test_paratranz_navigation_flow.py `
    tests/ui/test_desktop_task_navigation.py tests/ui/test_accessibility_contracts.py `
    tests/ui/foundation/test_tabler_icons.py tests/ui/foundation/test_visual_style.py `
    tests/ui/foundation/test_accessibility_theme_matrix.py tests/ui/foundation/test_icon_cache.py -q --disable-warnings
```

- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 与 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 均通过，格式检查覆盖 2853 个文件。

## 验证范围

本次验证覆盖相关 UI 的离屏绘制与交互，未运行全仓测试或实机多显示器目测。
