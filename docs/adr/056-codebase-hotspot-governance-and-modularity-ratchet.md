# ADR-056：全仓热点模块职责收敛模式、并发边界与分级棘轮门禁

- **状态**：提议（2026-12-08）
- **日期**：2026-12-08
- **对应需求**：[FR34](../requirements/hotspot-modularity-governance.md)、[NFR1.1～NFR1.7](../requirements.md#非功能需求增量)
- **实施计划**：[hotspot-modularity-governance](../../plans/hotspot-modularity-governance/plan.md)（草稿）
- **关联 ADR**：[ADR-008](008-smart-assistant-code-layering.md)、[ADR-016](016-modular-monolith-application-composition.md)、[ADR-018](018-project-session-persistence-v2.md)、[ADR-019](019-unified-task-runtime.md)、[ADR-020](020-high-performance-ui-foundation.md)、[ADR-021](021-ui-presentation-modularization.md)、[ADR-034](034-project-terminology-build-versioning-reporting.md)、[ADR-048](048-ai-project-concurrency-and-terms.md)、[ADR-054](054-project-storage-and-independent-tasks.md)
- **扩展关系**：将 ADR-008 与 ADR-021 的局部模块粒度规则升级为覆盖全仓 `src/transbridge/` 的分级棘轮门禁，并补充有状态并发核心、UI 反向宿主解耦与宽接口仓储的拆分架构契约；不改写 FR10 与 FR25 的历史完成结论。

---

## 背景与约束

对 `src/transbridge/` 共 1,580 个 `.py` 模块的静态扫描与源码抽检表明，随着多插件并发（ADR-048）、项目独立存储与驻留分页（ADR-054）、术语方案（ADR-039）及 UI 细节硬化等能力连续合入，仓库重新形成了 **83 个**超过复审线（`>500` 行或 `>30` 方法）的生产模块，其中 **16 个**突破硬门槛（`>700` 行或 `>40` 方法），另有 **8 个**处于 `688–696` 行或 `39–40` 方法的破线边缘：

| 层次 / 模块（现有路径） | 规模现状 | 核心耦合与架构隐患 |
|---|---:|---|
| `ai_translator/translator.py` (`AutoTranslator`) | 1507L / 13m | `translate`（655L）与 `_run_batch`（384L）混装预算限流包装、术语预热、流式增量解析与重复截断抢救、递归对半重试、双锁（会话 `lock` + `_in_flight_lock`）、`_CancelledByStop(BaseException)` 控制流及后处理桥接（越界读取 `post_processor._checkers`） |
| `application/projects/lifecycle.py` (`ProjectLifecycleService`) | 1253L / 28m | 同一 `RLock` 下承载两阶段切换、分段锁写盘保存（`save_active`）、锁内重入保存确认（`_pending_variant_check` → `reconcile_variant_save`）、持锁外部任务许可回调（`commit_mutation`）、工程删除跨表失效与导出版本租约 |
| `ai_translator/post_processor/post_processor.py` (`PostProcessor`) | 1125L / 16m | `process_entries`（440L）五阶段并发编排 + 跨类反射私有 `_arbiter._quick_decide` + 尾部约 145 行零调用且局部字典失效的遗留 `_auto_fix` / `update_entry_stages` 死代码 |
| `smart_assistant/graph_executor.py` (`GraphExecutor`) | 976L / 34m | 线性/Kahn 拓扑构图、护栏与 HITL 条件变量等待、工作线程并发节点调度与跨线程裸读写 `_active_checkpoint_completed` / `_active_checkpoint_results` 故障注入耦合 |
| `ai_translator/term_database.py` (`TermDatabaseManager`) | 974L / 35m+8m | `DynamicTermDatabase` 原地 `setattr` 刷新、多源加载磁盘缓存、4 层字面/作用域匹配与受 `_vector_lock` 保护的快照向量检索同处一类 |
| `ui/workbench/step2.py` (`Step2PreviewWidget`) + `translation_table.py` (`TranslationTable`) | 869L/52m + 474L/41m | 继承 `WorkflowPresentationMixin`；与 `WorkbenchProjectPaging(self)`（491L/38m）、`WorkbenchRowSelection(self)`、`EntryRefresh(self)` 形成星型反向读写宿主私有字段；`translation_table` 与 `translation_table_delegate` 循环导入并越界读 `table._entry_labels`；长生命周期 `AppContext` 信号未在关闭路径显式解绑 |
| `converter/translation_entry_collection.py` (`TranslationEntryCollection`) | 809L / 44m | 主索引/V2 `ChangeSet` 权威修订与 EET/XT/SST/Plugin/Strings 历史导入及 JSON/DSD 序列化混装，被 43 个生产模块与 165 个测试文件直接引用 |
| `ai_translator/post_processor/llm_arbiter.py` (`LLMArbiter`) | 804L / 13m | TOML 提示词契约校验（与同包 `llm_refiner` / `polisher` / `quality_gate` 四处重复）、无 LLM 快判规则与批量响应编解码混装 |
| `application/io/legacy_adapters.py` / `bootstrap/terminology.py` / `application/terminology/models.py` | 780L / 722L / 735L | 多格式适配器同文件聚合；组合根夹带 5 个同步/入站适配器与回声冻结查询；35 个带领域校验不变量的模型跨 4 个子聚合聚于单文件 |
| `ui/context.py` (`AppContext`) / `persistence/terminology/repository.py` (`SqliteTerminologyRepository`) | 717L/87m + 634L/52m | ADR-018 过渡兼容门面越过 700L；SQLite 术语仓储虽挂载 `SqlitePublishRepository` 仍滞留 `publish_version` 等重逻辑，同契约 `InMemoryTerminologyRepository` 已达 40m 临界线 |

同时，既有门禁 `scripts/audit_ui_modularity.py` 存在三项结构性失效：
1. **覆盖面仅限 `ui/`**，后端与非 UI 跨层反向导入（如 `smart_assistant/tools/tool_proofreader.py` 导入 `transbridge.ui`）无自动拦截；
2. **预警与阻断混同**：将 `501–700L` / `31–40m` 复审提示直接计入非零退出码，当前累积 **105 条**报错（含 26 条 `import-cycle`、43 条 `private-component-access` 及 `visual_style.py` 7 条样式循环导入），导致门禁长期处于破窗红灯；
3. **AST 私有跨访盲区**：仅检查 `self._a._b`，漏检了 `self.host._entries`、`self.preview._table` 及局部变量 `table = self.parent(); table._entry_labels` 等利用公有宿主属性绕过审计的伪拆分模式。

---

## 决策

### 1. 建立全仓两级（ERROR / WARNING）棘轮式静态审计门禁

将模块化静态门禁升级为全仓覆盖（保留 `scripts/audit_ui_modularity.py` 作为兼容入口或委托至全仓 `scripts/audit_modularity.py`（计划新增）），严格执行两级退出码与棘轮水位机制：

```mermaid
flowchart LR
    A["全仓 src/transbridge/*.py 扫描"] --> B{"永久静态豁免?<br/>(生成代码 / 纯静态目录)"}
    B -->|是| Z["跳过数值阈值<br/>仍检查跨层/循环导入"]
    B -->|否| C{"违反硬门槛或边界规则?<br/>(>700L / >40m / 导入环 / 越层 / 私有跨访)"}
    C -->|否| D{"处于复审预警区?<br/>(501-700L / 31-40m)"}
    D -->|是| W["输出 WARNING 清单<br/>退出码 0（禁增新职责）"]
    D -->|否| G["PASS（退出码 0）"]
    C -->|是| E{"已登记过渡棘轮基线<br/>且实测值 <= 水位上限?"}
    E -->|是| R["输出 RATCHET 跟踪提示<br/>退出码 0（只许下调）"]
    E -->|否| F["输出 ERROR 阻断<br/>退出码 1"]
```

1. **阻断级（`ERROR`，退出码 `1`）**：
   - 物理行数 `>700` 或类方法数 `>40`（超出已登记棘轮水位或未登记文件）；
   - 模块间导入环（`ui/` 内继续含 `TYPE_CHECKING` 环治理以对齐 ADR-021；全仓运行期顶层导入环零容忍）；
   - 跨层反向依赖：`converter`、`parser`、`application`、`persistence`、`infra`、`ai_translator`、`smart_assistant`、`paratranz`、`fomod` 任何模块导入 `PyQt6` 或 `transbridge.ui`（仅 `ui/`、`entrypoints/gui.py`、`main.py` 及显式桌面组合边界允许）；UI `*_view.py`/`view.py` 直接导入 `infra`/`persistence`；
   - 跨组件私有访问：同时拦截 `self._x._private` 与 `self.<known_host_or_collaborator>._private`（覆盖 `host`、`preview`、`view`、`window`、`panel`、`table`、`controller` 等反向引用属性）；
   - 父链窗口查找与模块级可变 Qt 单例。
2. **提示级（`WARNING`，退出码 `0`）**：`501–700L` 与 `31–40m` 仅输出职责复审清单，不在干净基线上制造破窗红灯。
3. **棘轮（Ratchet）与豁免分类纠偏**：
   - 存量待治理违规项登记精确 `(max_lines, max_methods, owner, reason, expires_when)` 水位上限，每完成一个拆分 Story 必须在同一提交中下调或删除该条目；
   - **仅** `parser/eet_number_unicode.py`（脚本生成）与 `ui/shell/context_help_topics.py`（纯静态帮助目录）列为静态阈值豁免；
   - **驳回**将 `application/terminology/models.py`（含 35 个带领域校验不变量的子聚合模型）与 `ui/foundation/visual_style.py`（近期高频演进且含 7 条循环导入的 QSS 编译入口）作为纯数据豁免；`persistence/terminology/schema.py` 与 `persistence/v2/schema.py` 统一归入复审观察哨（`<700L` 封顶，不贴“纯数据”标签）。

---

### 2. 有状态并发与事务核心采用“单锁宿主 + 无状态纯函数策略 + 无锁局部容器”拆分模式

针对持有 `RLock`/`Lock`、`Condition`、代际计数器（`generation`）或跨线程状态机的后端核心服务，**严禁拆分为多个共享同一把锁或相互回调的有状态 `*Coordinator` / `*Manager` 子类**，统一采用以下三层结构：

```text
Authoritative Stateful Service (唯一持有 Lock / Generation / Active Pointer / UoW & Event 临界区)
   ├── Stateless Guard & Transition Functions (纯函数：输入当前不可变快照与参数 -> 返回 DomainError 或新候选快照)
   └── Lock-Free Scoped Sub-Container (无锁局部容器：如 ExportLeaseRegistry，仅由宿主在自身锁内调用)
```

- **`ProjectLifecycleService` 边界契约**：
  - `ProjectLifecycleService` 继续唯一拥有 `_lock (RLock)`、`_active`、`_generation`、`_save_in_flight`、`_pending_variant_check` 及 UnitOfWork 提交与 `_event_publisher` 发布顺序；
  - 保留 `save_active`“锁内置 `_save_in_flight` → 释放锁写盘 → 重获锁核验身份确认”与 `prepare_transition(SAVE)`“持外层 `RLock` 重入 `save_active`”的精确锁语义，以及 `_pending_variant_check` 在锁内重入执行 `reconcile_variant_save` 改写 `_active` 后的陈旧拦截；
  - 将各 `commit_*` 方法中重复的上下文/版本前置校验、候选 `ActiveProject` 装配与翻译对齐 epoch 计算抽为无状态纯函数模块（计划新增 `application/projects/lifecycle_guards.py`、`active_content_commits.py`）；`ExportLeaseRegistry`（计划新增 `application/projects/export_leases.py`）作为无锁纯内存表由宿主在 `_lock` 内调用，并在 `accept_project_deletion` 同一临界区内执行 `clear()`。
- **`AutoTranslator` 边界契约**：
  - 每次 `translate()` 运行构造显式不可变上下文 `BatchRunContext`（计划新增，携带当次限流包装后的 `LLMClient`、`candidate_session`、会话 `lock`、共享 `_in_flight_lock` 与回调），传递给 `BatchTranslationRunner`（计划新增），消除对 `AutoTranslator` 运行期可变实例属性的隐式耦合；
  - **严格保留两项并发/异常不变式**：① `_CancelledByStop` 必须继续继承 `BaseException` 以穿透多层对半递归重试中的 `except Exception:`，且请求取消后必须 `Thread.join()` 等待底层 provider 退出以排空 `AiRequestBudget` 租约；② 会话 `lock` 与 `_in_flight_lock` 严格独立、禁止嵌套获取；
  - `AutoTranslator` 保留 `_run_batch`、`_monitored_chat`、`_update_dynamic_terms`、`_extract_dialogue_terms` 薄委托入口与 `_CancelledByStop` 导出以兼容存量单测；后处理桥接通过 `PostProcessor` 新增公开工厂获取默认检查器，废止读取私有 `post_processor._checkers`。
- **`TaskRuntime` 与 `GraphExecutor` 边界契约**：
  - `TaskRuntime`（703L/36m）的作业状态转换与一次性 `CommitPermit` 仲裁必须留在同一把 `_lock` 内以防取消与提交竞态；仅外移模块顶部纯校验函数使文件退回 `<700L`，不硬拆状态机；
  - `GraphExecutor` 先剥离纯无状态的线性/Kahn 拓扑图编译器 `StepPlanGraphCompiler`（计划新增），再将跨线程共享的 `completed`、`results`、分支/循环/HITL 记录收敛进带同步锁保护的 `GraphExecutionState`（计划新增），消除故障注入持久化跨线程裸读主线程可变集合的竞态，并保持 `GraphCheckpointFault` 直抛契约。
- **`TermDatabaseManager` 边界契约**：
  - `DynamicTermDatabase` 独立成模块时保留 `load()` 原地 `setattr` 刷新既有 `TermEntry` 实例的语义（避免合并视图持有的引用陈旧）；语义检索协作者必须整体封装 `_vector_lock`、`_vector_snapshot_identity` 与 `_vector_index`，确保“作用域快照身份核验 → 按需重建 → 批量检索”在同一互斥区内执行。

---

### 3. UI 展示层执行“自底向上单向依赖 + 模型角色解耦委托 + 幂等订阅句柄”

在 ADR-021 基础上，针对工作台与高频 UI 模块确立三条强制解耦规则：

1. **禁止星型反向宿主引用（切断 `self.host` / `self.preview` 私写）**：
   - 新提取的 `Step2FilterBarController`、`Step2EntryActionsController`、`TableColumnHeaderController`、`TableSelectionSnapshot`（均为计划新增）严禁接收或保存 `Step2PreviewWidget` 宿主实例；
   - 移除 `WorkflowPresentationMixin` 多重继承，改为显式持有状态投影协作者；
   - 收敛 `WorkbenchProjectPaging` 直接改写 `host._entries`、`host._entry_labels`、`host._filtered_total`、`host._summary` 的反向通道，改为通过窄投影回调单向交付分页结果与统计快照；同时保留 `Step2PreviewWidget._category_filters` 等兼容属性与 `FiltersView` 内部可变集合的共享引用语义，防止原地 `.clear()` 失效。
2. **通过 Qt Model 数据角色（或窄函数接口）切断 View ↔ Delegate 循环导入**：
   - `TranslationThemeDelegate` 不再导入 `TranslationTable`（含 `TYPE_CHECKING`），亦不再通过 `self.parent()._entry_labels` 越界取色；改由 `TranslationTableModel.data()` 通过专用自定义 `ItemDataRole`（或构造期注入的只读 `LabelColorResolver` 回调）直接返回标签前景色标识。
   - `ThemeService`、`visual_style.py` 与各子样式模块（`*_style.py`）之间的 7 条循环导入，通过将只读 `ThemeSnapshot` / 令牌协议下沉至独立基础类型模块（不反向导入 `theme_service.py`）彻底解环。
3. **非 `QObject` 控制器显式订阅生命周期**：
   - PyQt6 对连接到信号的普通 Python 方法或 lambda **不会**在宿主 Widget 销毁时自动断开。凡订阅 `AppContext`、`ThemeView` 等长生命周期对象信号的控制器/绑定器，必须统一登记可释放连接句柄并在宿主 `closeEvent` 及 `destroyed` 路径幂等执行 `close()`，确保窗口关闭后零悬挂回调。

---

### 4. 宽协议集合、仓储与遗留死代码的演进边界

1. **根因删除零调用死代码**：确认在 `src/` 与 `tests/` 均无任何引用的失效历史代码（如 `PostProcessor._auto_fix`、`_fix_*`、`update_entry_stages`）直接从源码删除，禁止包装为 `LegacyFormatAutoFixer` 等新模块；阶段提示词 TOML 加载与变量契约校验统一收敛至 `ai_translator/post_processor/prompt_contract.py`，消除同包四处重复实现。
2. **`TranslationEntryCollection`“外迁实现 + 删私有静态辅助 + 保公开薄转发 + 弃用引导”**：
   - 将 EET/XT/SST/Plugin/Strings 导入匹配与 JSON/DSD 序列化迁至 `converter/collection_legacy_imports.py` 与 `converter/collection_io.py`（计划新增），导入更新通过集合受锁原子批量替换原语执行，严格保持 `collection_revision` 按更新条数递增、单次 `_build_external_index` 重建与 `change_journal` 批次通知语义；
   - 迁出 `_type_field_base`、`_form_id_from_entry_id` 等私有静态辅助函数，使原类在**保留全部公开薄转发方法**的前提下直接降至 `<420L / ≤38m`（退出双硬门槛），并对已被 V2 `FormatAdapter` 覆盖的旧格式导入入口发出 `DeprecationWarning`。
3. **项目术语模型分包重导出与仓储窄端口拆分**：
   - `application/terminology/models.py` 按 ADR-034 四大子聚合拆分为同包 `build_models.py`、`draft_models.py`、`version_models.py`、`report_models.py`（计划新增），由 `models.py` 保持 `__all__` 全量重导出；
   - `SqliteTerminologyRepository` 先将滞留的 `publish_version`、`direct_canonical_diff`、`list_versions` 下沉至子 Store 并合并重复的 `effective_ref` / `effective_version_ref`；随后在 `application/terminology/ports.py` 按 Build、Draft、Version、Report、Artifact/Changelog 拆分为窄读写 Protocol，引导应用层用例按需依赖窄端口而非 52 方法宽门面，同步解除 `InMemoryTerminologyRepository`（40m）的破线压力。

---

## 备选方案对比

| 候选方案 | 优点 | 缺陷与拒绝原因 | 结论 |
|---|---|---|---|
| **方案 A：仅修 UI 3 个硬红灯，维持 500L/30m 阻断，不建全仓棘轮** | 初始脚本改动最小 | UI 剩余近百条预警/循环导入仍使门禁长期 `exit 1` 失灵；后端 6 个 `688–695L` 文件随时静默破 `700L` | 拒绝 |
| **方案 B：将 `ProjectLifecycleService`、`Step2` 等拆为多个共享锁/共享 `self` 的 `*Coordinator` 或 Mixin** | 单文件行数和类方法数下降最快 | 破坏分段 `RLock`、重入保存与 `TaskRuntime` 锁序安全，制造跨文件星型私有状态改写与悬挂 Qt 回调，违反 `AGENTS.md` | 拒绝 |
| **方案 C：激进删除 `TranslationEntryCollection` 旧方法与 `AppContext` 兼容属性** | 类方法数一步降到 `<25m` | 立刻击穿 43 个生产模块与 200+ 测试文件的公共契约，变更爆炸半径失控，违反 ADR-018/021 迁移门禁 | 拒绝 |
| **方案 D（推荐）：全仓分级棘轮门禁 + 单锁宿主配纯函数策略 + UI 自底向上单向解耦 + 宽接口薄转发/窄端口渐进演进** | 门禁即刻转绿锁死增量；零并发锁模型改动；100% 保持公共 API 与测试兼容；每棒可独立小 PR 回退 | 需要先补齐特征/并发/生命周期基线测试，并分阶段推进窄端口迁移 | **采用** |

---

## 影响、风险与缓解

- **正面影响**：消除全部非豁免 `>700L` / `>40m` 硬门槛债务与 `ui/` 循环导入；模块化门禁从“局部破窗红灯”升级为“全仓持续绿灯棘轮”；高频修改点（`step2.py`、`translator.py`、`visual_style.py`）合并冲突率显著下降。
- **关键风险与缓解**：
  1. *Qt 销毁竞态风险*：纯 Python 控制器连接 `AppContext` 导致野回调 → 强制通过可测试的“创建-发射信号-关闭销毁-再发射信号”生命周期回归用例门禁。
  2. *流式取消预算泄漏风险*：拆分 `AutoTranslator` 改变异常捕获层级 → 专项单测锁定 `_CancelledByStop(BaseException)` 直通与 `AiRequestBudget` 活跃计数归零。
  3. *伴生文件挤压膨胀风险*：拆 `lifecycle.py` 时将逻辑推向 `gui_facade.py`（638L/34m）→ 全仓棘轮门禁同时监控伴生预警文件规模不劣化。

---

## 迁移与回退策略

1. **演进顺序**：Phase 0（门禁分级棘轮 + `runtime.py`/`context.py` 微收口）→ P0-1（`post_processor` 死代码清理与 `llm_arbiter`）→ P0-2（`translation_table` → `step2` → `project_paging` 自底向上解耦）→ P0-3（`translator` 流式与批次隔离）→ P0-4（`lifecycle` 纯函数守卫与无锁租约表）→ P1（`models`/`legacy_adapters`/`bootstrap` 快赢 → 术语仓储下沉 → `term_database`+`term_vector_index` → `graph_executor` → `translation_entry_collection`）→ P2（`visual_style` 等全部 UI 循环导入/私有跨访清零 + 窄端口演进）。
2. **回退边界**：所有重构均为进程内结构收敛，不涉及磁盘 Schema 升级、用户项目文件迁移或外部协议变更。任一 Story 若在 QA 阶段暴露行为或性能回归，可按单个 Story 提交直接 `git revert` 并恢复对应棘轮基线水位，不影响前序已验收切片。
