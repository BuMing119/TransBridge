# 精简简易模式「沿用已有译文」卡片，移除独立参考文件行

2026-12-01 · [简易模式文件工作台，S01 至 S04](../../../../plans/file-desk/plan.md)

移除「沿用已有译文」卡片下方冗余的独立「参考文件」选择行与清除按钮，让「第一步 · 获取译文」左右两张动作卡片对称简洁；跨模式的最近译文路径记忆与导入弹窗预填保留不变，有记录时在卡片副标题轻提示 `上次使用：<文件名>`。

## 视图与动作精简

- `src/transbridge/ui/foundation/file_desk_style.py`：移除不再使用的 `QFrame#fileDeskCardGroup`、`QFrame#fileDeskRefStrip` 与 `QPushButton[fileDeskActionCard="true"][fileDeskCardJoined="true"]`。
- `src/transbridge/ui/shell/file_desk_widgets.py`：移除 `FileDeskActionCard` 的 `joined` 参数与属性。
- `src/transbridge/ui/shell/file_desk_details.py`：移除 `import_group`、`ref_strip`、`fileDesk_reference` 与 `fileDesk_clear_reference`；将 `import_card` 直接加入双列布局，副标题修正为实际支持格式（旧版插件、EET / SST / XML / JSON / Strings），并在有上次导入记录时展示 `上次使用：<文件名> · 点击导入或更换译文文件`。
- `src/transbridge/ui/shell/file_desk_view.py`：移除 `self._reference` 及 `"reference"` / `"clear_reference"` 启用控制。
- `src/transbridge/ui/shell/file_desk_actions.py` 与 `src/transbridge/ui/workbench/translation_references.py`：移除 `reference` / `clear_reference` 动作分支、`_choose_reference` 与 `clear()`，保留导入确认后的记忆与预填。

## 测试与验证

- 更新 `tests/ui/test_file_desk_view.py`、`tests/ui/test_file_desk_actions.py`、`tests/ui/test_file_desk_integration.py`、`tests/ui/test_file_desk_reference_modes.py`、`tests/ui/test_file_desk_translation_roundtrip.py`，覆盖「上次使用」副标题展示、跨模式弹窗预填同步及无译文导出引导。
- 静态检查（沙箱内）：`.venv\Scripts\ruff.exe check src tests` 与 `.venv\Scripts\ruff.exe format --check src tests` 通过（2840 files already formatted）；`git diff --check` 无空白行尾问题。
- 回归测试（`BypassSandbox: true`，因 `publish_project` 使用 `os.link()` 在 Windows AppContainer 沙箱内受 `WinError 5` 限制）：`.venv\Scripts\pytest.exe tests/ui/test_file_desk_view.py tests/ui/test_file_desk_actions.py tests/ui/test_file_desk_source.py tests/ui/test_file_desk_integration.py tests/ui/test_file_desk_reference_modes.py tests/ui/test_file_desk_translation_roundtrip.py -q`，40 项全部通过。
- 离屏渲染检查（`QT_QPA_PLATFORM=offscreen`）：核验浅色（980×760）与深色（980×760）截图，确认两张获取译文卡片对称、文字无截断。
- 遗留与限制：无（`pyqt-widgets`/`pyqt-styling` 辅助技能环境限制同前，未运行全仓库全量 pytest）。
