# 标准开始页工程概览与建项入口

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

按用户提供的 `mod.html` 重做桌面 Qt 开始页。宽窗口采用约 2∶1 的双栏，窄窗口改为上下排列。当前工程、其他本地工程和新建入口各自成组。

- `start_center_landing.py` 组合页首、工程区及右栏。`start_current_project.py` 展示活动文件的翻译进度和已保存工程的更新时间。`start_page_actions.py` 与 `main_window.py` 连接工程目录、工作台配置和全局主题偏好。
- `start_center_projects.py` 增加本地搜索和匹配计数。`start_project_row.py` 绘制来源、统计、更新日期与完成比例，保留原生列表的键盘与鼠标交互。
- `start_creation_panel.py` 提供两种建项入口与插件拖放区。`drop_binding.py` 按入口的启用状态处理拖放，沿用原有本地文件确认流程。
- `recent_catalog.py`、`project_store/catalog.py` 为开始页提供只读工程摘要。`start_center_directory.py` 在后台读取目录与当前来源的统计。`start_center_controller.py` 和 `start_center.py` 投递视图状态并校验活动来源修订。工程存储格式沿用现有版本。
- `start_center_style.py` 和 `start_creation_style.py` 由 `visual_style.py` 编译，图标使用 `tabler_icons.py`。浅色与深色均使用应用主题。

实际 Qt 控件采用示例数据做浅色与深色截图验收。真实主窗口集成用例验证了活动工程、目录定位、配置面板及双向模式切换。其他定向回归覆盖目录统计、搜索、拖放、布局、键盘和主题。

```powershell
uv run --offline --no-sync --no-cache pytest -q tests/ui/test_start_center_responsive_layout.py tests/ui/test_layout_stability.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_guided_project.py tests/ui/test_start_center_window_isolation.py tests/ui/test_file_desk_integration.py tests/ui/test_main_window_shell.py tests/ui/test_start_center_directory.py tests/ui/test_start_project_search.py tests/ui/test_start_creation_panel.py tests/ui/test_safe_drop_router.py tests/ui/test_safe_drop_binding.py tests/ui/test_start_center_multi_plugin.py tests/ui/test_start_center_draft_focus.py tests/persistence/project_store/test_catalog_overviews.py tests/persistence/v2/test_project_catalog.py tests/integration/bootstrap/test_project_catalog_composition.py
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

相关测试 152 项通过。当前 Windows 环境无法创建测试所需的符号链接，跳过 1 项。全仓 Ruff 检查和格式检查通过。本轮验证范围为工作区源码，未运行全量测试或制作安装包。
