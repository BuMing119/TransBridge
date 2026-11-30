# 创建本地翻译工程时显示进度弹窗

2026-11-30 · [file-io-dialogs S05](../../../../plans/file-io-dialogs/plan.md)

- `src/transbridge/ui/shell/project_creation_form.py` 在表单收到准备阶段状态时打开窗口模态弹窗，显示循环进度条。保存工程和加载工作台时更新同一弹窗。任务结束后由表单关闭弹窗。后台执行期间按 Esc 或关闭窗口都不会中断创建。
- `tests/ui/test_start_center_multi_plugin.py` 新增两项通过创建按钮触发的回归，覆盖来源工程、空工程、跨阶段显示、成功后切换工作台，以及读取和保存失败后的表单状态。
- `docs/dev/ui.md` 更新建项表单的阶段提示与失败重试说明。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_start_center_multi_plugin.py tests/ui/test_project_creation_deadlock.py tests/ui/test_project_creation_form.py -q
uv run --offline --no-sync --no-cache pytest tests/ui/test_project_creation_transition.py tests/ui/test_project_creation_reuse.py tests/ui/test_project_creation_file_workflow.py tests/ui/test_start_center_window_isolation.py tests/ui/test_start_center_responsive_layout.py tests/ui/test_start_center_primary_contrast.py tests/ui/test_start_center_guided_project.py tests/ui/test_start_center_draft_focus.py tests/ui/test_start_center_directory.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

两组测试分别通过 35、73 项。Ruff 检查与格式检查通过。使用应用浅色主题离屏渲染并查看了读取来源阶段的弹窗。未运行全仓 pytest 或桌面手动验收。

遗留项：无。
