# Story 05: 自动保存与启动恢复

**所属方案**: `plans/project-persistence/plan.md`
**技术模块**: `src/transbridge/ui/` (修改)
**状态**　启动恢复部分保留历史设计，现行流程见 [FR32](../../../docs/requirements/project-storage-redesign.md)。[FR8.6](../../../docs/requirements.md) 已按现有默认行为实现。
**创建日期**: 2026-05-08

## 前置依赖

### 上游 Story
- Story-04（同 plan）：版本切换已实现，VariantStore.save/load 可用

### 引用的架构决策
- ADR-006: workspace.json last_session 结构、自动保存策略

## 验收标准

- [ ] 启动时读取 workspace.json，恢复上次活跃项目+版本
- [ ] 启动时重新解析源文件，加载对应版本的 current.json
- [ ] 启动时恢复 Step2 筛选状态（stage/category/search）
- [x] 每 5 分钟检查一次，有未保存的修改时启动空闲计时。
- [x] 编辑译文或修改标签时重新计时，空闲 10 秒后在后台保存。
- [x] 没有未保存的修改时跳过自动保存。
- [ ] 关闭应用时自动保存当前版本
- [ ] 手动保存入口：工具栏「保存」按钮 / Ctrl+S

## 数据流

```
启动恢复:
  MainWindow.__init__()
    → _restore_workspace()
        ├─ WorkspaceState.load("data/workspace.json")
        ├─ ws.active_project → ProjectHandle.load()
        │     ├─ 解析源文件 (ApiWorker 后台)
        │     ├─ VariantStore.load(proj.variant_dir(proj.active_variant) / "current.json")
        │     ├─ VariantStore.apply_to(entries)
        │     ├─ Step2 恢复筛选 (ws.last_session.step2_filter_*)
        │     └─ Step2 恢复 label_library (VariantStore.label_library)
        └─ ws.active_project 为空 → 空白启动

自动保存
  每 5 分钟检查一次，或收到编辑通知
    → 没有未保存的修改时停止计时
    → 有修改时重新计时，空闲 10 秒后再次检查
    → 仍有修改时在后台保存
```

## 关键接口

```python
class MainWindow:
    def _restore_workspace(self) -> None:
        """启动恢复：workspace → project → variant → data → UI"""
    
    def _save_session_state(self) -> None:
        """保存会话状态到 workspace.last_session"""
        ws = self._ctx.workspace
        if ws:
            ws.last_session["project"] = self._ctx.active_project.name if self._ctx.active_project else None
            ws.last_session["variant"] = self._ctx.active_variant
            # ws.last_session["step2_filter_stage"] = ...
            ws.save()
```

## 实现步骤

### 步骤 1: 启动恢复流程

**涉及文件**: `src/transbridge/ui/main_window.py`（修改）

**实现要点**:
- `_restore_workspace()` 在 `__init__()` 末尾调用（Config 加载后、UI 初始化后）
- 恢复流程：workspace → project → 解析源文件（异步）→ VariantStore → 筛选状态 → UI
- 解析源文件复用现有 `_run_parse_esp` 等逻辑
- 恢复失败（文件损坏/路径变更）→ 提示用户，以空白状态继续

**边界条件**:
- workspace.json 不存在（首次启动）→ 跳过恢复
- project.json 不存在（项目被删除）→ 清除活跃引用，提示用户
- 源文件路径变更 → 提示重新定位

### 步骤 2: AutoSaveManager 实现

[工作台生命周期](../../../src/transbridge/ui/shell/window_lifecycle/lifecycle.py)负责启动和停止[自动保存管理器](../../../src/transbridge/ui/shell/window_lifecycle/auto_save.py)。

- 自动保存成功时保持静默，失败时保留修改并提示用户。
- 保存期间继续编辑时，新修改留待下次保存。
- 后台暂时无法接收保存任务时，重新计时后重试。

### 步骤 3: Ctrl+S 手动保存

**涉及文件**: `src/transbridge/ui/main_window.py`（修改）

**实现要点**:
- 快捷键 Ctrl+S → `_on_manual_save()`
- 工具栏保存按钮
- 手动保存强制立即执行（不经过防抖）

### 步骤 4: 筛选状态恢复 + 会话状态保存

**涉及文件**: `src/transbridge/ui/main_window.py`（修改）, `src/transbridge/ui/workbench/step2.py`（修改）

**实现要点**:
- 关闭时 `_save_session_state()`：保存当前筛选状态到 workspace.last_session
- 启动恢复时从 last_session 读取筛选状态 → 应用到 Step2
- 源文件哈希记录：project.json sources 中记录文件哈希，启动时对比检测变更

## 文件变更清单

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/transbridge/ui/main_window.py` | 修改 | 启动恢复 + Ctrl+S |
| `src/transbridge/ui/context.py` | 修改 | dirty 标记联动 |
| `src/transbridge/persistence/project.py` | 修改 | 源文件哈希记录 |

## 风险与注意事项

- **定时检查与编辑同时发生**。两个入口共用同一个空闲计时器，避免重复提交保存任务。
- **大集合保存**。定时器只负责调度，实际保存通过后台任务执行。
