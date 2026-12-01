# 安装包翻译入口归入「翻译」菜单

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

开始页右栏只保留新建工程的操作。需要翻译安装向导时，从标准模式的「翻译」菜单打开「翻译 FOMOD 安装包…」，无需先打开工程。

- `start_center_landing.py` 移除「工具」标题、FOMOD 按钮和对应的启用逻辑。`start_center.py`、`start_center_controller.py` 移除这一路径的信号、转发和分派。
- `action_catalog.py` 更新现有 `publish.fomod` 动作的标签，`messages.pot` 同步菜单文案。原菜单回调继续打开 `FomodPanel`。
- `test_start_center_guided_project.py` 核对开始页的操作和标题，`test_start_center_primary_contrast.py` 用新建工程按钮验证主题图标。`test_file_desk_integration.py` 从空工程状态触发真实菜单，验证模态窗口类型和关闭后的页面。
- [FR28.1](../../../requirements.md#fr28开始中心启动-hub) 及 S04 计划同步更新入口位置。

验证命令：

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_start_center_guided_project.py tests/ui/test_file_desk_integration.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_main_window_shell.py tests/ui/test_start_center_responsive_layout.py tests/ui/tools/test_fomod_form_flow.py tests/ui/test_safe_drop_router.py --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

98 项通过，1 项拖放符号链接用例因环境无法创建符号链接而跳过。Ruff 和 Git 空白检查通过。本轮验证桌面入口及已有工具表单，未运行全量测试或制作安装包。
