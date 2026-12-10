# Story-01：全仓分级棘轮门禁、跨层修复与擦线微收口

- **所属计划**：[hotspot-modularity-governance](../plan.md)
- **状态**：草稿（2026-12-08）
- **优先级**：Phase 0 / P0
- **架构依据**：[ADR-056](../../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md)、[ADR-018](../../../docs/adr/018-project-session-persistence-v2.md)、[ADR-019](../../../docs/adr/019-unified-task-runtime.md)、[ADR-021](../../../docs/adr/021-ui-presentation-modularization.md)

---

## 1. 目标与原始验收标准

在启动业务热点拆分前，建立全仓 `src/transbridge/` 统一的分级棘轮门禁，修补静态 AST 审计盲区与唯一非 UI 跨层导入，并以零状态风险消除 `application/tasks/runtime.py`（703L）与 `ui/context.py`（717L）两项擦线 `>700L` 硬红灯。

- [ ] 新增全仓静态审计入口 `scripts/audit_modularity.py`（`scripts/audit_ui_modularity.py` 保持 CLI 参数与已有测试兼容并复用同一引擎），区分 `ERROR`（硬门槛 `>700L`/`>40m`/导入环/越层导入/私有跨访）与 `WARNING`（复审区 `501–700L`/`31–40m`）。
- [ ] 升级 `private-component-access` 规则，识别 `self.<collaborator_or_host>._private`（含 `host`、`preview`、`view`、`window`、`panel`、`table` 等公有宿主属性）与 `self.parent()._private` 链式访问。
- [ ] 登记静态豁免与存量待治理文件的精确棘轮水位表，使当前干净工作区门禁退出码转为 `0`，任何超水位或新越线修改立即返回 `1`。
- [ ] 消除 `smart_assistant/tools/tool_proofreader.py` 对 `transbridge.ui.tools.ai_translator.reporting` 的越层导入。
- [ ] 完成 `application/tasks/runtime.py`（703L → `<685L`）与 `ui/context.py`（717L → `<620L`）纯函数外移微收口。

---

## 2. 前置依赖与受影响调用方

- **前置依赖**：无（本 Epic 起点）。
- **受影响调用方**：
  - `tests/contracts/ui/test_ui_modularity_audit.py` 直接按模块加载 `scripts/audit_ui_modularity.py` 并调用 `audit_file`、`audit_paths`、`EXEMPTIONS`，公开签名与字段名必须完全保留；
  - `smart_assistant/tools/tool_proofreader.py:get_quality_report` 与 `ui/tools/ai_translator/reporting.py` 共同消费 `report_overview(snapshot)`；
  - `application/tasks/runtime.py` 被 36 个生产模块与 44 个测试文件引用；`ui/context.py` 被 11 个 UI 模块与 72 个测试文件引用，两者公开类与方法签名保持零变更。

---

## 3. 关键接口与数据结构（计划新增/扩展）

```python
# scripts/audit_modularity.py（计划新增）
@dataclass(frozen=True, slots=True)
class StaticExemption:
    path: str                    # 相对 src/transbridge 的 POSIX 路径
    reason: str                  # 生成代码 / 纯静态目录

@dataclass(frozen=True, slots=True)
class RatchetBaseline:
    path: str                    # 相对 src/transbridge 的 POSIX 路径
    rules: frozenset[str]        # 允许过渡的规则名，如 {"module-size", "class-methods"}
    max_lines: int | None        # 当前硬锁定上限，实测 > max_lines 即报 ERROR
    max_methods: int | None      # 当前硬锁定上限，实测 > max_methods 即报 ERROR
    owner: str
    reason: str
    expires_when: str
```

- **AST 私有跨访扩展判定**：
  1. `self._collab._private`（原规则）；
  2. `self.<host_alias>._private`，其中 `<host_alias>` 命中已知反向宿主/协作者公有字段集合 `{"host", "preview", "view", "window", "panel", "table", "workbench", "dialog", "owner", "parent_widget"}`；
  3. `self.parent()._private`。
