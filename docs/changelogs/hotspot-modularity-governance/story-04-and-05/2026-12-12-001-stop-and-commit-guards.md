# H3 翻译准备阶段停止与 H5 工程提交线程约束

2026-12-12 · [hotspot-modularity-governance / S04、S05](../../../../plans/hotspot-modularity-governance/plan.md) · [FR34.4](../../../requirements/hotspot-modularity-governance.md)

## H3 术语检索期间停止

- 修改 `src/transbridge/ai_translator/translator/monitored_request.py` 中的 `monitored_chat`。请求线程可能比监控轮询更早发现停止。等待线程退出后，若任务已停止且收到 `AiRequestCancelledError`，则携带原异常进入批次中断流程。
- 修改 `tests/ai_translator/test_translator_pause_control.py`。验证检索时停止后模型零调用、预算全部归还、当前条目取消、后续条目未开始。检索本身出错或任务未停止的取消异常仍计为失败。

## H5 工程提交许可

- 修改 `src/transbridge/application/projects/lifecycle_commit.py` 中的 `publish_guarded`，只有持有生命周期锁的命令线程能同步执行一次发布。先前其他线程可先进入发布，再于命令返回拒绝后修改状态。
- 新增 `tests/application/projects/test_lifecycle_guard.py`。用事件控制执行顺序，验证跨线程尝试不会运行提交前操作、修改版本和代际或发出事件，同一线程的有效发布仍只执行一次。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/ai_translator/test_translator_pause_control.py tests/ai_translator/test_translator_term_conflicts.py tests/ai_translator/test_prepared_names.py tests/ai_translator/test_translation_stream.py tests/ai_translator/test_batch_execution.py tests/application/translation/test_ai_request_budget.py tests/infra/test_limited_llm_client.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/application/projects/test_lifecycle.py tests/application/projects/test_durable_variant.py tests/application/projects/test_project_result_merge.py tests/persistence/v2/test_lifecycle_save_transactions.py tests/application/projects/test_lifecycle_guard.py -q --tb=short
$guards = @('tests/application/projects/test_lifecycle_guard.py') * 20
uv run --offline --no-sync --no-cache pytest @guards -q --keep-duplicates --tb=short
```

H3 相关 140 项通过，H5 相关 77 项通过。新增的 3 个跨线程用例重复运行 20 轮，60 次均通过。翻译使用离线替身，未调用付费模型。两项均无遗留问题。
