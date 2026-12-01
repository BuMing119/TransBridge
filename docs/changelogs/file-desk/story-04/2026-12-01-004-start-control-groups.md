# 桌面开始页的工程列表与新建按钮组

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

- `start_center_landing.py` 分别限制目录区和新建按钮组的宽度。两个新建入口共用一张卡片，整行可点击，首次使用时收起隐藏入口的分隔线。
- `start_center_projects.py` 用列表委托绘制行间分隔线，默认行高至少 34 个逻辑像素，较大字体可以撑高行。最后一项由列表边框收边。
- `visual_style.py` 使用主题调色板绘制列表边框、背景、悬停态和按钮分隔线。新建按钮的默认高度为 56 个逻辑像素。
- `test_start_center_responsive_layout.py` 增加控件实际尺寸验证和首次使用时按钮组的收起验证。

在同一浅色主题下，以 1120 × 700 的实际 Qt 开始页和七个示例工程做离屏对比。目录宽度由 621 变为 440，单行由 37 变为 34。新建区域宽度由 311 变为 220，每个按钮由 38 增高至 56。尺寸以逻辑像素计。

验证命令

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_start_center_responsive_layout.py tests/ui/test_layout_stability.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_guided_project.py tests/ui/test_start_center_window_isolation.py tests/ui/test_file_desk_integration.py tests/ui/test_main_window_shell.py --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

79 项相关测试通过。Ruff 和 Git 空白检查通过。本轮未运行全量测试或制作安装包。遗留项无。
