# 简易模式单文件工作台视觉与交互重做

2026-12-01 · [简易模式文件工作台，S01 至 S04](../../../../plans/file-desk/plan.md)

将简易模式页面从散落按钮重做为对齐开始页设计语言的「单文件 3 步工作台」，补齐翻译进度展示、空态拖放与最近文件、参考文件与项目解绑、动作推荐高亮以及设置/主题快捷入口，并修复简易模式下的单文件拖放路由。

## 主题样式与视图结构

- 新增 `src/transbridge/ui/foundation/file_desk_style.py`（`compile_file_desk_style`），复用主题语义色与调色板生成浅/深色自适应样式；移除 `src/transbridge/ui/foundation/task_visual_style.py` 中旧 `fileDesk*` 样式规则，并在 `src/transbridge/ui/foundation/visual_style.py` 接入编译输出。
- 新增 `src/transbridge/ui/shell/file_desk_widgets.py`（`FileDeskActionCard`、`FileDeskSourceCard`、`FileDeskRecentList`）与 `src/transbridge/ui/shell/file_desk_details.py`（`FileDeskWorkflowSection`、`make_desk_button`、`make_value_label`），拆分动作卡片、可点击空态拖放卡、最近文件列表与 3 步工作流区域。
- 重构 `src/transbridge/ui/shell/file_desk_view.py`（`FileDeskState`、`FileDeskView`）：页首提供「最近文件」下拉、设置入口与主题切换；未选文件时显示虚线拖放区与最近文件列表；已选文件时展示扩展名徽章、未保存角标、目录路径标签、三色 `TranslationProgressBar`、「在工作台查看译文」与「打开目录」入口；根据是否已有译文动态突出「AI 翻译」或「转换 / 导出」；移除打开已加载文件时强行落在「更换文件」上的默认焦点框。

## 控制器、动作与拖放路由

- 重构 `src/transbridge/ui/shell/file_desk_controller.py`：引入带关闭等待的 `_FileDeskSnapshotLoader`，在后台读取当前文件翻译进度（`active_progress`）、最近可用工程与当前 AI 模型名，并新增 `open_dropped_path`、`open_recent_project`、`clear_project`、`open_directory`、`open_workbench`、`open_settings`、`toggle_theme` 与 `close()`。
- `src/transbridge/ui/main_window.py` 在 `closeEvent` 关闭路径中调用 `self._file_desk.close()`，避免窗口关闭时后台快照线程尚未结束。
- `src/transbridge/ui/workbench/translation_references.py` 新增 `clear()`；`src/transbridge/ui/shell/file_desk_actions.py` 支持 `clear_reference` 并在普通导入完成后展示作用域限定的 `notice`；`src/transbridge/ui/workbench/widget.py` 新增 `clear_file_desk_target()`。
- `src/transbridge/ui/shell/drop_controller.py` 在 `ShellDropController.review` 中为激活的简易模式直通单文件来源与工程数据库拖放，不再弹出标准模式建项/加源弹窗。

## 测试与验证

- 更新并扩展 `tests/ui/test_file_desk_view.py`、`tests/ui/test_file_desk_actions.py`、`tests/ui/test_file_desk_integration.py`，覆盖空态拖放与最近文件、进度与动态推荐状态切换、清除参考/解绑项目、导入提示作用域、简易模式拖放直通、编辑后进度实时刷新、工作台跳转及顶栏坐标不变性。
- 静态检查（沙箱内执行）：`.venv\Scripts\ruff.exe check src tests` 与 `.venv\Scripts\ruff.exe format --check src tests` 均通过（2840 files already formatted）。
- 回归测试（`BypassSandbox: true`，因 `publish_project` 使用 `os.link()` 在 Windows AppContainer 沙箱内受 `WinError 5` 限制）：`.venv\Scripts\pytest.exe tests/ui/test_file_desk_view.py tests/ui/test_file_desk_actions.py tests/ui/test_file_desk_source.py tests/ui/test_file_desk_integration.py tests/ui/test_file_desk_reference_modes.py tests/ui/test_file_desk_translation_roundtrip.py tests/ui/test_main_window_shell.py tests/ui/test_start_center_responsive_layout.py -q`，66 项全部通过。
- 离屏界面核验（`QT_QPA_PLATFORM=offscreen`）：检查浅色已加载（980×760）、浅色空态含最近文件（980×760）、浅色窄屏（380×780）与深色已加载（980×760）四张真实主题截图，确认排版、对比度、换行与换行后对齐均正常。
- 遗留与限制：本次按 `bm-dev` PyQt 协作规范检查了 `$USERPROFILE\.codex\skills\pyqt-widgets` 与 `pyqt-styling`，两项辅助技能在当前环境不可访问/缺失，本轮基于项目现有 PyQt6 主题 token 与组件模式实现与验证；未运行全仓库全量 pytest 及真实外部 AI / ParaTranz 联网联调。
