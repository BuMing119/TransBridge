# 展开任务记录时保持窗口大小

2026-11-30 · ai-task-lifecycle-history / S02 运行生命周期与视图

此前点击「任务记录」会拉高 AI 翻译窗口，收起时底部的「暂停」和「取消任务」随之移动。现在记录直接显示在进度条下方预留的区域，较长的记录可以滚动查看。手动调整窗口大小后，展开与收起仍沿用用户设置的尺寸。[前次进度窗口改版](2026-11-30-003-compact-progress-and-outcome.md)

## 实现与回归

- 新增 `src/transbridge/ui/foundation/components/task_details_text.py`。共享只读控件 `TaskDetailsText` 根据字体行距、边框和文档边距计算四行文字的建议高度，调用方可选择在隐藏时保留布局空间。
- 修改 `task_activity_panel.py`，任务记录使用该控件并保留其位置。修改 `task_progress.py`，去掉展开和收起时主动调整窗口尺寸的回调，同时为「LLM 日志」按钮预留位置。
- 更新 `test_ai_task_progress_layout.py`，比较切换前后的窗口位置、尺寸及底部操作按钮位置，覆盖默认布局与手动设定的窗口尺寸。[AI 翻译开发说明](../../../dev/ai_translator.md)同步说明了这一行为。

## 实现阶段验证

```powershell
uv run --offline --no-sync --no-cache pytest -p no:faulthandler tests/ui/tools/test_ai_task_progress_layout.py tests/ui/operations/test_categorized_upload_dialog.py tests/ui/operations/test_categorized_upload_retry.py -q --tb=short --disable-warnings
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git -c core.safecrlf=false diff --check
```

三个测试文件共 45 项通过，3 条警告。Ruff 检查通过，2,810 个 Python 文件的格式检查通过，Git 差异检查通过。同次上传窗口的验证见 [ParaTranz 上传详情与重试文案](../../paratranz-categorized-upload/story-01-to-05/2026-11-30-005-stable-upload-details.md)。本次界面增量未运行全仓 pytest 或真实模型任务。已知遗留项：无。
