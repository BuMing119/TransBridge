# 左侧导航栏按方案 A（Win11 Fluent 精致风）重构视觉与对齐网格

2026-12-02 · unplanned / navigation-rail-polish · 001

重构主导航栏 `NavigationRail`、`NavigationButton` 与 `UpdateButton` 的布局网格、绘制层级与交互态配色：消除选中块未铺满宽度与 QSS `border-left + border-radius` 造成的弯钩伪影，对齐「检查更新」与常规导航项的图标纵轴，将主导航（40px）与底部辅助工具区（34px）通过细分隔线分层，并将 `ParaTranz` 入口图标统一为单色主题感知线性图标。

## 变更

- 修改 [tabler_icons.py](../../../../src/transbridge/ui/foundation/tabler_icons.py)：在 `_ICON_PATHS` 新增 `"paratranz"` 2px 圆角方框 `P` 单色线框 SVG 路径，使其随主题与选中态自动切换色值。
- 新增 [navigation_button.py](../../../../src/transbridge/ui/shell/navigation_button.py)：定义主导航与底部工具区共享的尺寸/边距网格常量（`NAV_RAIL_WIDTH = 160`、`NAV_ICON_LEFT = 12`、`NAV_TEXT_LEFT = 40` 等）、基于 `QPalette` 派生的悬停/按压/选中/分隔线色值辅助函数、`NavigationDivider` 细分隔线，以及自定义绘制的 `NavigationButton`（满宽铺开、中性悬停与主题蓝选中分离、居中 `3×18px` 独立圆角指示条、平滑透明度与状态过渡动画）。
- 修改 [update_button.py](../../../../src/transbridge/ui/shell/update_button.py)：复用 `navigation_button` 中的统一网格与状态色辅助函数，将 `UpdateButton` 高度调整为 `34px`、图标与文字左缘对齐 `12px / 40px`，默认采用与辅助区一致的次要文字色；在 `发现新版本` 状态展示柔和主题底色与右侧 `6×6px` 圆点提示，同时保留既有的旋转检查动画与 `sizeHint()` 稳定契约。
- 修改 [navigation_rail.py](../../../../src/transbridge/ui/shell/navigation_rail.py)：将导航栏宽度更新为 `160px`、拆分为独立间距的主导航区（`4px`）与底部工具区（`2px`），并在两区之间插入 `NavigationDivider`；`ParaTranz` 入口改用 `"paratranz"` 单色线框图标（保留 `_ui_asset_path` 与 `_outlined_asset_icon` 以兼容现有缩放测试）。
- 修改 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：更新 `QFrame#tbNavigationRail`、`QFrame#tbNavigationDivider`、`QToolButton[tbNavItem="true"]` 与 `QToolButton[tbNavIntent="true"]` 的 QSS 规则，移除 `border-left` 边框弯钩并统一双层尺寸与悬停/选中色板映射（全程使用 `palette(...)` 语义角色）。
- 修改 [test_modern_workbench_visual_shell.py](../../../../tests/ui/test_modern_workbench_visual_shell.py)：将 `test_navigation_renders_visible_bordered_paratranz_brand_icon` 更新为验证单色 `"paratranz"` 主题图标的普通/激活双态输出与透明背景。
- 新增 [test_navigation_rail_visual_polish.py](../../../../tests/ui/test_navigation_rail_visual_polish.py)：在浅色与深色双主题下回归验证 160px/139px 满宽对齐、40px/34px 双层高度与分隔线可见性、独立 `3×18px` 指示条无弯钩伪影、`UpdateButton` 与 `NavigationButton` 图标纵轴一致及新版本圆点提示、底部按钮平滑悬停过渡。

## 验证

以下 61 项相关 UI 与主题/可访问性测试全部通过（使用 Qt 离屏平台与会话临时 `LOCALAPPDATA` 目录）：

```powershell
$env:LOCALAPPDATA = "C:\Users\admin\.gemini\antigravity\brain\433b57ad-4889-4387-9c7e-ff92e17a7532\scratch\localappdata"
.venv\Scripts\python.exe -m pytest tests/ui/test_navigation_rail_visual_polish.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_navigation_raster_scaling.py tests/ui/test_update_button.py tests/ui/test_update_controller.py tests/ui/foundation/test_visual_style.py tests/ui/foundation/test_accessibility_theme_matrix.py tests/ui/test_accessibility_contracts.py -q --disable-warnings
```

静态检查、格式检查与补丁空白检查全部通过（`ruff format --check` 覆盖 2853 个文件）：

```powershell
.venv\Scripts\python.exe -m ruff check --no-cache src tests
.venv\Scripts\python.exe -m ruff format --check --no-cache src tests
git diff --check -- src/transbridge/ui/foundation/tabler_icons.py src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/shell/navigation_button.py src/transbridge/ui/shell/navigation_rail.py src/transbridge/ui/shell/update_button.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_navigation_rail_visual_polish.py
```

使用 PyQt6 `offscreen` 渲染了浅色/深色主题下 `NavigationRail` 多页面与 `发现新版本` 状态的组合预览图并目测检查，确认无裁切、无弯钩伪影且全栏图标与指示条位置一致（注：`offscreen` 插件下未加载中文字体仅作几何/配色/图标核验，随后对 `NavigationButton.paintEvent` 调整了焦点框与指示条绘制顺序并重跑上述全部测试与检查）。

## 遗留项

未运行全仓测试套件与真实 Windows 桌面交互式窗口目测（`offscreen` 模式下中文字符以占位方框显示，实际字形间距需在桌面启动应用时复核）。
