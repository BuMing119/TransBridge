# Story-05：`ProjectLifecycleService` 单锁状态机保真、纯函数前置守卫与无锁导出租约表

- **所属计划**：[hotspot-modularity-governance](../plan.md)
- **状态**：草稿（2026-12-08）
- **优先级**：P0-4
- **架构依据**：[ADR-056](../../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md)、[ADR-018](../../../docs/adr/018-project-session-persistence-v2.md)、[ADR-035](../../../docs/adr/035-authoritative-project-mutations-and-recoverable-save.md)、[ADR-054](../../../docs/adr/054-project-storage-and-independent-tasks.md)

---

## 1. 目标与原始验收标准

在**绝对不拆分 `_lock (RLock)`、不引入多有状态 Coordinator 交叉锁、不改变 `generation` 单调递增与分段保存/重入确认语义**的前提下，通过提取无锁导出租约容器与无状态前置校验/候选装配纯函数，将 `src/transbridge/application/projects/lifecycle.py`（1,253L / 28m）收敛至 `<550L / ≤28m`，同时确保上游 `gui_facade.py`（638L / 34m）零膨胀。

- [ ] 拆前核实并补齐分段锁保存窗口竞态、`prepare_transition(DirtyDecision.SAVE)` 持锁重入、`_pending_variant_check` 重入替换 `_active` 后返回 `SOURCE_UPDATE_STALE`、`accept_project_deletion` 跨表原子失效测试。
- [ ] `ProjectLifecycleService` 继续唯一持有 `_lock (RLock)`、`_active`、`_generation`、`_save_in_flight`、`_pending_variant_check`、`_issued_tokens` 及 UnitOfWork 与 `_event_publisher` 提交临界区。
- [ ] 拆出无锁局部容器 `export_leases.py`（`ExportLeaseRegistry`）以及无状态纯函数模块 `lifecycle_guards.py` 与 `active_content_commits.py`。
- [ ] `lifecycle.py` 降至 `<550L / ≤28m` 并移除门禁棘轮豁免；`application/projects/gui_facade.py` 规模零增长。

---

## 2. 前置依赖与并发风险剖析（为何禁止拆为 4 个有状态 Coordinator）

- **前置依赖**：S01（全仓棘轮门禁锁定 `lifecycle.py` 与伴生 `gui_facade.py` 水位）。
- **核心共享状态交织矩阵**（实测源码 `lifecycle.py:85-1215`）：

| 操作方法 | `_lock` 模式 | 读写状态集合 | 重入 / 外部锁耦合 |
|---|---|---|---|
| `prepare_transition` | 全程持 `RLock` | 读 `_active`/`_generation`；写 `_prepared`/`_issued_tokens` | `DirtyDecision.SAVE` 时**持锁重入** `save_active`（递归深度=2，写盘期间仍持锁） |
| `save_active` | **三段式**：持锁捕获 → **释锁写盘** → 重获锁确认 | 读写 `_active`/`_save_in_flight`/`_pending_variant_check`；读 `_generation` | 锁内触发 `_check_pending_variant_save` → 重入执行 `reconcile_variant_save` |
| `commit_active_variant` / `commit_active_content` / `reconcile_variant_save` | 全程持 `RLock` | 读写 `_active`/`_generation`/`_pending_variant_check`；读 `_save_in_flight` | **持 `_lock` 期间**回调外部 `commit_mutation(publish)`（即 `TaskRuntime.try_commit` 锁）与 `_event_publisher` |
| `accept_project_deletion` | 全程持 `RLock` | 置 `_active=None`、`+= _generation`、释放并清空 `_prepared`、清空 `_exports` | 同一代际内跨表原子清空切换令牌与导出租约 |
| `acquire_export_lease` / `validate_export_lease` | 全程持 `RLock` | 读 `_active`/`_generation`；读写 `_exports`/`_issued_tokens` | 与 `_prepared` 共用 `_issued_tokens` 单调防重集合 |

> **架构红线**：若拆为各自持锁或相互持有引用的 `TransitionCoordinator`、`VariantContentCommitter`、`ProjectMutationCoordinator`、`ExportLeaseRegistry`，极易在 `TaskRuntime._lock ↔ Lifecycle._lock` 之间产生锁序死锁，或打断 `accept_project_deletion` 与 `_pending_variant_check` 的跨状态原子性。

---

## 3. 安全切分模块与纯函数接口设计（计划新增）

