# Story-03：Workbench 词条表、Step2 预览与异步分页的自底向上反耦合

- **所属计划**：[hotspot-modularity-governance](../plan.md)
- **状态**：草稿（2026-12-08）
- **优先级**：P0-2
- **架构依据**：[ADR-056](../../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md)、[ADR-020](../../../docs/adr/020-high-performance-ui-foundation.md)、[ADR-021](../../../docs/adr/021-ui-presentation-modularization.md)、[ADR-054](../../../docs/adr/054-project-storage-and-independent-tasks.md)

---

## 1. 目标与原始验收标准

在不改变任何视觉像素、零新增布局偏移、零退化 10k+ 词条驻留分页性能的前提下，自底向上解开 `TranslationTable` ↔ `TranslationThemeDelegate` 循环导入，将 `TranslationTable`（474L/41m）、`Step2PreviewWidget`（869L/52m）与 `WorkbenchProjectPaging`（491L/38m）收敛至目标阈值，消除星型反向改写宿主私有字段与关闭后 `AppContext` 悬挂信号隐患。

- [ ] 拆前补齐分页 `when_ready` + 作用域 `origin` 失效丢弃、三种行源选区快照一致性、`Step2` 关闭/销毁后 `AppContext` 广播零 `RuntimeError` 特征测试。
- [ ] `translation_table.py`（41m → `≤28m`）：通过 Model 自定义角色（或窄回调）解开与 `translation_table_delegate.py` 的循环导入及 `self.parent()._entry_labels` 越界读取；消除 `_sorting._column` 私有访问；抽离 `table_column_header.py` 与 `table_selection_snapshot.py`。
- [ ] `step2.py`（869L/52m → `<500L / ≤30m`）与 `project_paging.py`（38m → `≤30m`）：移除 `WorkflowPresentationMixin` 继承；提取**不持有 `Step2PreviewWidget` 引用**的 `Step2FilterBarController` 与 `Step2EntryActionsController`；切断 `project_paging` 直接覆写 `host._entries` / `host._summary` 的反向写通道；统一幂等 `close()` 解绑长生命周期 `AppContext` 信号。

---

## 2. 前置依赖、调用链与现有耦合症结

- **前置依赖**：S01（分级棘轮门禁与公有宿主私有跨访检测就绪）。
- **核心调用与耦合现状**：
  1. `translation_table_delegate.py:21-22` 导入 `TranslationTable`，并在 `131-135` 行通过 `table = self.parent()` 读取 `table._entry_labels` 与 `table._label_library`；
  2. `translation_table.py:293` 直接读取 `self._sorting._column` 与 `self._sorting._descending`；
  3. `step2.py:182-192` 将 `self._category_filters = self._filters_view.category_filters` 等设为指向 `FiltersView` 内部可变 `set` 的同一对象引用，`refresh()` 调用 `.clear()` 原地清空；
  4. `project_paging.py:371-382` 与 `409-415` 通过 `self.host._entries = list(entries)`、`self.host._entry_labels = labels`、`self.host._filtered_total = total`、`self.host._summary = value.summary` 直接改写宿主私有状态；
  5. `step2.py:119-144` 与 `project_paging.py:62-63` 连接了 `AppContext` 的 `project_changed`、`variant_changed`、`filter_changed`、`collection_changed`、`collection_list_changed`、`label_data_changed`、`dirty_changed` 共 7 处长生命周期信号，`closeEvent` 未断开连接。

---

## 3. 单向数据流与关键窄接口设计（计划新增）

```mermaid
flowchart TD
    CTX["AppContext (长生命周期信号源)"] -->|"SubscriptionsHandle<br/>close() 幂等断开"| STEP2["Step2PreviewWidget<br/>(公开兼容门面 & 布局组合根)"]
    STEP2 -->|"单向委托筛选/标签构建"| FILTER["Step2FilterBarController<br/>(操作 FiltersView / SummaryView)"]
    STEP2 -->|"单向传入 EntryActionScopePort"| ACTIONS["Step2EntryActionsController<br/>(右键菜单 / 批量Stage / 批量标签)"]
    STEP2 -->|"单向控制与回调注入"| PAGING["WorkbenchProjectPaging<br/>(后台驻留 / 查询 / 统计 Worker)"]
    PAGING -->|"PagedProjectionUpdate 快照回调<br/>(不再写 host._entries)"| STEP2
    STEP2 --> TABLE["TranslationTable (≤28m)"]
    TABLE --> HEADER["TableColumnHeaderController<br/>(序号列宽 & 表头右键显隐)"]
    TABLE --> SEL["TableSelectionSnapshot<br/>(Resident / Logical记忆 / Session 三源统一)"]
    TABLE --> MODEL["TranslationTableModel<br/>(提供 LABEL_COLOR_ROLE)"]
    MODEL -->|"index.data(LABEL_COLOR_ROLE)"| DELEGATE["TranslationThemeDelegate<br/>(零 TranslationTable 导入)"]
```

