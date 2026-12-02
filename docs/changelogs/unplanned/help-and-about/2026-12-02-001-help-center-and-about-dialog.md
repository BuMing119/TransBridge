# 重构「功能与术语帮助」与「关于 TransBridge」并补齐帮助菜单入口

2026-12-02 · unplanned / help-and-about

原有「关于 TransBridge」仅使用 `QMessageBox.about` 展示版本号和早期简介；「功能与术语帮助」虽定义了 12 个基础词条，但界面仅展示 3 个文本标签且没有搜索与目录切换入口，导致除默认打开词条外的其余帮助内容均无法浏览，且缺少大量现有核心功能的说明。本次重构补齐了分层速查帮助中心、结构化「关于」对话框以及帮助菜单中的检查更新入口与 `F1` 快捷键。

## 文件变更

- 新增 [context_help_topics.py](../../../../src/transbridge/ui/shell/context_help_topics.py)：定义 6 个分组 `HelpSection` 与 `build_default_help_topics()`，保留原有 12 个 `topic_id` 并补全入口位置、操作要点、注意与区分及关联主题，同时新增快速上手、标准/简易模式、拖放文件、命令搜索与快捷键、导入译文、更新源文件、文本编码、工作台编辑与复核、对话视图、翻译词典、历史检索、智能助手、项目术语库、译名方案、AI 术语定位、Embedding 检索、通用设置与软件检查更新等主题（共 30 项）。
- 修改 [context_help.py](../../../../src/transbridge/ui/shell/context_help.py)：扩展 `ContextHelpTopic`（新增 `section`、`entry_hint`、`steps`、`notes`、`related_topics` 默认字段），在 `ContextHelpCatalog` 中增加关联主题存在性校验、`all()`、`grouped()` 及扩展全文搜索排序，在 `ContextHelpController` 中提供 `all_topics()`、`grouped_topics()`、`topic()` 只读查询方法，保持无 Qt 依赖。
- 修改 [context_help_qt.py](../../../../src/transbridge/ui/shell/context_help_qt.py)：将 `ContextHelpPanel` 重构为左侧搜索框与分组目录、右侧可滚动速查详情区（含元信息、用途、何时使用、入口位置、操作要点、注意与区分、可点击相关主题按钮），保留既有无障碍属性与 `_purpose`/`_when` 垂直间距契约，支持列表导航不抢焦点及在搜索框/列表按 `Esc` 请求关闭，全量采用语义样式属性。
- 新增 [about_info.py](../../../../src/transbridge/ui/shell/about_info.py)：提供无 Qt 依赖的应用定位、支持格式、致谢与 GPLv3 许可摘要、`build_diagnostic_summary()` 环境摘要生成及兼容源码/PyInstaller/安装版路径的 `resolve_legal_document_path()` / `read_legal_document()`。
- 新增 [about_dialog.py](../../../../src/transbridge/ui/shell/about_dialog.py)：实现主题自适应的 `AboutDialog` 与只读双页签 `_LegalDocumentsDialog`（展示 `NOTICE` 与 `LICENSE`），支持一键复制版本与环境信息、触发检查更新、查看许可原文及打开官方 GitHub 仓库/Issues/Releases。
- 修改 [main_window.py](../../../../src/transbridge/ui/main_window.py)：将 `MainWindow.show_about()` 改为复用非模态 `AboutDialog` 并接入 `update_controller.check_manually`，移除未再使用的 `QMessageBox` 导入。
- 修改 [__init__.py](../../../../src/transbridge/ui/shell/__init__.py)：补充导出 `AboutDialog` 与 `HelpSection`。
- 修改 [action_catalog.py](../../../../src/transbridge/ui/shell/action_catalog.py)、[menu_builder.py](../../../../src/transbridge/ui/shell/menu_builder.py)、[intent_composition.py](../../../../src/transbridge/ui/shell/intent_composition.py)：为 `IntentId.HELP_CONTEXT` 绑定 `F1` 快捷键并补充别名与状态提示，在「帮助」菜单加入 `IntentId.HELP_CHECK_UPDATE`（`MenuCallbacks.check_update`）。
- 修改 [test_main_window_shell.py](../../../../tests/ui/test_main_window_shell.py) 与新增 [test_help_and_about.py](../../../../tests/ui/test_help_and_about.py)：更新「帮助」菜单项与快捷键断言，新增帮助目录完整性/关联性/搜索排序、帮助面板交互与 `Esc` 关闭、环境摘要与 `NOTICE`/`LICENSE` 读取、`AboutDialog` 剪贴板/更新/许可弹窗/深浅调色板切换及 `MainWindow.show_about()` 复用回归测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/test_command_palette_help.py tests/ui/test_help_and_about.py tests/ui/test_accessibility_contracts.py tests/ui/test_main_window_shell.py tests/ui/ux/test_current_user_journeys.py tests/ui/test_source_update.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_alignment_settings_menu.py -q
.venv\Scripts\python.exe -m pytest tests/ui/test_shell_theme_migration.py -k "not test_shell_sources_have_no_raw_theme_colours_or_colour_stylesheets" -q
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 上述 8 个 UI 测试文件共 85 项用例全部通过；`test_shell_theme_migration.py` 调色板切换与状态无障碍 2 项用例通过，且定向正则扫描确认本次新建与修改的 `src/transbridge/ui/shell/*.py` 文件无任何硬编码颜色或内联颜色样式表（全文件测试中的 3 处既有命中位于无关文件 `file_desk_view.py`、`start_current_project.py`、`start_project_row.py`）。
- 全仓 `ruff check src tests` 与 `ruff format --check src tests` 全部通过（2845 files already formatted）。
- `tests/ui/test_desktop_task_navigation.py`（13 项）在沙盒内于夹具初始化阶段因访问工作区外 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 而未运行成功。

## 遗留项

- 上述 UI 自动化测试均在 Qt `offscreen` 平台下运行，尚未在真实桌面窗口中人工目视核对「功能与术语帮助」与「关于 TransBridge」在高 DPI 缩放及深浅主题下的视觉排版效果。
- `tests/ui/test_desktop_task_navigation.py` 因沙盒外部路径读取限制未在本次环境完成运行。
