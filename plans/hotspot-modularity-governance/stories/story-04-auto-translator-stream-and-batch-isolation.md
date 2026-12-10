# Story-04：`AutoTranslator` 流式重复防护、双锁批次执行器与后处理桥接隔离

- **所属计划**：[hotspot-modularity-governance](../plan.md)
- **状态**：草稿（2026-12-08）
- **优先级**：P0-3
- **架构依据**：[ADR-056](../../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md)、[ADR-003](../../../docs/adr/003-three-round-translation-strategy.md)、[ADR-048](../../../docs/adr/048-ai-project-concurrency-and-terms.md)

---

## 1. 目标与原始验收标准

将 `src/transbridge/ai_translator/translator.py`（1,507L / 13m，其中 `translate` 655L、`_run_batch` 384L）按数据流拆分为职责单一的流式重复守卫、动态术语提取器、后处理桥接器与批次执行器，将主文件压至 `<500L`，同时 100% 保持流式异常抢救、对半递归重试、双锁无死锁纪律、`_CancelledByStop(BaseException)` 取消预算排空与存量单测半公开委托契约。

- [ ] 拆前补齐流式重复/截断抢救 + 对半递归重试、`repair_mode` 分支语义、`stop_event` 取消穿透并排空 `AiRequestBudget` 租约的回归单测。
- [ ] 拆出 `stream_repetition_guard.py`、`dynamic_term_extractor.py`、`postprocess_bridge.py`、`batch_translation_runner.py`。
- [ ] `BatchTranslationRunner` 通过不可变 `BatchRunContext` 显式接收当次运行依赖，不读取 `AutoTranslator` 运行期动态覆写的实例属性；保持 `_CancelledByStop(BaseException)` 继承层级与 `_monitored_chat` 的 `cancel() + Thread.join()`。
- [ ] `AutoTranslator` 保留存量单测直接调用的 `_run_batch`、`_monitored_chat`、`_update_dynamic_terms`、`_extract_dialogue_terms` 薄委托与 `_CancelledByStop` 符号导出，`translator.py` 降至 `<500L`。

---

## 2. 前置依赖与调用方契约核实

- **前置依赖**：S01（全仓棘轮门禁）、S02（`PostProcessor` 已暴露公开默认 checker 构建接口，无需再访问 `post_processor._checkers`）。
- **外部与单测调用面（实测）**：
  - 生产调用：`translate()` 为唯一主入口，由 `ui/translation_task_execution.py`、批量流水线及助手翻译工具经工作流层调用；
  - 测试直接调用的半公开符号（**必须保留薄转发/重导出**）：`_CancelledByStop`（2 处测试文件导入）、`_run_batch`（3 处）、`_monitored_chat`（2 处）、`_update_dynamic_terms`（2 处）、`_extract_dialogue_terms`（3 处）。

---

## 3. 并发与控制流关键不变式（严禁破坏）

```mermaid
sequenceDiagram
    participant W as Worker Thread (_run_one_batch)
    participant R as BatchTranslationRunner
    participant M as monitored_chat + Daemon Thread
    participant L as LimitedLLMClient (AiRequestBudget)
    participant S as StreamRepetitionGuard

    W->>R: run_batch(batch, ctx)
    R->>M: monitored_chat(messages_factory, chunk_cb)
    M->>L: chat_stream_prepared(...)
    loop 每个流式文本块 chunk
        L-->>S: feed(chunk) + TranslationStream.feed(chunk)
        alt 检测到病态重复 (_RepetitionDetected)
            S-->>R: raise _RepetitionDetected
            R->>R: salvage 已闭合条目 -> 对剩余条目对半递归 run_batch
        end
        alt stop_event.is_set()
            M->>L: cancel()
            M->>M: finally: t.join() (排空预算租约!)
            M-->>W: raise _CancelledByStop(BaseException) (穿透递归 except Exception!)
        end
    end
```

