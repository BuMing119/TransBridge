# 统一工作台与开始页分段进度条并修复右上角 ParaTranz 项目胶囊截断

2026-12-02 · unplanned / workbench-ui-polish

针对标准工作台顶部上下文卡片中的单色细线进度条与开始页风格不一致、进度条偏粗、绿色「xx.x% 已完成」挂在筛选胶囊旁显得突兀，以及右上角紧凑型 ParaTranz 同步目标胶囊在宽屏下被压成 `• Para...` 的问题，统一复用开始页多阶段圆角 `TranslationProgressBar`（收敛至 `4px` 并把柔和百分比放到进度条右侧）并按项目名动态计算胶囊建议宽度。

## 文件变更

- 修改 [start_translation_progress.py](../../../../src/transbridge/ui/shell/start_translation_progress.py)：为 `TranslationProgressBar.__init__` 增加可选 `parent=None` 参数以便直接嵌入工作台卡片容器。
- 修改 [widget.py](../../../../src/transbridge/ui/workbench/widget.py)、[workflow_actions_view.py](../../../../src/transbridge/ui/workbench/workflow_actions_view.py) 与 [visual_style.py](../../../../src/transbridge/ui/foundation/visual_style.py)：将工作台顶部 `QProgressBar`（`tbCardProgress`）替换为开始页同款分段圆角 `TranslationProgressBar`（`4px` 细条，按 `已翻译` 蓝 / `已校对` 绿 / `有疑问` 黄叠层绘制），并将原先紧挨筛选胶囊的绿色「xx.x% 已完成」移除，改为置于 `4px` 进度条右端、垂直居中的 `9pt` 次要百分比（如 `93.1%`）与分阶段统计悬浮提示；移除 `visual_style.py` 中不再使用的 `tbCardProgress` 规则。
- 修改 [remote_target_view.py](../../../../src/transbridge/ui/workbench/remote_target_view.py)：为紧凑型胶囊按钮抽取 `_CompactTargetPillButton`，按绑定文案动态计算 `sizeHint()`（`88px–320px`）并在宽屏时优先展示完整项目名、窄屏时可收缩至 `80px`；非 `AVAILABLE` 已绑定状态将项目名称前置为 `ParaTranz · <项目名> · <状态>`，避免被状态字样挤掉项目名。
- 修改 [test_workbench_ui_polish.py](../../../../tests/ui/workbench/test_workbench_ui_polish.py)：补充断言验证工作台复用了 `4px` `TranslationProgressBar`、次要百分比标签与 `(total, completed, proofread, questionable)` 分阶段计数、`980px` 宽下紧凑胶囊完整展示 `ParaTranz · Vigilant` 以及待验证状态下项目名前置格式。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/ui/workbench/test_workbench_ui_polish.py tests/ui/test_workbench_context_layout.py tests/ui/test_start_translation_progress.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_interaction_filters.py -q
.venv\Scripts\python.exe -m ruff check src/transbridge/ui/workbench/workflow_actions_view.py src/transbridge/ui/workbench/widget.py tests/ui/workbench/test_workbench_ui_polish.py
.venv\Scripts\python.exe -m ruff format --check src/transbridge/ui/workbench/workflow_actions_view.py src/transbridge/ui/workbench/widget.py tests/ui/workbench/test_workbench_ui_polish.py
```

- 聚焦 UI 套件（5 个测试文件共 36 项，含 600/750/980px 宽度响应式约束；前序包含 `test_remote_target_layout.py` 套件共 44 项）：全部通过（`36 passed`）。
- `ruff check` 与 `ruff format --check`（覆盖本轮改动的 3 个文件）：全部通过（`All checks passed!`，`3 files already formatted`）。
- 说明：UI 测试运行于 Qt `offscreen` 平台，具体像素效果仍建议在本地桌面窗口目视确认。
