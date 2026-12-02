# 工作台右上角 ParaTranz 同步目标改为轻量幽灵选择器

2026-12-02 · unplanned / workbench-ui-polish

针对标准工作台顶栏右上角紧凑型 ParaTranz 同步目标胶囊存在的四类问题——使用 `QLabel("●")` + `setPalette` 被全局 QSS 覆盖导致状态圆点显示纯黑、`13px` 胶囊造型与双层内边距和同栏 `tbHeaderSelector` 割裂、鼠标点击后焦点边框常驻高亮，以及 `ParaTranz · <项目名> · <状态>` 挤占宽度导致项目名过早截断且 `10×10` 下拉箭头容器裁切 `12px` 图标——将其重构为与左侧工程选择器统一的轻量幽灵选择器（方案 A）。

## 文件变更

- 修改 [tabler_icons.py](../../../../src/transbridge/ui/foundation/tabler_icons.py)：在 `_ICON_PATHS` 新增 Tabler `"cloud"` 轮廓图标，用于紧凑选择器左侧云端标识。
- 修改 [remote_target_presenter.py](../../../../src/transbridge/ui/workbench/remote_target_presenter.py)：在 `RemoteTargetViewState` 新增带默认值的 `project_label` 与 `status_label` 字段，`RemoteTargetPresenter.present` 在未绑定时提供 `"未绑定 ParaTranz"`，已绑定时拆分纯项目名与非 `AVAILABLE` 状态文案，同时保持原有 `title`、`summary` 等字段向后兼容。
- 修改 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：将 `QPushButton[tbRemoteTargetPill="true"]` 调整为透明底色、`6px` 圆角、`control_height - 2`（`30px`）高度、仅在键盘焦点（`tbKeyboardFocus="true"`）或错误状态显示边框的纯调色板 QSS 规则；新增 `QFrame[tbRemoteTargetDot="true"]`（`6×6` 圆形状态点）、`QLabel[tbRemoteTargetLabel="true"]` 与 `QLabel[tbRemoteTargetStatus="true"]` 的次级字号及语义着色规则。
- 修改 [remote_target_view.py](../../../../src/transbridge/ui/workbench/remote_target_view.py)：
  - 更新 `_CompactTargetPillButton`：跟踪 `tbKeyboardFocus`（仅 `Tab`/`Backtab`/`Shortcut` 聚焦时点亮键盘焦点框，鼠标点击及失焦时清除），按项目名与可选状态标签宽度动态计算 `sizeHint()`（`88px–320px`，高度 `>= 30px`）。
  - 更新 `RemoteTargetView` 紧凑模式：用 `QFrame` 状态点（`_pill_dot`，`6×6`）+ 云端图标（`_pill_icon`，`14×14`）+ 项目名 `ElidedLabel`（`_pill_label`）+ 可选状态标签（`_pill_status`）+ `12×12` 下拉箭头（`_pill_chevron`）替换原 `●` 文字符号；菜单顶部增加只读完整上下文行（`_pill_info_action`，展示 `ParaTranz · <项目名> (#ID)` 及状态）；用 `_sync_pill_icons` 与 `changeEvent` 响应调色板/样式/DPR 切换，移除失效的 `setPalette(WindowText)` 着色逻辑。
- 修改 [test_remote_target_presenter.py](../../../../tests/ui/test_remote_target_presenter.py) 与 [test_workbench_ui_polish.py](../../../../tests/ui/workbench/test_workbench_ui_polish.py)：补充 `project_label` / `status_label` 断言、工作台紧凑选择器结构与菜单信息行断言，以及校验 Light/Dark 主题下 `6×6` 状态点像素颜色、长项目名省略时状态文本保活与键盘焦点切换的回归测试。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_remote_target_presenter.py tests/ui/test_remote_target_layout.py tests/ui/test_workbench_context_layout.py tests/ui/foundation/test_visual_style.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_remote_target_dialog_lifecycle.py -q
.venv\Scripts\python.exe -m ruff check src/transbridge/ui/foundation/tabler_icons.py src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/workbench/remote_target_presenter.py src/transbridge/ui/workbench/remote_target_view.py tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_remote_target_presenter.py
.venv\Scripts\python.exe -m ruff format --check src/transbridge/ui/foundation/tabler_icons.py src/transbridge/ui/foundation/visual_style.py src/transbridge/ui/workbench/remote_target_presenter.py src/transbridge/ui/workbench/remote_target_view.py tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_remote_target_presenter.py
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe -m ruff format --check src tests
```

- 聚焦 UI 与 Presenter 套件（7 个测试文件共 65 项）：全部通过（`65 passed`）。
- `ruff check` 与 `ruff format --check`（本次修改的 6 个文件及全仓 `src tests` 2850 个文件）：全部通过。
- 未完成项与环境说明：
  - `tests/smart_assistant/test_workbench_project_binding.py`（9 项）在沙箱中因读取工作区外的 `C:\Users\admin\AppData\Local\TransBridge\storage-location.json` 触发 `PermissionError` 于 fixture setup 阶段报错，未在沙箱外重试。
  - 可选辅助技能 `pyqt-widgets` 与 `pyqt-styling` 在当前环境不可访问，未加载使用，本次沿用仓库现有 `ThemeService` 与 `ComponentStyle` 模式实现。
  - 界面测试运行于 Qt `offscreen` 平台，实机桌面窗口的视觉观感与鼠标悬停反馈仍建议本地启动验证。