- **新增数据角色 / 窄契约**：
  - `translation_table_columns.py`：新增 `ROLE_LABEL_COLOR = int(Qt.ItemDataRole.UserRole) + 1`（由 `TranslationTableModel.data()` 对 `COL_MARK` 列直接计算并返回首标签色值 `str | None`），`TranslationThemeDelegate` 仅读 `index.data(ROLE_LABEL_COLOR)`。
  - `TableSelectionSnapshot`（`table_selection_snapshot.py`，计划新增）：封装 `_selected_logical_ids` 跨页记忆、`selected_row_spans()`、`selected_entry_ids()`、视图滚动与当前焦点快照捕获/恢复（`capture_view_state` / `restore_view_state`）；**必须在 `table.setModel(...)` 完成后初始化**。
  - `Step2EntryActionsController`（`step2_entry_actions.py`，计划新增）：通过构造注入窄回调接口（读取当前选区条目、执行 `when_ready(fn)`、读取当前 `_current_filter_scope`、提交标签与触发单行/全表刷新），绝不导入或持有 `Step2PreviewWidget`。

---

## 4. 依赖有序的实现步骤

1. **补齐拆前特征与生命周期单测**（`tests/ui/workbench/test_step2_paging_and_lifecycle.py`），在现状代码上验证选区、异步分页门禁与信号行为（关闭后解绑断言在步骤 5 转绿）。
2. **解耦 `TranslationTable` 与 `TranslationThemeDelegate`**：
   - 在 `TranslationTableModel` 实现 `ROLE_LABEL_COLOR` 读取，移除 `translation_table_delegate.py` 对 `TranslationTable` 的导入及 `self.parent()._entry_labels` 访问；
   - 在 `TranslationTableSorting` 暴露 `sort_state -> tuple[int | None, bool]` 公开属性；
   - 提取 `TableColumnHeaderController` 与 `TableSelectionSnapshot`，验证 `TranslationTable` 方法数降至 `≤28m`。
3. **移除 `WorkflowPresentationMixin`**：
   - 将 `workflow_mixin.py` 的 4 个方法转为显式组合对象 `WorkbenchWorkflowPresentation`（`workflow_presentation.py`），由 `Step2PreviewWidget` 持有并调用；检查全仓无外部导入后删除或保留极薄弃用重导出。
4. **收敛 `WorkbenchProjectPaging` 反向写通道**：
   - 定义不可变 `PagedDisplayFrame` 与 `StatisticsFrame` 数据结构，将 `project_paging._display` 与 `received` 中对 `self.host._*` 的 10+ 处直接赋值收敛为宿主注入的窄回调接口，并合并内部细碎包装方法使 `WorkbenchProjectPaging` 降至 `≤30m`。
5. **拆出 `Step2FilterBarController`、`Step2EntryActionsController` 并硬化订阅释放**：
   - 保持 `Step2PreviewWidget._category_filters` 等兼容属性直接引用 `FiltersView` 对应集合（严禁替换为拷贝）；
   - 使用统一订阅收集器管理 `Step2PreviewWidget` 与 `WorkbenchProjectPaging` 对 `AppContext` 的全部信号连接，在 `closeEvent` 与 `destroyed` 中幂等断开。

---

## 5. 边界条件、测试命令与回退

- **边界条件**：
  - 行内编辑进行中（`QAbstractItemView.State.EditingState`）收到后台行元数据刷新时，`TranslationThemeDelegate.setEditorData` 的 `tbTranslationValue` 草稿保护不可破坏；
  - `terminology_profile_active == True` 时禁用双击词条弹窗、右键“取消翻译”与底部批量改状态按钮的保护逻辑必须保持一致；
  - 浅/深色主题下表格顶部 `3px` 进度条（`setRetainSizeWhenHidden(True)`）与底栏 `0 px` 垂直偏移契约不可改变。
- **测试命令**：
  - `uv run python scripts/audit_modularity.py`
  - `uv run pytest tests/ui/workbench tests/ui/test_step2_incremental_rendering.py tests/ui/test_translation_table_model.py tests/ui/test_translation_table_reading.py tests/ui/test_translation_table_sorting.py tests/ui/layout -q`
- **回退**：分“Table 层 PR”与“Step2+Paging 层 PR”两小步提交，任一步发现焦点或渲染代际偏差可单独回退。
