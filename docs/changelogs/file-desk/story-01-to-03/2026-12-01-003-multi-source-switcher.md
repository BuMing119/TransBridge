# 简易模式同工程多文件切换与最近文件二级子菜单

2026-12-01 · [简易模式文件工作台，S01 至 S04](../../../../plans/file-desk/plan.md)

按方案 C 在不破坏简易模式单文件聚焦的前提下，为多文件工程补充紧凑的文件切换胶囊与「最近文件」二级子菜单直达能力，并修复导出副标题底部 1px 轻微裁切。

## 目录概览与状态扩展

- `src/transbridge/application/projects/recent_catalog.py`：`ProjectCatalogEntry` 新增 `sources: tuple[tuple[str, str], ...] = ()`。
- `src/transbridge/persistence/project_store/catalog.py`：`_with_overview` 复用现有 `project_source` 联表查询一并读取 `ps.namespace` 与 `s.name`，按 `ps.ordinal` 顺序填充 `sources`。
- `src/transbridge/ui/shell/start_center.py` 与 `src/transbridge/ui/shell/start_center_directory.py`：`RecentProjectViewState` 与 `StartCenterDirectorySnapshot.project_rows` 透传 `sources`。

## 视图、样式与控制器

- `src/transbridge/ui/foundation/file_desk_style.py`：新增 `QPushButton#fileDesk_source_switcher` 紧凑胶囊与菜单指示器样式，并为 `QLabel[fileDeskCardDetail="true"]` 增加 `padding-bottom: 2px;`。
- `src/transbridge/ui/shell/file_desk_widgets.py`：新增 `FileDeskSourceChoice`、`populate_source_switcher` 与 `populate_recent_menu`，单文件工程保持平铺项，多文件工程自动生成二级子菜单。
- `src/transbridge/ui/shell/file_desk_view.py`：`FileDeskState` 新增 `active_source_id`、`project_title`、`project_sources`；`FileDeskView` 新增 `source_slot_requested`、`recent_source_requested` 信号及主文件卡标题旁 `1 / N ▾` 切换按钮（单文件隐藏、多文件显示）。
- `src/transbridge/ui/shell/file_desk_controller.py`：新增 `_slot_display_name`、`_find_slot_key`、`activate_project_slot` 与 `open_recent_source`；同工程内直接通过 `context.activate_slot` 零延迟切换，跨工程打开后自动定位到所选来源。

## 测试与验证

- 更新并扩展 `tests/persistence/project_store/test_catalog_overviews.py`、`tests/ui/test_file_desk_view.py`、`tests/ui/test_file_desk_integration.py`。
- 静态检查（沙箱内）：`.venv\Scripts\ruff.exe check src tests` 与 `.venv\Scripts\ruff.exe format --check src tests` 通过（2840 files already formatted）；`git diff --check` 无空白行尾问题。
- 回归测试（`BypassSandbox: true`，因 `publish_project` 使用 `os.link()` 在 Windows AppContainer 沙箱内受 `WinError 5` 限制）：`.venv\Scripts\pytest.exe tests/persistence/project_store/test_catalog_overviews.py tests/ui/test_file_desk_view.py tests/ui/test_file_desk_actions.py tests/ui/test_file_desk_source.py tests/ui/test_file_desk_integration.py tests/ui/test_file_desk_reference_modes.py tests/ui/test_file_desk_translation_roundtrip.py tests/ui/test_start_center_directory.py -q`，47 项全部通过。
- 离屏渲染检查（`QT_QPA_PLATFORM=offscreen`）：核验含 `1 / 4 ▾` 切换器的浅色桌面（980×760）与窄屏（380×780）截图，确认胶囊位置、文件名省略及 `XT / EET / ParaTranz` 底部无裁切。
- 遗留与限制：无（`pyqt-widgets`/`pyqt-styling` 辅助技能环境限制同前，未运行全仓库全量 pytest）。
