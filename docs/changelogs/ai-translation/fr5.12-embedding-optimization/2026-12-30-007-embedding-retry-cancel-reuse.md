# 007 术语向量请求重试、取消与增量复用

2026-12-30 · AI 翻译 · [FR5.12](../../../../plans/fr5.12-embedding-optimization/plan.md) · [Story 1 批量召回](../../../../plans/fr5.12-embedding-optimization/stories/story-01-batch-recall-threshold.md) · [Story 2 增量索引](../../../../plans/fr5.12-embedding-optimization/stories/story-02-incremental-index-cache.md) · [Story 3 混合检索](../../../../plans/fr5.12-embedding-optimization/stories/story-03-bm25-hybrid.md)

## 复现与接收

[PR #1](https://github.com/BuMing119/TransBridge/pull/1) 已合入远端 `dev`（`c1d9f37d`），本地通过 `395d324c` 合并。PR 为 `src/transbridge/infra/embedding_client/client.py` 增加取消异常和客户端取消、关闭接口，接通初始索引的停止事件。保留 PR 在 `tests/infra/test_embedding_client.py`、`tests/ai_translator/test_term_database.py`、`tests/ai_translator/test_term_vector_index.py` 中增加的批量、事件转交及取消测试。下表只记录接收后的补充工作。

旧客户端一次发送 2048 条。用本机接口模拟 HTTP 500 和业务码 50500 后，同一大批次被发送三次，外部停止信号无法及时中断等待。另一个放大因素是新实例在共享术语增加后不能复用既有磁盘向量。PR 调小了批次并接入取消，但自管 HTTP 和重试后，307 重定向和 429 等待时间仍需处理。上述现象可在本地复现，不能据此确定硅基流动服务端返回 500 的内部原因。

## 实现

下表路径相对于 `src/transbridge/`。

| 文件 | 操作和原因 |
|---|---|
| `infra/embedding_client/openai_client.py` | 修改 `encode_with_progress`、`_interrupt` 和响应校验。默认每批 64 条，由一层逻辑控制最多两次重试。按实际成功行数前进，校验下标、行数、维度和有限数值。恢复 307 跟随，区分临时取消和永久关闭。 |
| `infra/embedding_client/retry.py` | 新增 `plan_retry`。大批次遇到 500、413 或读写超时等情况时最多减半两次，本次调用剩余批次沿用缩小的上限。429 不拆批，按服务端指示等待，超过 60 秒的等待直接结束本次尝试。 |
| `infra/embedding_client/local.py` | 新增 `encode_with_progress`，本地推理每 32 条交还一次控制，允许批间暂停和取消。 |
| `ai_translator/term_embedding.py` | 新增 `TermEmbedding`，将停止事件转给同步客户端，在构建和查询间共用暂停、取消处理，构建时报告成功行数并回收监听线程。 |
| `ai_translator/term_semantic_retriever.py` | 修改初始化、重建和查询流程。同一缓存的构建者可取消等待，空快照允许后续有术语的范围启用索引。构造失败时释放客户端，先取修订号再取词条，避免旧数据标为新版本。 |
| `ai_translator/term_database.py` | 修改 `load_all`，在任务锁内捕获术语和观察者快照，释放锁后再编码。按插件选取共享术语，每次加载重置诊断。增加 `close`，继续导出 `ScopedTermMatches`。 |
| `ai_translator/scoped_term_matches.py` | 从术语管理器移入 `ScopedTermMatches` 和上下文匹配。按范围集中查询，同一原文复用结果，保留逐条直接匹配、相关候选及全批次上限。 |
| `ai_translator/term_vector_manifest.py` | 修改既有模型指纹和元数据校验。把来源路径和稳定的项目、插件范围纳入既有指纹，排除共享池末尾的流水修订号。清单不另存来源路径或密钥。 |
| `ai_translator/term_vector_build.py` | 从索引类拆出 `VectorRows` 和 `prepare_index`。逐行核对文本、主术语和译文，仅编码缺失或变化的形式。维度变化时刷新不兼容行，在候选索引上压缩失效行。 |
| `ai_translator/term_vector_storage.py` | 修改 `load_candidate` 和 `save_index`。检查清单、向量行数、维度和类型。先暂存完整文件对，再替换并在替换异常时恢复之前的文件，保留原整库加载接口。 |
| `ai_translator/term_vector_index.py` | 修改 `build_index` 和批量检索。候选索引、BM25 和映射完成后再发布。取消或增量请求失败时不重新发送全库。查询跳过空白、合并重复原文，取消混合检索后不再请求。 |
| `ai_translator/translator/auto_translator.py` | 修改 `translate` 及术语准备步骤，直接传递停止、暂停、快照和进度回调，取消时阻止后续翻译。所有返回路径关闭术语管理器，移除针对旧测试替身的签名探测。 |
| `application/translation/postprocess_progress.py` | 增加 `vector_index` 阶段名称，使既有进度组件能显示索引准备状态。 |
| `ui/tools/ai_translator/proofread_composition.py` | 修改独立校对组装流程。只对配置副本关闭不使用的语义检索，保留实时字面术语，加载前后检查取消。 |
| `ui/tools/ai_translator/source_execution.py` | 仅在校对管线组装后增加停止检查，取消时不执行后续处理。 |

## 回归测试

下表路径相对于 `tests/`。

| 文件 | 操作和原因 |
|---|---|
| `infra/test_embedding_transport.py` | 新增 SDK 和 HTTP 模拟测试，覆盖 307、服务端等待指示、自适应批次、重试上限、乱序和无效响应、关闭与取消。 |
| `ai_translator/test_term_vector_reuse.py` | 新增跨实例复用、作用域隔离、旧缓存、维度变化、失效行、查询去重、取消与文件恢复用例。 |
| `ai_translator/test_term_embedding_workflow.py` | 新增任务级用例，覆盖实际翻译入口、首次编码、暂停、活动查询、构造异常、同缓存等待、共享池增长、空范围和重试。 |
| `ui/tools/test_project_proofread_terms.py` | 在开启语义检索的配置下验证正常独立校对和加载期间取消均不创建向量客户端，原配置保持不变。 |
| `ai_translator/test_term_database.py`、`ai_translator/test_project_terminology_adapter.py`、`ai_translator/test_semantic_index_publication.py`、`ui/tools/test_shared_task_term_consistency.py` | 更新初始化和重建替身，使现有作用域、并发发布及事件断言走新的调用接口。 |
| `ai_translator/test_existing_term_extractor.py`、`ai_translator/test_original_matched_entries.py`、`ai_translator/test_prepared_names.py`、`ai_translator/test_translation_activity.py`、`ai_translator/test_translation_progress.py`、`contracts/translation/test_workload_commit.py` | 为术语管理器替身补充加载参数和关闭接口，保留原业务断言。 |
| `ai_translator/test_translator_term_conflicts.py` | 让替身在加载阶段通知快照观察者，保持冲突检查的时间顺序。 |

## 验证

- 聚焦测试 104 项通过，计入第一组回归。两组独立回归分别通过 1641 和 84 项，共 1725 项。第二组包括 2 万词条、1000 个参考术语、双来源的离线收尾用例，该用例关闭语义检索。
- Ruff 检查通过，3373 个文件格式合规。对本次涉及的受跟踪文件执行 `git diff --check` 通过。
- Windows 本机回环服务测试使用合成词条、4096 维向量、实际 SDK 和 FAISS。5939 条首次构建为 92 批 64 条和 1 批 51 条。新实例增加到 5954 条只请求 15 条，再打开不请求。两轮中断等待中的 HTTP 调用分别用时约 62 和 31 毫秒，原缓存文件大小和修改时间不变。另有单元测试逐字节比对中断前后的缓存。
- 模拟 500 后 100 条输入依次请求 64、32、32、32、4 条，首批失败后全部 100 条成功。429 指示等待 2 秒，实测约 2 秒。307 跳转后成功返回。临时目录已清理。

```powershell
uv run --offline --no-sync --no-cache pytest -q --tb=short -p no:cacheprovider tests/infra/test_embedding_transport.py tests/infra/test_embedding_client.py tests/ai_translator/test_term_embedding_workflow.py tests/ai_translator/test_term_vector_index.py tests/ai_translator/test_term_vector_reuse.py tests/ui/tools/test_project_proofread_terms.py
uv run --offline --no-sync --no-cache pytest -q --tb=short -p no:cacheprovider -m "not llm and not integration" tests/ai_translator tests/infra tests/contracts/translation tests/security/test_dependency_degraded.py tests/ui/tools/test_project_proofread_terms.py tests/ui/tools/test_shared_task_term_consistency.py tests/ui/tools/test_ai_task_term_writes.py tests/ui/tools/test_ai_task_consistency.py tests/ui/tools/test_ai_task_term_transactions.py tests/ui/tools/test_ai_project_name_progress.py tests/ui/tools/test_ai_project_name_preparation.py tests/ui/tools/test_ai_project_name_scheduling.py tests/ui/tools/test_embedding_retrieval_config.py tests/ui/tools/test_unified_task_progress.py tests/contracts/test_feature_package_imports.py tests/ui/test_cancel_application_close.py tests/ui/tools/test_ai_translation_cancel_lifetime.py tests/ui/tools/test_ai_task_progress_presentation.py tests/ui/tools/test_ai_task_progress_layout.py tests/ui/test_settings_connection_feedback.py tests/ui/tools/test_ai_translator_story08.py
uv run --offline --no-sync --no-cache pytest -q --tb=short -p no:cacheprovider -m "not llm" tests/integration/terminology/test_published_translation_consumption.py tests/smart_assistant/tools/test_desktop_translation_execution.py tests/smart_assistant/tools/test_translation_task_lifecycle.py tests/ui/tools/test_generated_term_roundtrip.py tests/ui/tools/test_project_reference_large_task.py tests/ui/tools/test_unified_ai_execution.py
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```

回环验证通过 `uv run --offline --no-sync --no-cache python -B -X utf8 -` 在内存中启动本机测试服务。自动化回归分别在上面的传输、缓存和工作流测试中保留可重复的断言。

## 兼容与遗留

旧版未绑定来源的 v2 缓存在完全匹配时仍可读取。以旧磁盘缓存启动且术语已有变化时会自动重建，无需手工迁移。取消耗时受底层网络和本地推理批次影响，不保证远端服务停止计算。未使用真实密钥、未调用硅基流动，未执行全仓测试或打包发布。补充修复保留在本地工作区。
