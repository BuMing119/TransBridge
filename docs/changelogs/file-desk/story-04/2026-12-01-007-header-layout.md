# 应用顶栏的菜单、模式与账号

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

标准模式在顶栏左端显示「≡ 菜单」。窗口标题栏显示产品名称。两种模式的切换按钮和账号入口共同靠右排列，展开主菜单和切换模式时位置固定。

`file_desk_controller.py` 将模式和现有账号控件放入同一个菜单栏右侧布局。`workspace_mode_switch.py` 直接使用按钮组外框，移除重复的品牌标签。`control_visual_style.py` 移除该标签的样式。`progressive_menu_bar.py` 为折叠菜单加上文字。

`test_file_desk_integration.py` 验证 540 和 1024 逻辑像素宽的顶栏，检查左右次序以及展开菜单和往返切换时的位置。`test_main_window_shell.py` 验证入口文字和原有菜单交互。另用应用主题离屏渲染真实主窗口，对照两个模式的顶栏截图。

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_file_desk_integration.py tests/ui/test_main_window_shell.py --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

27 项相关测试通过，全仓 Ruff 及格式检查通过。本轮验证针对源码与 Qt 主窗口，未运行全量测试或制作安装包。
