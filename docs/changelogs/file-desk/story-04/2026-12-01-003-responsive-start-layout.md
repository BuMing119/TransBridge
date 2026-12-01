# 标准开始页的工程布局与列表高度

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

- `start_center_landing.py` 将当前工程卡和工程列表放在左栏，右栏顶部提供新建入口。「继续翻译」放在当前工程的文件信息下方。窄窗口依次展示当前工程、工程列表和新建入口。
- `start_center_projects.py` 根据实际行高和工程数量计算列表的首选高度，Qt 布局按可用空间收缩列表。工程较少时按内容收起，窗口足够高时可以直接看到第七个及以后的工程。
- `test_layout_stability.py` 检查两栏对齐及窄窗口下各区的位置。`test_start_center_responsive_layout.py` 验证十个工程在大窗口全部可见、缩短窗口仍能滚到最后一项、目录刷新为两个工程后列表能收起。

验证命令

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_start_center_responsive_layout.py tests/ui/test_layout_stability.py tests/ui/test_start_center_guided_project.py tests/ui/test_start_center_directory.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_window_isolation.py tests/ui/test_start_center_draft_focus.py tests/ui/test_start_center_multi_plugin.py tests/ui/test_file_desk_integration.py tests/ui/test_main_window_shell.py --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

98 项回归通过。Ruff 和 Git 空白检查通过。使用示例工程目录对浅色主题下的实际 Qt 开始页做了离屏截图复核。本次未运行全量测试或制作安装包。遗留项无。