1. **异常继承层级不变式**：`_CancelledByStop` 必须继承 `BaseException`（绝不可改为 `Exception`），否则 `run_batch` 的 `except Exception as exc:`（原 `translator.py:1275`）会把用户点击停止捕获为模型请求失败，污染 `result.failed_count` 与 `failed_entries`，并在递归拆分栈中继续发起下一半子批次请求。
2. **取消线程排空不变式**：`monitored_chat` 在检测到 `stop_event.is_set()` 调用 `llm.cancel()` 后，**必须在 `finally:` 中执行 `t.join()`**，确保 `LimitedLLMClient` 退出上下文并释放 `AiRequestBudget` 信号量租约后才向上抛出 `_CancelledByStop`。
3. **双锁不嵌套不变式**：
   - `ctx.result_lock`：保护 `TranslationResult` 计数、`candidate_session.accept(...)`、`completed_fps`、`started_entries`/`finished_entries`；
   - `ctx.in_flight_lock`：保护跨批次/跨插件共享字典 `in_flight_terms`；
   - **铁律**：任何方法不得在持有 `result_lock` 时获取 `in_flight_lock`，亦不得在持有 `in_flight_lock` 时获取 `result_lock` 或执行 LLM/磁盘 I/O。
4. **`repair_mode` 原子校验不变式**：当 `required_terms_by_entry` 非空时，跳过精确术语直填、跳过流式 `TranslationStream` 增量解析、跳过 `_RepetitionDetected` 下的缓冲截断 salvage，仅接受完整响应并对异常重复译文整条拒收。

---

## 4. 关键数据结构与模块切分（计划新增）

- `stream_repetition_guard.py`：
  - `max_consecutive_repeat(text: str) -> int`
  - `is_translation_abnormal(original: str, translation: str) -> bool`
  - `detect_stream_repetition(buffer: str | list[str], max_orig_repeat: int = 0) -> tuple[bool, int]`
  - `salvage_from_repetition_buffer(buffer: str | list[str], expected_keys: set[str], max_orig_repeat: int = 0) -> dict[str, str]`
  - `_RepetitionDetected(Exception)`
- `dynamic_term_extractor.py`：
  - `DynamicTermExtractor`：封装自动名称术语入库（`AUTO_TERM_CONTEXTS`）与对话批次 `StableContentBatcher` + `NounExtractor` 抽取，接收显式 `extractor`、`term_mgr`、`term_writer`、`observer`。
- `batch_translation_runner.py`：
  - `@dataclass(frozen=True, slots=True) class BatchRunContext`：显式持有 `llm_client`、`prompt_builder`、`term_mgr`、`term_extractor`、`candidate_session`、`llm_config`、`max_output_tokens`、`prepared_names`、`defer_generated_terms`、`in_flight_terms`、`in_flight_lock`；
  - `monitored_chat(...)` 与 `BatchTranslationRunner.run_batch(...)`。
- `postprocess_bridge.py`：
  - `run_translation_post_process(...)`：封装 `proofread` 单阶段与严格多阶段 `PostProcessWorkload` + `PostProcessExecutionService` 装配与执行，调用 S02 `PostProcessor` 公开 checker 工厂。

---

## 5. 依赖有序的实现步骤与验证

1. 编写 `tests/ai_translator/test_translator_stream_retry_and_cancel.py` 锁定上述 4 条不变式并在现状下跑通。
2. 抽离无状态 `stream_repetition_guard.py`，在 `AutoTranslator` 保留静态方法薄转发。
3. 抽离 `dynamic_term_extractor.py` 与 `postprocess_bridge.py`。
4. 抽离 `batch_translation_runner.py`；为兼容直接调用 `translator._run_batch(...)`（未先调 `translate()`）的单测，在 `AutoTranslator._run_batch` 薄委托中按当前 `self._llm` / `self._candidate_session` 即时构造回退 `BatchRunContext`。
5. 运行 `uv run pytest tests/ai_translator tests/application/translation tests/ui/characterization/test_ai_translator_contract.py -q` 与 `uv run python scripts/audit_modularity.py`，下调并移除 `translator.py` 棘轮条目。
