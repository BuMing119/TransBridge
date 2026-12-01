# 标准开始页改为单栏

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

`start_center_landing.py` 将当前工程和本地工程目录放进居中、最大宽度 680 逻辑像素的一列。右上角使用 Qt 分体按钮，主体从文件建项，箭头菜单可创建空工程。首次使用时主区域显示「选择源文件」。建项继续沿用原有信号、禁用条件和草稿流程。`start_center.py` 删除已撤下控件的引用。`visual_style.py` 更新分体按钮和列表表面样式，列表用行间分隔线收尾。

布局、引导建项和主题测试更新了控件断言。新增实际点击分体按钮主体及箭头菜单的验证，缩放覆盖 360 至 1920 逻辑像素。使用七个示例工程对实际 Qt 开始页做离屏截图复核。

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_start_center_responsive_layout.py tests/ui/test_layout_stability.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_guided_project.py tests/ui/test_start_center_window_isolation.py tests/ui/test_file_desk_integration.py tests/ui/test_main_window_shell.py --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

79 项相关回归及静态检查通过。本轮未运行全量测试或制作安装包。