1. **`src/transbridge/application/projects/export_leases.py`（无锁局部容器）**：
   - `class ExportLeaseRegistry`（内部**不建锁**，注释与文档契约声明由宿主在 `ProjectLifecycleService._lock` 内调用）：
     - `acquire(active: ActiveProject | None, generation: int, context: RequestContext, allocate_token: Callable[[Mapping[str, Any]], str]) -> OperationResult[dict[str, Any]]`
     - `validate(token: str, active: ActiveProject | None, generation: int, context: RequestContext) -> OperationResult[dict[str, Any]]`
     - `clear() -> None`（供 `accept_project_deletion` 调用）
2. **`src/transbridge/application/projects/lifecycle_guards.py`（无状态纯校验与结果构造）**：
   - 集中收拢当前分散在 10 个方法中的纯校验函数（均只接收值参数，返回 `OperationResult | None`）：
     - `parse_dirty_decision(...)`
     - `validate_target_context(target, context)`
     - `require_active_project_for_update(active, project, expected_project_revision, current_generation, expected_generation, require_clean, context)`
     - `require_active_variant_for_change(active, change_set, expected_project_revision, context)`
     - `require_active_variant_for_content(active, project, variant, expected_project_revision, expected_variant_revision, current_generation, expected_generation, context)`
     - `require_provisioning_preconditions(active, current_generation, provisioning, candidate, expected_generation, expected_active_signature, context)`
     - `require_snapshot_preconditions(active, name, context)`
     - `lifecycle_failed(...)` / `lifecycle_from_exception(...)` / `safe_rollback_uow(...)` / `publish_event_safely(...)`
3. **`src/transbridge/application/projects/active_content_commits.py`（无状态候选快照与对齐 epoch 计算）**：
   - `is_noop_content_commit(...) -> bool`
   - `build_updated_active_content(active, project, variant, *, persisted, missing_inputs, source_additions) -> ActiveProject`
   - `compute_reconciled_variant_candidate(active, save, observed_revision, observed_entries) -> tuple[ActiveProject, frozenset[EntryKey]]`（承载 `DeferredVariantRows.overlay` 前像恢复与 `changed_translation_keys` 纯计算）
   - `rebased_activated_candidate(candidate, activation) -> ActiveProject | None`

---

## 4. 依赖有序的实现步骤

1. **核实并补强并发/重入回归基线**：检查 `tests/application/projects/test_lifecycle.py` 与 `tests/persistence/v2/test_lifecycle_save_transactions.py`，补齐任何缺失的分段锁窗口竞态、`_pending_variant_check` 重入致 `SOURCE_UPDATE_STALE` 及 `accept_project_deletion` 同时失效导出租约的断言。
2. **提取 `export_leases.py`**：将 `acquire_export_lease`、`validate_export_lease` 与 `_exports` 字典迁入无锁 `ExportLeaseRegistry`，主类在 `with self._lock:` 内单行委托，并在 `accept_project_deletion` 中调用 `self._export_leases.clear()`。
3. **提取 `lifecycle_guards.py`**：将各方法前半段的纯前置校验与文件底部的 `_failed`、`_from_exception`、`_rollback`、安全事件发布样板替换为纯函数调用（保持所有错误码 `code`、`ErrorCategory` 与中英文诊断文本逐字一致）。
4. **提取 `active_content_commits.py`**：将 `commit_transition`、`commit_provisioning`、`commit_active_content`、`reconcile_variant_save` 中的候选聚合构造与 `DeferredVariantRows` 差异键计算抽为纯函数，保留 `self._active = ...` 与 `self._generation += 1` 在主类锁内直接赋值。

---

## 5. 边界条件、验证命令与回退

- **边界条件**：
  - `commit_active_content` 无实际版本变化但传入 `commit_mutation` 时，仍须执行 `commit_mutation(accept_noop)` 校验任务提交许可是否有效（未执行时返回 `ACTIVE_CONTENT_NOT_AUTHORIZED`，见原 `lifecycle.py:765-782`）；
  - `SNAPSHOT_SAVE_FAILED` 遇到 `OSError` 时的中文可行动错误提示（原 `lifecycle.py:1234-1235`）必须原样保留；
  - `commit_project_update` 更新远端绑定元数据时必须继续保留 `Variant` 当前 `dirty` 状态与未保存编辑。
- **验证命令**：
  - `uv run python scripts/audit_modularity.py`
  - `uv run pytest tests/application/projects tests/persistence/v2 tests/integration/bootstrap -q`
- **回退**：纯内部提取、零公开签名与持久化格式变动，异常时可单提交原子回退。