- **跨层反向依赖判定**：
  - 当扫描文件不属于 `ui/`、`entrypoints/gui.py`、`main.py`（且对 `bootstrap/` 单独按白名单收口）时，任何 `import PyQt6*` 或 `from transbridge.ui*` 报 `layer-ui-import`（`ERROR`）。

---

## 4. 依赖有序的实现步骤

1. **下沉 `report_overview` 解开跨层导入**：
   - 检查 `src/transbridge/ui/tools/ai_translator/reporting.py` 中的 `report_overview` 及其返回 dataclass（纯 `ReportSnapshot` 统计，无 Qt 依赖），将其移至 `src/transbridge/application/translation/report_overview.py`（计划新增）；
   - `ui/tools/ai_translator/reporting.py` 从 `application.translation.report_overview` 重导出原符号；
   - `src/transbridge/smart_assistant/tools/tool_proofreader.py` 改为直接从 `transbridge.application.translation.report_overview` 导入。
2. **`TaskRuntime` 擦线微收口（不动状态机与锁）**：
   - 将 `src/transbridge/application/tasks/runtime.py` 第 45–58 行的独立纯校验函数 `_validate_progress` 移至 `src/transbridge/application/tasks/models.py`（命名为 `validate_progress`，若测试直接导入 `_validate_progress` 则保留单行别名），使 `runtime.py` 自然降至 `<685L`。
3. **`AppContext` 纯逻辑下沉（不动信号与公开属性）**：
   - 将 `src/transbridge/ui/context.py` 中 `replace_projected_labels` 内的集合标签键精确映射逻辑下沉至 `src/transbridge/ui/project_labels.py`，并将 `paratranz_member_permission`、`resolve_paratranz_target` 的纯字典/配置提取逻辑抽至 `src/transbridge/ui/paratranz_permissions.py`（计划新增），`AppContext` 原方法单行委托，行数压至 `<620L`。
4. **实现全仓分级棘轮门禁与兼容桥接**：
   - 实现 `scripts/audit_modularity.py`，区分 `ERROR` 与 `WARNING` 退出策略，内置 `STATIC_EXEMPTIONS` 与按 S02～S12 绑定的 `RATCHET_BASELINES`；
   - 让 `scripts/audit_ui_modularity.py` 保持原有 `audit_file`、`audit_paths`、`EXEMPTIONS` 接口供既有契约测试调用，同时支持 `--strict-warnings` 可选开关。

---

## 5. 文件变更清单

- 新增：`scripts/audit_modularity.py`、`tests/contracts/test_codebase_modularity_audit.py`、`src/transbridge/application/translation/report_overview.py`、`src/transbridge/ui/paratranz_permissions.py`
- 修改：`scripts/audit_ui_modularity.py`、`tests/contracts/ui/test_ui_modularity_audit.py`、`src/transbridge/ui/tools/ai_translator/reporting.py`、`src/transbridge/smart_assistant/tools/tool_proofreader.py`、`src/transbridge/application/tasks/models.py`、`src/transbridge/application/tasks/runtime.py`、`src/transbridge/ui/project_labels.py`、`src/transbridge/ui/context.py`

---

## 6. 边界条件、测试策略与回退

- **边界条件**：
  - `AppContext` 在无 `QApplication` 或无 `project_projection` 的旧单测模式下，属性读写与异常文本（如 `RuntimeError("label_library is a read-only projection...")`）必须逐字一致；
  - `TaskRuntime.update_progress` 对非字典、`NaN`/`Inf` 浮点数、空键名的 `TypeError`/`ValueError` 异常类型与消息保持不变。
- **测试命令**：
  - `uv run python scripts/audit_modularity.py`
  - `uv run python scripts/audit_ui_modularity.py`
  - `uv run pytest tests/contracts tests/application/tasks tests/integration/gui/test_app_context_projection.py tests/smart_assistant/tools -q`
- **风险与回退**：纯函数移动与新增静态脚本无持久化副作用，若门禁规则误伤合法构造可局部微调 AST 规则或整单回退。
