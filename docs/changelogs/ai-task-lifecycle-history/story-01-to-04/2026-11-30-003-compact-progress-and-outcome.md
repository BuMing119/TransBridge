# AI 翻译进度与结束弹窗

2026-11-30 · ai-task-lifecycle-history / S02 运行生命周期与视图

单个插件翻译到 4,696 / 8,311 条时，主进度条显示 56%。多插件任务逐行展示进度。批次提醒、自动重试和 LLM 日志入口收进「任务记录」。任务结束后收起进度窗口，结果弹窗提供对应的保存、重试及查看结果操作。「完成」返回项目。旧任务记录和工程可直接使用。

## 文件变更

- 修改 `task_progress_presentation.py` 的单来源阶段计数与多来源汇总，`task_run_presentation.py` 显示插件名称，`request_state_presentation.py` 仅显示有活动的请求计数。
- 修改 `task_progress.py` 的布局、展开尺寸与窗口切换。新增 `task_source_table.py` 绘制多来源进度。修改 `task_activity_panel.py` 将批次事件归入折叠历史，用时在结束后定格。
- 新增 `task_outcome_dialog.py`，按成果账本及保存状态提供操作。修改 `task_completion.py` 生成结果摘要、汇合后台写入并处理重复通知，`task_run.py` 对接启动失败、应用失败、取消和外部保存，`task_result_flow.py` 在新一轮重试时清理上一轮待显示的通知。修改 `task_history_dialog.py`，从历史重新打开已结束的任务时进入结果。
- 更新 `test_ai_task_action_flow.py`、`test_task_completion_flow.py` 的实际按钮、关闭、重新打开和保存路径，`test_ai_partial_task.py` 核对有疑问的译文保留在结果统计中。更新 `test_ai_task_activity.py`、`test_ai_task_progress_layout.py`、`test_ai_task_progress_presentation.py`、`test_ai_request_state_presentation.py`，覆盖阶段计数、折叠、计时冻结、零值及窄窗口。
- 同步 [FR5.13.7](../../../requirements.md)、[AI 开发说明](../../../dev/ai_translator.md) 与[计划](../../../../plans/ai-task-lifecycle-history/plan.md)。同次调整的上传行为见 [ParaTranz 上传结果](../../paratranz-categorized-upload/story-01-to-05/2026-11-30-004-upload-result-window.md)。

## 验证范围

在 Windows Qt 离屏环境检查单插件和多插件画面，验证进度、折叠与展开、较大字号和长名称。联合回归命令如下，使用本地测试项目和模拟服务。Windows 任务恢复用例通过临时硬链接发布记录，在支持该操作的权限环境中执行。

```powershell
$taskUiTests = @(
    'tests/ui/tools/test_task_completion_flow.py', 'tests/ui/tools/test_ai_task_action_flow.py',
    'tests/ui/tools/test_ai_partial_task.py', 'tests/ui/tools/test_unified_task_progress.py',
    'tests/ui/tools/test_ai_task_history_ui.py', 'tests/ui/tools/test_unified_task_runtime.py',
    'tests/ui/tools/test_ai_task_progress_presentation.py', 'tests/ui/tools/test_ai_task_progress_layout.py',
    'tests/ui/tools/test_ai_task_activity.py', 'tests/ui/tools/test_ai_request_state_presentation.py'
)
uv run --offline --no-sync --no-cache pytest -p no:faulthandler @taskUiTests tests/ui/operations -q --tb=short --disable-warnings
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

最终联合回归 677 项通过，59 条警告。上一轮联合回归中，批量下载的 `test_real_one_click_404_refresh_cannot_switch_to_legacy_until_an_explicit_retry` 出现一次失败，单独复验通过，整组复验也通过。本次未修改下载实现。全仓 Ruff 检查及 2,809 个 Python 文件的格式检查通过，Git 差异检查通过。

未执行全仓 pytest、真实模型调用、线上 ParaTranz 上传或发行构建。
