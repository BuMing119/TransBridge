# 全仓热点大文件/大类职责收敛与分级棘轮门禁治理实施计划

- **Feature slug**：`hotspot-modularity-governance`
- **状态**：草稿（2026-12-08，吸收独立架构审校意见重排；本阶段仅输出完整方案，未修改生产代码）
- **日期**：2026-12-08
- **对应需求**：[FR34](../../docs/requirements/hotspot-modularity-governance.md)、[NFR1.1～NFR1.7](../../docs/requirements.md#非功能需求增量)
- **架构契约**：[ADR-056](../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md)（提议）；协同遵循 [AGENTS.md](../../AGENTS.md#L33-L42)、[ADR-008](../../docs/adr/008-smart-assistant-code-layering.md)、[ADR-016](../../docs/adr/016-modular-monolith-application-composition.md)、[ADR-018](../../docs/adr/018-project-session-persistence-v2.md)、[ADR-019](../../docs/adr/019-unified-task-runtime.md)、[ADR-021](../../docs/adr/021-ui-presentation-modularization.md)、[ADR-034](../../docs/adr/034-project-terminology-build-versioning-reporting.md)
- **目标平台**：Windows 10/11、Python 3.12+、uv 锁定环境、PyQt6 6.5+

---

## 1. 目标与非目标

### 目标

在不改变任何文件格式字节保真度、桌面视觉布局、交互行为、并发/事务一致性及公共导入契约的前提下，按**“门禁校准锁增量 → 低耦合后端热身 → 自底向上高频 UI 止血 → 复杂流式与单锁核心收敛 → 静态快赢与底座清扫 → UI 结构清零与窄端口收口”**的顺序，系统消除全仓非豁免硬门槛热点与隐藏耦合：

1. 建立覆盖全仓 `src/transbridge/` 的两级（`ERROR` 硬门槛阻断 / `WARNING` 复审提示）棘轮门禁，修补公有宿主属性私有跨访（`self.host._private`）与非 UI 层反向导入 UI 的静态审计盲区，使模块化门禁从局部破窗红灯转为全仓常绿棘轮。
2. 零行为退化完成 16 项原始硬门槛文件（`>700L` 或 `>40m`）的治理：其中 14 项直接压回硬门槛内（P0 核心项压回 `<500–550L / ≤30m`），仅对 `AppContext`（ADR-018 过渡兼容门面方法数）保留带明确退役门禁的受控豁免，并通过子域窄端口拆分最终解除术语仓储的方法数豁免。
3. 根因清理确认零调用的失效历史死代码（如 `PostProcessor._auto_fix` 等），消除 `ui/` 现存 26 条模块导入环与 43 处跨组件私有访问违规，并对 8 个逼近硬门槛（`688–696L` / `39–40m`）的临界模块实施封顶看护与定向减重。

### 非目标

- 不变更 ESP/ESM/ESL、EET、xTranslator XML/SST、DSD JSON、ParaTranz JSON 或 `.transbridge` 工程包的存储结构与读写协议。
- 不调整任何窗口视觉风格、控件坐标、文案、快捷键或默认业务参数。
- 不将单锁强一致状态机（`ProjectLifecycleService`、`TaskRuntime`）硬拆为多个共享锁的有状态 Coordinator，亦不引入 Mixin、深层继承或 `misc.py` / `helpers.py` 杂物模块。
- 不激进删除 `TranslationEntryCollection` 或 `AppContext` 仍被生产代码与测试套件广泛调用的公开兼容方法。
- 不强制将全部 60 余个职责内聚且近期稳定的 `501–700L` 复审区模块一刀切压至 `500L` 以下。

---

## 2. 审校核实的现状基线与五项拍板决策

### 2.1 全仓实测基线（1,580 个 `.py` 文件）

- **原始命中（`>500L` 或 `>30m`）**：83 个文件；其中原始突破硬门槛（`>700L` 或 `>40m`）共 **16 个**。
- **既有 UI 门禁真实状态**：`scripts/audit_ui_modularity.py` 当前输出 **105 条阻断项**（退出码 `1`），除 `step2.py`、`context.py`、`translation_table.py` 硬门槛违规外，还包含 26 条 `import-cycle`（分布在 `ui/tools/ai_translator/` 7 条、`theme_service <-> visual_style` 7 条、`start_center` 3 条等）、43 条 `private-component-access`、2 处跨层/跨特性导入，以及将 `501–700L` / `31–40m` 复审提示直接作为失败阻断的设计缺陷。
- **审校纠偏的关键隐藏事实**：
  1. `application/terminology/models.py`（735L）包含 35 个带丰富领域不变量校验的模型，跨 4 个子聚合，**不属于**纯数据声明豁免；`ui/foundation/visual_style.py`（518L，近 100 提交修改 11 次）存在 7 条循环导入且为未收尾的 QSS 编译汇总，**不属于**静态豁免。
  2. `Step2PreviewWidget` 现有的 `WorkbenchProjectPaging(self)`、`WorkbenchRowSelection(self)`、`EntryRefresh(self)` 通过公有属性 `self.host` / `self.preview` 绕过 AST 检查并反向覆写宿主私有字段（`_entries`、`_entry_labels`、`_summary` 等），且关闭路径未显式解绑长生命周期 `AppContext` 信号。
  3. `PostProcessor` 尾部的 `_auto_fix`、`_fix_*`、`update_entry_stages`（约 145 行）在 `src/` 与 `tests/` 均**零调用**且 `_auto_fix` 仅改局部字典即丢弃，属失效死代码。
  4. `ProjectLifecycleService` 的 `save_active` 分段释放 `RLock`、`prepare_transition` 持锁重入、`_pending_variant_check` 锁内重入替换 `_active` 及持锁回调 `TaskRuntime` 许可强依赖单一锁宿主；上游 `gui_facade.py` 已达 `638L / 34m` 双预警线。
  5. 非 UI 层的 `smart_assistant/tools/tool_proofreader.py` 存在反向导入 `transbridge.ui.tools.ai_translator.reporting` 的越层违规。

### 2.2 五项已拍板工程决策（贯穿全部 Story）

| 编号 | 决策问题 | 选定方案 |
|---|---|---|
| **D1 (Q1)** | 自动化门禁范围与分级 | S01 立即上线全仓 `src/transbridge/` 两级门禁：`>700L`/`>40m`/导入环/越层/私有跨访为 `ERROR`（存量登记只降不升棘轮水位），`501–700L`/`31–40m` 为 `WARNING`（退出码 0）。 |
| **D2 (Q2)** | `TranslationEntryCollection` 兼容策略 | S10 外迁导入/序列化实现并移走 5+ 个私有静态辅助方法，**原类保留全部公开薄转发方法**（直接降至 `<420L / ≤38m` 退出双硬门槛），旧格式导入补 `DeprecationWarning` 并渐进迁移 `src/` 调用。 |
| **D3 (Q3)** | `AppContext` 与 `SqliteTerminologyRepository` 深度 | 差异化：`AppContext` 在 S01 下沉纯逻辑压至 `<620L` 并维持 ADR-018 方法数到期豁免；`SqliteTerminologyRepository` 在 S07 下沉滞留重逻辑至 `<480L`，并在 S12 拆分子域窄读写 Protocol 解除宽接口豁免（同步保护 40m 贴线的 `InMemoryTerminologyRepository`）。 |
| **D4 (Q4)** | P0 切入先后顺序 | S02 先切零 UI 耦合的 `post_processor` + `llm_arbiter` 热身 → S03 紧接自底向上治理高频 `translation_table` + `step2` → S04 拆 `translator` → S05 最后稳妥瘦身 `lifecycle`。 |
| **D5 (Q5)** | `application/terminology/models.py`（735L）处理 | 取消豁免，在 S06 按 ADR-034 四大子聚合拆分为同包 4 个子模块并由 `models.py` 100% 重导出 `__all__`。 |

---

## 3. 执行路线图与 Story 依赖总览

```mermaid
flowchart TD
    S01["S01 (Phase 0 / P0)<br/>全仓分级棘轮门禁 + AST盲区修补<br/>+ runtime/context 擦线微收口"]
    S02["S02 (P0-1)<br/>PostProcessor 死代码清理<br/>+ 共享提示词契约 + LLMArbiter 快判"]
    S03["S03 (P0-2)<br/>TranslationTable -> Step2 -> Paging<br/>自底向上解耦与 Qt 信号生命周期"]
    S04["S04 (P0-3)<br/>AutoTranslator 流式重复防护<br/>+ 双锁批次隔离 + 后处理桥接"]
    S05["S05 (P0-4)<br/>ProjectLifecycleService 单锁保真<br/>+ 纯函数守卫 + 无锁导出租约表"]
    S06["S06 (P1-1)<br/>静态快赢三连：terminology/models<br/>+ legacy_adapters + bootstrap/terminology"]
    S07["S07 (P1-2)<br/>SqliteTerminologyRepository<br/>滞留版本逻辑下沉与去重"]
    S08["S08 (P1-3)<br/>TermDatabaseManager 多源/匹配/向量隔离<br/>+ TermVectorIndex 检索去重"]
    S09["S09 (P1-4)<br/>GraphExecutor 拓扑编译器<br/>+ 线程安全执行态 + 节点调度解耦"]
    S10["S10 (P1-5)<br/>TranslationEntryCollection<br/>导入/序列化外迁与薄转发弃用引导"]
    S11["S11 (P2-1)<br/>visual_style 等全部 UI 导入环<br/>与私有跨访清零 + 贴线预警组件减重"]
    S12["S12 (P2-2)<br/>术语仓储子域窄读写端口拆分<br/>与全仓棘轮基线收口终验"]

    S01 --> S02
    S01 --> S03
    S01 --> S05
    S01 --> S06
    S01 --> S08
    S01 --> S09
    S01 --> S10
    S02 --> S04
    S06 --> S07
    S03 --> S11
    S07 --> S12
    S11 --> S12
    S04 --> S12
    S05 --> S12
    S08 --> S12
    S09 --> S12
    S10 --> S12
```

| Story | 阶段/优先级 | 核心治理目标 | 前置依赖 | 详细交接指南 |
|---|---|---|---|---|
| **S01** | Phase 0 / P0 | 全仓 ERROR/WARNING 棘轮门禁、AST 盲区修补、跨层导入清零、`runtime.py`/`context.py` 擦线微收口 | 无 | [story-01](stories/story-01-modularity-ratchet-and-micro-trims.md) |
| **S02** | P0-1 | `PostProcessor` 死代码删除、阶段 TOML 契约提升、`LLMArbiter` 快判与流水线拆解 | S01 | 本计划内建 |
| **S03** | P0-2 | `TranslationTable`、`Step2PreviewWidget`、`WorkbenchProjectPaging` 自底向上反耦合与信号解绑 | S01 | [story-03](stories/story-03-workbench-table-step2-decoupling.md) |
| **S04** | P0-3 | `AutoTranslator` 流式重复防护、双锁不嵌套批次执行器、取消排空与后处理桥接 | S01, S02 | [story-04](stories/story-04-auto-translator-stream-and-batch-isolation.md) |
| **S05** | P0-4 | `ProjectLifecycleService` 单 `RLock` 保真、纯函数前置守卫/候选装配与无锁导出租约表 | S01 | [story-05](stories/story-05-project-lifecycle-pure-guards-and-leases.md) |
| **S06** | P1-1 | `terminology/models.py`、`io/legacy_adapters.py`、`bootstrap/terminology.py` 纯静态分包重导出 | S01 | 本计划内建 |
| **S07** | P1-2 | `SqliteTerminologyRepository` 滞留版本发布/差异/列表下沉与重复方法合并 | S01, S06 | 本计划内建 |
| **S08** | P1-3 | `TermDatabaseManager` 动态库/加载缓存/字面匹配/作用域向量检索隔离 + `TermVectorIndex` 去重 | S01 | 本计划内建 |
| **S09** | P1-4 | `GraphExecutor` 纯拓扑构图器、线程安全 `GraphExecutionState` 与护栏节点分发解耦 | S01 | 本计划内建 |
| **S10** | P1-5 | `TranslationEntryCollection` 历史导入/序列化外迁、公开薄转发保留与 `DeprecationWarning` | S01 | 本计划内建 |
| **S11** | P2-1 | `visual_style.py` 等 UI 循环导入与跨组件私有访问清零 + 贴线高频 UI 预警组件收敛 | S01, S03 | 本计划内建 |
| **S12** | P2-2 | 术语仓储子域窄读写 Protocol 拆分、`InMemory`/`Sqlite` 宽接口豁免解除与全仓终验 | S04～S11 | 本计划内建 |

---

## 4. 逐 Story 详细实施规格

### Story-01：全仓分级棘轮门禁、跨层修复与擦线微收口（Phase 0 / P0）

- **详细文档**：[story-01-modularity-ratchet-and-micro-trims.md](stories/story-01-modularity-ratchet-and-micro-trims.md)
- **验收标准**：
  - [ ] 新增全仓静态审计入口 `scripts/audit_modularity.py`（`scripts/audit_ui_modularity.py` 保持 CLI 参数与已有测试兼容并复用同一引擎），覆盖 `src/transbridge/` 全树：将 `>700L`、`>40m`、导入环、非 UI 包导入 `PyQt6`/`transbridge.ui`、`view-infra-import`、`private-cross-feature-import`、`private-component-access`、`parent-lookup`、`module-ui-singleton` 设为 `ERROR`；将 `501–700L`、`31–40m` 设为非阻断 `WARNING`。
  - [ ] 升级 `private-component-access` 规则，识别 `self.<collaborator_or_host>._private`（含 `host`、`preview`、`view`、`window`、`panel`、`table` 等公有宿主属性）与 `self.parent()._private` 直接链式访问。
  - [ ] 登记静态豁免（`parser/eet_number_unicode.py`、`ui/shell/context_help_topics.py`）与存量待治理文件的精确棘轮水位表（`max_lines` / `max_methods` / `owner` / `reason` / `expires_when`），使当前干净工作区门禁退出码转为 `0`，且任何超水位或新越线修改立即返回 `1`。
  - [ ] 消除非 UI 层唯一反向依赖：将 `ui/tools/ai_translator/reporting.py` 中纯数据结构与统计函数 `report_overview` 下沉至 `application/translation/`（UI 原处重导出），`smart_assistant/tools/tool_proofreader.py` 改为导入 `application` 层。
  - [ ] 完成两处零状态风险微收口：`application/tasks/runtime.py` 外移顶部纯校验函数 `_validate_progress` 至同包 `models.py`（压回 `<685L`，不触碰 `TaskRuntime` 锁与状态机）；`ui/context.py` 外移精确标签键转换与 ParaTranz 成员权限纯计算函数（压回 `<620L`，方法数保留 ADR-018 到期豁免）。
- **文件落点**：
  - 新增 `scripts/audit_modularity.py`、`tests/contracts/test_codebase_modularity_audit.py`
  - 修改 `scripts/audit_ui_modularity.py`、`tests/contracts/ui/test_ui_modularity_audit.py`
  - 新增 `src/transbridge/application/translation/report_overview.py`（或并入现有报告模型模块）；修改 `src/transbridge/ui/tools/ai_translator/reporting.py`、`src/transbridge/smart_assistant/tools/tool_proofreader.py`
  - 修改 `src/transbridge/application/tasks/runtime.py`、`src/transbridge/application/tasks/models.py`
  - 新增 `src/transbridge/ui/paratranz_permissions.py`（或并入 `project_labels.py` / `projection_types.py`）；修改 `src/transbridge/ui/context.py`
- **实施步骤**：先抽取并测试全仓 AST 审计与棘轮校验器；迁移 `report_overview` 解开 `smart_assistant -> ui` 依赖；对 `runtime.py` 与 `context.py` 执行纯函数外提；冻结精确棘轮基线并验证人工劣化样本稳定报错。
- **验证方式**：`uv run python scripts/audit_modularity.py`、`uv run python scripts/audit_ui_modularity.py`、`uv run pytest tests/contracts tests/application/tasks tests/integration/gui/test_app_context_projection.py tests/smart_assistant -q`。

---

### Story-02：后处理死代码清理、共享提示词契约与快速裁决拆解（P0-1）

- **验收标准**：
  - [ ] 在改动前补齐 `PostProcessor.process_entries` 五阶段端到端特征单测，覆盖无 LLM 快判分流、单批异常时 `StrictExecutionEvidence` 守卫、`apply_changes=False` 预览零写回、暂停恢复与停止取消。
  - [ ] 从 `post_processor.py` 直接删除全仓零调用的 `_auto_fix`、`_fix_placeholder_spaces`、`_fix_format_tag_case`、`_fix_simple_quotes`、`update_entry_stages`（不新建 `LegacyFormatAutoFixer`）。
  - [ ] 在 `ai_translator/post_processor/prompt_contract.py` 提供通用阶段 TOML 加载与 System/User 模板校验回退工具，`llm_arbiter.py` 拆出 `arbiter_prompts.py`（默认模板与单条/批量消息格式化）与 `arbiter_quick_rules.py`（公开无状态 `quick_decide` 与 `rule_based_decide`，消除 `getattr(self._arbiter, "_quick_decide")` 私有反射）。
  - [ ] `post_processor.py` 拆出 `pipeline_runner.py` 承载五阶段批次并发调度与 `StrictExecutionEvidence` `finally` 发布协议，并在 `PostProcessor` 暴露公开的 `build_default_checkers(...)` / `checkers` 只读属性供 `AutoTranslator` 使用。
  - [ ] `post_processor.py` 与 `llm_arbiter.py` 均降至 `<450L`，并在棘轮基线中移除两者的 `module-size` 豁免。
- **文件落点**：
  - 新增 `tests/ai_translator/post_processor/test_post_processor_pipeline.py`
  - 修改 `src/transbridge/ai_translator/post_processor/prompt_contract.py`
  - 新增 `src/transbridge/ai_translator/post_processor/arbiter_prompts.py`（承载裁决专属默认模板与提示词渲染格式化，不与现有 `prompt_contract.py` 职责重叠）
  - 新增 `src/transbridge/ai_translator/post_processor/arbiter_quick_rules.py`（承载无 LLM 确定性快判与规则降级裁决纯函数）
  - 新增 `src/transbridge/ai_translator/post_processor/pipeline_runner.py`（承载五阶段线程池执行、暂停/停止监控与证据封口）
  - 修改 `src/transbridge/ai_translator/post_processor/llm_arbiter.py`、`src/transbridge/ai_translator/post_processor/post_processor.py`、`scripts/audit_modularity.py`
- **边界条件**：`PostProcessor`、`PostProcessorConfig`、`PostProcessExecutionResult`、`LLMArbiter`、`ArbiterDecision`、`ArbitrationContext` 原导入路径保持 100% 兼容；阶段异常红线脱敏（`client_diagnostic_redactor`）与 `finally:` 证据写入顺序不得改变。
- **验证方式**：`uv run pytest tests/ai_translator/post_processor tests/application/translation -q` 及全仓门禁检查。

---

### Story-03：Workbench 词条表、Step2 预览与异步分页的自底向上反耦合（P0-2）

- **详细文档**：[story-03-workbench-table-step2-decoupling.md](stories/story-03-workbench-table-step2-decoupling.md)
- **验收标准**：
  - [ ] 拆前补齐三组特征与生命周期单测：① 分页未就绪时右键菜单/批量改 Stage/批量标签的 `when_ready` 排队及切换作用域 `origin` 失效丢弃；② `ResidentTableRows`、`_selected_logical_ids` 与普通 `RenderSession` 三种行源在筛选/排序/行内编辑下的选区快照一致性；③ `Step2PreviewWidget` 关闭/销毁后 `AppContext` 发射全部信号零 `RuntimeError`、零残留活跃 timer/worker。
  - [ ] `translation_table.py`（41m → `≤28m`）：由 `TranslationTableModel` 通过自定义 `ItemDataRole`（或窄色值回调）向 `TranslationThemeDelegate` 提供标签颜色，彻底消除 `translation_table <-> translation_table_delegate` 循环导入与 `self.parent()._entry_labels` 越界访问；为 `TranslationTableSorting` 增加公开只读排序状态属性消除 `_sorting._column` 违规；抽离 `table_column_header.py`（序号列宽自适应与可选列右键菜单）与 `table_selection_snapshot.py`（三行源选区读取/恢复与视口行计算）。
  - [ ] `step2.py`（869L/52m → `<500L / ≤30m`）与 `project_paging.py`（491L/38m → `≤30m`）：移除 `WorkflowPresentationMixin` 继承改为显式组合协作者；提取**不反向持有 `Step2PreviewWidget`** 的 `Step2FilterBarController`（保持 `_category_filters` 等兼容属性对 `FiltersView` 底层可变 `set` 的原地引用语义）与 `Step2EntryActionsController`（承接右键菜单、批量改 Stage、批量标签、`when_ready` 异步门与 `origin` 校验）；切断 `WorkbenchProjectPaging` 直接赋值 `host._entries` / `host._summary` 的反向写路径，改走显式投影回调；所有 `AppContext` 信号订阅通过幂等 `close()` 在关闭/销毁时显式断开。
  - [ ] 从门禁基线中移除 `step2.py`、`translation_table.py`、`project_paging.py` 的硬门槛与循环导入豁免。
- **文件落点**：
  - 新增 `tests/ui/workbench/test_step2_paging_and_lifecycle.py`
  - 新增 `src/transbridge/ui/workbench/table_column_header.py`、`src/transbridge/ui/workbench/table_selection_snapshot.py`
  - 新增 `src/transbridge/ui/workbench/step2_filter_controller.py`、`src/transbridge/ui/workbench/step2_entry_actions.py`、`src/transbridge/ui/workbench/workflow_presentation.py`（替代 `workflow_mixin.py`；若外部有导入则 `workflow_mixin.py` 仅作薄弃用兼容或验证零引用后清理）
  - 修改 `src/transbridge/ui/workbench/translation_model.py`、`src/transbridge/ui/workbench/translation_table_columns.py`、`src/transbridge/ui/workbench/translation_table_delegate.py`、`src/transbridge/ui/workbench/translation_table_sorting.py`、`src/transbridge/ui/workbench/translation_table.py`、`src/transbridge/ui/workbench/project_paging.py`、`src/transbridge/ui/workbench/step2.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/ui/workbench tests/ui/test_step2_incremental_rendering.py tests/ui/test_translation_table_model.py tests/ui/test_translation_table_reading.py tests/ui/test_translation_table_sorting.py tests/ui/layout -q` 及 UI 门禁检查。

---

### Story-04：`AutoTranslator` 流式重复防护、双锁批次执行器与后处理桥接隔离（P0-3）

- **详细文档**：[story-04-auto-translator-stream-and-batch-isolation.md](stories/story-04-auto-translator-stream-and-batch-isolation.md)
- **验收标准**：
  - [ ] 拆前补齐流式 `_RepetitionDetected` 与 `LlmStructuredOutputTruncatedError` 截断保留 + 对半递归重试、`repair_mode` 禁直填/禁流式增量抢救、`stop_event` 下 `_CancelledByStop(BaseException)` 穿透递归并 `Thread.join()` 排空 `AiRequestBudget` 租约的专项回归单测。
  - [ ] 拆出 `stream_repetition_guard.py`（最大连续重复计算、单条异常回显判定、流式缓冲截断闭合项 salvage）、`dynamic_term_extractor.py`（自动名称术语落库与对话批次名词抽取，严守 `_in_flight_lock` 与会话 `lock` 独立不嵌套纪律）、`postprocess_bridge.py`（对接 S02 公开 checker 工厂与 `PostProcessExecutionService`，消除读取私有 `post_processor._checkers`）。
  - [ ] 拆出 `batch_translation_runner.py`：以显式不可变 `BatchRunContext` 传递当次运行的限流客户端、`candidate_session`、双锁与回调，消除对 `AutoTranslator` 运行期可变属性的隐式依赖；严格保持 `_CancelledByStop(BaseException)` 继承层级与 `_monitored_chat` 的 `cancel() + t.join()` 语义。
  - [ ] `AutoTranslator` 保留 `translate()` 主控与 `_run_batch`、`_monitored_chat`、`_update_dynamic_terms`、`_extract_dialogue_terms` 薄委托入口及 `_CancelledByStop` 符号导出；`translator.py` 降至 `<500L` 并移除门禁棘轮豁免。
- **文件落点**：
  - 新增 `tests/ai_translator/test_translator_stream_retry_and_cancel.py`
  - 新增 `src/transbridge/ai_translator/stream_repetition_guard.py`、`src/transbridge/ai_translator/dynamic_term_extractor.py`、`src/transbridge/ai_translator/postprocess_bridge.py`、`src/transbridge/ai_translator/batch_translation_runner.py`
  - 修改 `src/transbridge/ai_translator/translator.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/ai_translator tests/application/translation tests/ui/characterization/test_ai_translator_contract.py -q` 及门禁检查。

---

### Story-05：`ProjectLifecycleService` 单锁保真、纯函数前置守卫与无锁导出租约表（P0-4）

- **详细文档**：[story-05-project-lifecycle-pure-guards-and-leases.md](stories/story-05-project-lifecycle-pure-guards-and-leases.md)
- **验收标准**：
  - [ ] 拆前核实并补齐并发/重入契约单测：`save_active` 释放锁写盘窗口内并发 `commit_active_variant` / `prepare_transition`、`prepare_transition(DirtyDecision.SAVE)` 持锁重入 `save_active`、`_pending_variant_check` 在 `commit_active_content` 内重入改写 `_active` 后返回 `SOURCE_UPDATE_STALE`、`accept_project_deletion` 同一临界区失效 `_active` + `_prepared` + `_exports`。
  - [ ] `ProjectLifecycleService` 继续**唯一持有** `_lock (RLock)`、`_active`、`_generation`、`_save_in_flight`、`_pending_variant_check`、`_issued_tokens` 以及 UnitOfWork 提交与 `_event_publisher` 发布边界，**不引入第二把锁或多个相互回调的有状态 Coordinator**。
  - [ ] 拆出无锁局部状态容器 `export_leases.py`（`ExportLeaseRegistry`，承载导出版本租约签发、一次性校验与 `clear()`，由宿主在 `_lock` 内调用）以及无状态纯函数模块 `lifecycle_guards.py`（上下文/活动版本/revision 前置校验与错误映射）和 `active_content_commits.py`（`commit_active_content`、`commit_provisioning`、`reconcile_variant_save` 的候选 `ActiveProject` 不可变组装与翻译 epoch 差异计算）。
  - [ ] `lifecycle.py` 降至 `<550L / ≤28m` 并移除门禁棘轮豁免；伴生上游 `application/projects/gui_facade.py`（638L/34m）行数与方法数零增长。
- **文件落点**：
  - 修改/新增 `tests/application/projects/test_lifecycle.py`、`tests/persistence/v2/test_lifecycle_save_transactions.py`
  - 新增 `src/transbridge/application/projects/export_leases.py`、`src/transbridge/application/projects/lifecycle_guards.py`、`src/transbridge/application/projects/active_content_commits.py`
  - 修改 `src/transbridge/application/projects/lifecycle.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/application/projects tests/persistence/v2 tests/integration/bootstrap -q` 及门禁检查。

---

### Story-06：术语模型、传统格式适配器与术语组合根的纯静态分包重导出（P1-1）

- **验收标准**：
  - [ ] `application/terminology/models.py`（735L → `<120L` 聚合重导出入口）：按 ADR-034 领域子聚合拆为同包 `common_models.py`/`build_models.py`（枚举、`TermScope`、`BilingualEvidence`、`TermCandidate`、`ConflictGroup`、`BuildSummary`、`BuildResult`）、`draft_models.py`（`DraftRef`、`TermDecision`、`ManualAction`、`TerminologyDraft`）、`version_models.py`（`TerminologyVersionRef`、`CanonicalChange`、`CanonicalDiff`、`TerminologyVersion`）、`report_models.py`（`TerminologyReportSnapshot*`、`ChangeLogDocument*`、`ArtifactLedgerEntry`），`models.py` 保持原有 `__all__` 35 个符号 100% 重导出。
  - [ ] `application/io/legacy_adapters.py`（780L → `<80L` 重导出入口）：拆为 `_legacy_xml_support.py`（`_LegacyFormatAdapter` 与 XML 编码/定位/节点替换公共工具）、`eet_xml_adapter.py`、`xt_xml_adapter.py`、`plugin_sse_adapter.py`，原路径重导出全部公开适配器类。
  - [ ] `bootstrap/terminology.py`（722L → `<360L`）：将 `_ProductionSyncContext`、`_ProductionSyncInputs`、`_ProductionSyncBindingResolver`、`_ProductionInboundApplication`、`_production_inbound_service` 拆至 `terminology_sync_wiring.py`，将 `freeze_echo_links` 查询组装拆至 `terminology_echo_links.py`（`ProductionTerminologyComposition.freeze_echo_links` 薄委托调用），保持 `__all__` 四项公开符号不变。
  - [ ] 三个文件全部移出门禁硬门槛棘轮清单。
- **文件落点**：
  - 新增 `src/transbridge/application/terminology/build_models.py`、`draft_models.py`、`version_models.py`、`report_models.py`；修改 `src/transbridge/application/terminology/models.py`
  - 新增 `src/transbridge/application/io/_legacy_xml_support.py`、`eet_xml_adapter.py`、`xt_xml_adapter.py`、`plugin_sse_adapter.py`；修改 `src/transbridge/application/io/legacy_adapters.py`
  - 新增 `src/transbridge/bootstrap/terminology_sync_wiring.py`、`terminology_echo_links.py`；修改 `src/transbridge/bootstrap/terminology.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/application/terminology tests/application/io tests/persistence/terminology tests/integration/bootstrap -q` 及门禁检查。

---

### Story-07：SQLite 术语仓储滞留版本逻辑下沉与方法去重（P1-2）

- **验收标准**：
  - [ ] 将 `persistence/terminology/repository.py` 中滞留的 `publish_version`（64L）、`get_version`、`effective_version`、`direct_canonical_diff`（38L）、`list_versions`（38L）及 `_require_version_ref` 下沉至 `persistence/terminology/versions.py`（或合并扩展现有的 `SqlitePublishRepository`），主类仅保留与 `_builds`/`_drafts` 一致的单行锁/事务委托。
  - [ ] 统一主类中重复定义的 `effective_ref` 与 `effective_version_ref` 实现（保留兼容别名转发，消除重复 SQL 查询块）。
  - [ ] `persistence/terminology/repository.py` 物理行数降至 `<480L`；对宽协议要求的顶层方法数登记指向 S12 窄端口改造的到期豁免。
- **文件落点**：
  - 新增 `src/transbridge/persistence/terminology/versions.py`（或扩展 `src/transbridge/persistence/terminology/publish.py`）
  - 修改 `src/transbridge/persistence/terminology/repository.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/persistence/terminology tests/application/terminology -q`。

---

### Story-08：AI 术语库多源/匹配/作用域向量隔离与向量索引去重（P1-3）

- **验收标准**：
  - [ ] `ai_translator/term_database.py`（974L/35m+8m → `<400L / ≤20m`）：
    1. `DynamicTermDatabase` 拆至 `dynamic_term_db.py`，严格保留 `load()` 对已存在 `TermEntry` 原地 `setattr` 更新（防止合并缓存引用失步）及 `@revisioned_dynamic_mutation` 修订钩子；
    2. 多源读取与磁盘 JSON 缓存（`paratranz`/`json`/`csv`/`excel`/`merged`）拆至 `term_source_loader.py`；
    3. 4 层字面扫描（正向子串、冠词规范化、词边界反向前后缀）与项目上下文作用域聚合算法拆至纯逻辑模块 `term_matcher.py`；
    4. 向量索引延迟初始化、快照身份校验、重建与检索整体封装至 `term_semantic_retriever.py`，确保 `_vector_lock`、`_vector_snapshot_identity` 与 `_vector_index` 同处同一临界区，杜绝多插件并发跨作用域串词；
    5. `term_database.py` 重导出 `DynamicTermDatabase`、`ScopedTermMatches`、`TermDatabaseManager`、`CACHE_FILES`。
  - [ ] `ai_translator/term_vector_index.py`（709L → `<660L`）：提取 `search` 与 `search_batch` 共用的相似度阈值过滤、软删除行剔除、变体识别与主术语去重辅助函数（消除约 50 行重复代码），直接退出 `>700L` 硬门槛，无需保留临时豁免。
- **文件落点**：
  - 新增 `src/transbridge/ai_translator/dynamic_term_db.py`、`term_source_loader.py`、`term_matcher.py`、`term_semantic_retriever.py`
  - 修改 `src/transbridge/ai_translator/term_database.py`、`src/transbridge/ai_translator/term_vector_index.py`、`scripts/audit_modularity.py`
  - 修改/新增 `tests/ai_translator/test_term_database.py`、`tests/ai_translator/test_term_vector_index.py`
- **验证方式**：`uv run pytest tests/ai_translator -q` 及门禁检查。

---

### Story-09：智能助手 `GraphExecutor` 拓扑构图、线程安全执行态与节点分发解耦（P1-4）

- **验收标准**：
  - [ ] 拆前补齐 `tests/smart_assistant/test_graph_executor.py` 独立契约单测，覆盖 `execute(steps)` 无依赖线性图、`depends_on` Kahn 拓扑并行与环路 `ValueError`、`ConditionNode`/`LoopNode`/`HumanConfirmNode` 断点恢复、`pause`/`resume`/`cancel` 条件变量唤醒及 `GraphCheckpointFault` 异常直通。
  - [ ] 拆出纯无状态图编译器 `step_plan_compiler.py`（承载工具可用性预检、线性/Kahn DAG 转换与 `__start__` 虚拟节点注入）。
  - [ ] 拆出线程安全的 `graph_execution_state.py`（统一使用内部锁保护 `completed`、`results`、`branch_decisions`、`loop_counters`、`hitl_results` 与 `CheckpointRecord` 序列化保存），修复工作线程 `_inject_checkpoint_fault` 持久化时跨线程裸读主线程可变集合的竞态隐患，并保持 `GraphCheckpointFault` 不被吞为普通 `StepResult(success=False)`。
  - [ ] 拆出 `graph_guard_runner.py`（before/after 护栏中间件链、权限确认 HITL 等待与 `ToolRetryExecutor` 调用包装）；`graph_executor.py` 降至 `<480L / ≤22m` 并保持零 PyQt6 依赖（ADR-008）。
- **文件落点**：
  - 新增 `tests/smart_assistant/test_graph_executor.py`
  - 新增 `src/transbridge/smart_assistant/step_plan_compiler.py`、`graph_execution_state.py`、`graph_guard_runner.py`
  - 修改 `src/transbridge/smart_assistant/graph_executor.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/smart_assistant -q` 及门禁检查。

---

### Story-10：`TranslationEntryCollection` 导入/序列化外迁、薄转发兼容与弃用迁移（P1-5）

- **验收标准**：
  - [ ] 新增 `converter/collection_legacy_imports.py`（承载 `from_eet_xml`、`update_from_eet_xml`、`from_plugin`、`apply_xt_entries`、`apply_sst_entries`、`update_from_translated_plugin`、`update_from_strings_lookup` 的解析与匹配编排）与 `converter/collection_io.py`（承载 `to_dict`、`to_export_dict`、`to_json*`、`from_json_file`、`to_dsd_json*`、`from_dsd_json_file`），同时迁出 `_type_field_base`、`_form_id_from_entry_id` 等私有静态辅助函数。
  - [ ] 历史批量导入通过集合提供的受锁批量替换接口执行，严格保持 `collection_revision` 按更新条数推进、单次 `_build_external_index` 冲突校验与 `change_journal.publish(projected, changed_keys)` 批次行为不变。
  - [ ] `TranslationEntryCollection` **保留全部公开薄转发方法**（确保 43 个生产调用方与 165 个测试文件零断裂），物理行数降至 `<420L`、方法数降至 `≤38m`（退出 `>700L` 与 `>40m` 双硬门槛）。
  - [ ] 对已被 V2 `FormatAdapter` 覆盖的旧格式导入转发方法发出 `DeprecationWarning`（`stacklevel=2`），并将 `src/transbridge/` 内部可直接替换的旧调用迁往新函数或 V2 适配器（更新对应测试的警告过滤或直接调用）。
- **文件落点**：
  - 新增 `src/transbridge/converter/collection_legacy_imports.py`、`src/transbridge/converter/collection_io.py`
  - 修改 `src/transbridge/converter/translation_entry_collection.py` 及 `src/transbridge/` 内少量旧导入调用点、`tests/converter/tests_translation_entry_collection.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run pytest tests/converter tests/parser tests/application/io -q` 及门禁检查。

---

### Story-11：UI 循环导入与跨组件私有访问清零及高频预警组件减重（P2-1）

- **验收标准**：
  - [ ] 收尾 `ui/foundation/visual_style.py`（518L → `<260L`）：将剩余壳层导航、术语工作台表面、远端目标胶囊、菜单与滚动条 QSS 拆入对应 `*_style.py` 子模块，并将 `ThemeSnapshot` 只读协议/类型下沉至 `theme_types.py`（使各 `*_style.py` 与 `visual_style.py` 不再反向导入 `theme_service.py`），一次性消除 **7 条 `foundation` 循环导入**。
  - [ ] 清零 `ui/` 其余全部 `import-cycle`、`view-infra-import`（`single_task_view.py`）与 `private-cross-feature-import`（`terminology_source_import_controller.py`），包括 `ui/tools/ai_translator/` 7 条循环导入、`start_center` 3 条循环导入、`open_file_coordinator <-> parse_coordinator`、`terminology_preview <-> terminology_alignment`、`file_desk_view <-> file_desk_details`、`terminology/launcher <-> window` 等。
  - [ ] 清零 `ui/` 存量 43 处 `private-component-access`（重点为 `tools/history_search/window.py` 11 处、`shell/project_save.py` 6 处、`tools/terminology_profiles/manager_workflows.py` 6 处、`tools/smart_assistant/` 6 处、`workbench/widget.py` 访问 `_paging` 等），统一替换为显式公开窄方法或只读属性。
  - [ ] 对贴近硬门槛与高频修改的 UI 预警组件做定向减重：`ui/foundation/registry.py`（696L → `<500L`）、`ui/workbench/step1.py`（692L → `<500L`，兑现并移除 `audit_ui_modularity.py` 到期豁免）、`ui/tools/terminology/presenter.py`（39m → `≤30m`）、`ui/workbench/widget.py`（540L/34m → `<480L / ≤28m`）。
- **文件落点**：
  - 新增 `src/transbridge/ui/foundation/theme_types.py`、`shell_navigation_style.py`（按职责命名子样式模块）
  - 修改 `src/transbridge/ui/foundation/visual_style.py`、`theme_service.py`、`registry.py` 及上述涉及导入环和私有跨访的 UI 模块、`scripts/audit_modularity.py`、`scripts/audit_ui_modularity.py`
- **验证方式**：`uv run python scripts/audit_modularity.py`、`uv run pytest tests/ui tests/contracts/ui -q`，以及浅/深色主题一致性测试 `tests/ui/foundation/test_control_visual_consistency.py`。

---

### Story-12：项目术语仓储子域窄读写端口拆分与全仓棘轮收口终验（P2-2）

- **验收标准**：
  - [ ] 在 `application/terminology/ports.py` 将宽泛的术语仓储协议按业务子域拆分为窄读写 Protocol（`TerminologyBuildStorePort`、`TerminologyDraftStorePort`、`TerminologyVersionStorePort`、`TerminologyReportStorePort`、`TerminologyChangelogArtifactPort`，保留聚合组合协议供过渡组合根装配）。
  - [ ] 应用层用例与 UI 查询服务改为声明并接收对应子域窄端口；`SqliteTerminologyRepository` 与 `InMemoryTerminologyRepository` 通过公开子 Store 属性（如 `builds`、`drafts`、`versions`、`report_snapshots`、`changelogs`、`artifacts`）满足窄端口，清理顶层仅用于拼凑大接口的冗余转发，使两者双双退回 `≤40m` 硬门槛内并移除 `repository.py` 的方法数豁免。
  - [ ] 复核全仓门禁棘轮表：**所有非豁免生产文件的 `>700L`、`>40m`、循环导入、跨层反向导入与私有跨访棘轮条目清零**（仅保留 2 项静态豁免及 `AppContext` 绑定 ADR-018 退役门禁的 `class-methods` 豁免）。
  - [ ] 执行跨入口全量回归、`ruff check src tests`、`ruff format --check src tests` 与 `git diff --check` 终验。
- **文件落点**：
  - 修改 `src/transbridge/application/terminology/ports.py`、`in_memory.py` 及术语域各 use case 类型注解
  - 修改 `src/transbridge/persistence/terminology/repository.py`、`src/transbridge/bootstrap/terminology.py`、`scripts/audit_modularity.py`
- **验证方式**：`uv run python scripts/audit_modularity.py`、`uv run pytest -m "not integration and not llm" -q`、`uv run ruff check src tests`、`uv run ruff format --check src tests`。

---

## 5. 豁免与观察哨治理总表

| 治理分类 | 模块路径 | 当前规模 | 计划处置与门禁约束 |
|---|---|---:|---|
| **永久静态豁免** | `parser/eet_number_unicode.py` | 535L / 0m | 脚本生成 Unicode 范围常量，S01 登记永久数值阈值豁免 |
| **永久静态豁免** | `ui/shell/context_help_topics.py` | 685L / 0m | 纯静态帮助词条目录，S01 登记永久数值阈值豁免 |
| **取消原豁免 → 拆分** | `application/terminology/models.py` | 735L / 4m | 含领域校验不变量，S06 拆为 4 个聚合子模块并原路径重导出 |
| **取消原豁免 → 拆分** | `ui/foundation/visual_style.py` | 518L / 1m | 高频修改且含 7 条循环导入，S11 完成子样式拆分与解环 |
| **有条件微收口看护** | `application/tasks/runtime.py` | 703L / 36m | S01 外提纯校验函数压回 `<685L`；保护单锁状态机与 `CommitPermit` 不硬拆，触及 `>40m` 时重审 |
| **过渡期方法数豁免** | `ui/context.py` (`AppContext`) | 717L / 87m | S01 压回 `<620L` 消 `module-size`；`class-methods` 沿用 ADR-018 豁免，随遗留窗口迁完退役 |
| **阶段性演进消豁免** | `persistence/terminology/repository.py` + `application/terminology/in_memory.py` | 634L/52m + 387L/40m | S07 先下沉滞留版本逻辑压至 `<480L`；S12 拆分子域窄读写端口后彻底移除方法数豁免 |
| **联动去重消豁免** | `ai_translator/term_vector_index.py` | 709L / 18m | S08 合并 `search`/`search_batch` 重复过滤去重压至 `<660L`，直接消除硬门槛豁免 |
| **临界封顶观察哨** | `persistence/terminology/schema.py` (556L)、`persistence/v2/schema.py` (532L)、`application/terminology_sync/executor.py` (695L)、`persistence/v2/project_save_journal.py` (694L)、`application/terminology/incremental.py` (693L)、`persistence/v2/variant.py` (688L)、`application/projects/gui_facade.py` (638L/34m)、`smart_assistant/conversation_orchestrator.py` (655L/25m) | 532–695L | S01 由全仓 `700L / 40m` 硬门槛封顶；禁止叠加新职责，后续需求触及前需先提取独立切片 |

---

## 6. 风险、兼容性与回退策略

1. **防伪拆分与锁死锁红线**：所有后端有状态核心（`ProjectLifecycleService`、`AutoTranslator`、`TaskRuntime`、`TermDatabaseManager`、`GraphExecutor`）拆分代码审查时，逐项核对“是否引入新锁”、“是否发生跨锁嵌套”、“是否保留 `BaseException` 取消直通与线程 `join`”。违反任一条不得合入。
2. **防 Qt 悬挂回调红线**：所有 UI 控制器提取禁止保存父 Widget 反向引用直改私有属性，且每个新增控制器必须附带“窗口关闭/销毁后触发 `AppContext` 信号不崩溃”的自动化单测。
3. **单 Story 原子回退**：每个 Story 保持自包含（代码 + 聚焦测试 + 棘轮水位同步下调同批提交），不跨 Story 留半成品状态；任一 Story 出现回归可独立 `git revert`，不影响其他已交付切片。
