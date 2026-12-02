# AI 结束摘要的有疑问计数回归测试

2026-12-02 · maintenance/ui-workflow-chain-closure · 工作台 QA 第二批第 8 项

更新 `tests/ui/tools/test_ai_partial_task.py` 中的 `test_questionable_success_without_preview_is_staged_for_save`。关闭预览时，一条已应用的校对结果标为有疑问，测试现在验证任务只发出一次结束提示，且提示包含“有疑问 1 条”，与第二批确定的摘要规则一致。

验证命令如下。三个测试模块共 32 项通过，Ruff 代码检查和格式检查均通过。本次仅复跑相关测试。

```powershell
uv run --offline --no-sync --no-cache pytest -q -o addopts= tests/ui/tools/test_ai_partial_task.py tests/ui/tools/test_mixed_completion_integrity.py tests/ui/tools/test_ai_task_presentation.py
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```
