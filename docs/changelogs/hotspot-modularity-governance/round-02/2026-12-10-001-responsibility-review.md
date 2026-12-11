# 第二轮热点职责复审

2026-12-10 · [治理计划](../../../../plans/hotspot-modularity-governance/plan.md)

## 变更

- **插件导入。** `translation_entry_collection.py` 将来源扫描、冲突文本和目标匹配交给 `translation_import_matching.py`。解析在目标集合锁外完成，匹配与批量替换在同一把锁内完成，一批变更只发布一次日志并重建一次外部引用索引。集合修订仍按实际更新条目数推进。`test_translated_plugin_import.py` 检查整批拒绝、修订、外部引用和重试。
- **术语来源与缓存。** `legacy_term_sources.py` 负责 ParaTranz 分页与本地文件读取，`term_source_cache.py` 负责按原格式读取和替换来源及合并快照。`term_database.py` 保留来源优先级、共享动态池与任务快照语义。`test_term_source_compatibility.py` 验证替换失败后仍能读到上一份完整缓存。
- **术语检索。** `term_vector_index.py` 中单查和批查共用有效行筛选，混合检索与向量检索按相同规则保留主术语的首个命中。`test_term_vector_index.py` 覆盖失效行、低分、重复主术语和匹配变体，验证两种入口的结果一致。
- **智能助手执行图。** `step_plan_compiler.py` 负责从步骤生成线性图或依赖图并验证依赖环。`graph_executor.py` 继续在执行前检查工具可用性并拥有调度、取消和检查点。`test_step_plan_compiler.py` 覆盖图身份、指纹、依赖目标缺失和环路。
- **工作台标签。** `translation_table.py` 移除标签映射的重复引用，排序继续使用当前模型的映射。`translation_model.py` 用 Qt 数据角色提供标签颜色，`translation_table_delegate.py` 保留样式和可读性处理。`test_translation_table_model.py` 验证更换为分页行源后旧颜色失效，并区分无标签与缺失颜色。
- **术语同步确认。** `bootstrap/terminology.py` 负责取得工程绑定、同步行与分页记录，`terminology_echo_proof.py` 核对运行快照、基线版本和单条内容，再构建可供 AI 过滤的已确认记录。`test_ai_snapshot_consistency.py` 验证分页后的独立远端词条仍然保留；缺少同步行或基线时不会提前读取版本词条。

## 验证

前五处改动联合运行下列命令，2,141 项通过，25 条警告。覆盖真实 Qt 表格滚动、分页选择、编辑写回、插件导入、术语来源与检查点恢复。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ai_translator tests/converter tests/converter/tests_translation_entry_collection.py tests/smart_assistant tests/ui/test_translation_table_model.py tests/ui/test_translation_table_sorting.py tests/ui/test_translation_table_reading.py tests/ui/test_delegate_paint_cache.py tests/ui/test_legacy_migration_safety.py tests/ui/tools/test_project_reference_large_task.py tests/integration/gui/test_project_paged_workbench.py -m 'not llm' --basetemp=.tmp-round2-qa-81b7 -q --tb=short
```

术语装配改动后，以下用例复验 85 项通过，3 条弃用警告；其中包含已在上一组执行的用例。

```powershell
uv run --offline --no-sync --no-cache pytest tests/integration/terminology_sync tests/bootstrap/test_terminology_saved_sources.py tests/bootstrap/test_terminology_repository_responsiveness.py tests/bootstrap/test_terminology_alignment_wiring.py tests/ai_translator/test_legacy_term_policy.py tests/ai_translator/test_term_vector_index.py tests/ui/tools/test_run_request_preparation.py -q --tb=short
```

`ruff check src tests`、`ruff format --check src tests` 与 `git diff --check` 通过。范围为本轮直接涉及的组件及集成入口，未执行全仓 pytest 或真实 LLM 调用。测试专属临时目录已清理。
