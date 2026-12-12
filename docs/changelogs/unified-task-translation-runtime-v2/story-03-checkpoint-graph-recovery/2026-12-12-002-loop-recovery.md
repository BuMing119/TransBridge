# P2-1 智能助手循环暂停、取消后的检查点恢复

2026-12-12 · [统一任务运行时 S03](../../../../plans/unified-task-translation-runtime-v2/stories/story-03-checkpoint-graph-recovery.md) · FR7.13.7.3、FR7.13.7.5、FR34.4 · [ADR-011](../../../adr/011-graph-orchestration-engine.md)、[ADR-019](../../../adr/019-unified-task-runtime.md)

## 问题与提交边界

`e7e14092` 之前，循环只恢复计数。若在退出条件成立或达到上限后、节点提交前中断，恢复时可能重跑一轮或拿不到结果。重构后，`GraphExecutionState.loop_position` 同时恢复计数和上轮结果，并兼容早期 V2 仅保存子节点结果的记录。但在暂停期间收到取消请求时，`_dispatch_node` 仍会跳出循环并返回上轮结果。`_bfs_one_level` 随即调用 `complete_node`、发送完成和进度回调、放行后继。即使没有返回值，层末更新也可能丢掉当前未完成的节点。

| 阶段 | 已完成轮次 | ready | running | completed 和 completed_commit_ids |
|---|---:|---|---|---|
| 第一轮持久化后注入中断 | 1 | 空 | loop | 空 |
| 修复前恢复、暂停并取消 | 1 | after | 空 | loop |
| 修复后恢复、暂停并取消 | 1 | loop | 空 | 空 |
| 修复后再次恢复至结束 | 3 | 空 | 空 | loop、after |

真实临时检查点在取消后仍保存 `body`、`loop` 的历史结果。修复前发出了 `repeat` 完成事件和 1/2 进度，最终只调用 `repeat → after`。修复后取消时返回空列表，无节点完成或进度事件。恢复后合计调用 `repeat → repeat → repeat → after`，再次恢复不会重复调用。图结果列表按顶层节点返回，每个节点只出现一次。

## 文件变更

- 修改 [graph_executor.py](../../../../src/transbridge/smart_assistant/graph_executor.py)。`_dispatch_loop` 仅在达到上限或退出条件成立时交付循环结果。每轮及子节点分派前均可暂停，递归条件目标也遵守暂停。取消时保留完整轮次，未执行完整的循环不触发完成回调。循环或路由中的意外中断向上抛出，工具正常返回的失败结果沿用原有依赖策略。
- 同一文件的 `_ready_nodes` 统一正常换层与空前沿恢复的依赖判断，排除回边，要求所有前驱已完成。`_bfs_one_level` 在取消时保留未完成的同层节点和其他已就绪的分支。`execute_graph` 及结束回调只返回已完成的顶层节点结果。文件 642 行，复审后保留原调度职责，持久化仍由独立状态对象负责。
- 修改 [graph_execution_state.py](../../../../src/transbridge/smart_assistant/graph_execution_state.py)。移除逐个发布子节点的 `record_subnode`。本轮子节点结果供本轮条件使用，`complete_iteration` 在同一把锁内发布整轮子节点结果、循环结果和计数，避免并行保存或分支决策提前持久化部分工作。未修改 V2 格式、恢复身份、隔离或版本号。
- 新增 [test_graph_loop_recovery.py](../../../../tests/smart_assistant/test_graph_loop_recovery.py)。复用既有图测试设施，用独立执行器、真实文件、故障注入和有超时的事件同步验证多次取消、正常继续、提交边界、并行汇合、条件路由、早期 V2 和运行时终态。
- 更新 [变更日志索引](../../INDEX.md) 的当日记录和对应 Epic 链接。

## 验证

使用仓库 uv 环境、隔离数据目录、合成任务和离屏 Qt。智能助手参数测试使用本机离线模型配置，未调用外部模型或写入 ParaTranz。需要硬链接的用例在沙箱外的隔离目录复测。

- `uv run pytest tests/smart_assistant/test_graph_loop_recovery.py -q` 在隔离加载 `32e947db` 的执行器和状态模块时 16 项失败、6 项通过，修复后 22 项通过。
- `uv run pytest tests/smart_assistant/test_graph_checkpoint_runtime.py -q` 原有 14 项通过。两文件合跑 10 轮，360 次全部通过。覆盖上限 1 和 3、首轮和中途条件退出、故障恢复、并行序列化和重复恢复。
- `uv run pytest tests/smart_assistant -q` 通过 1,301 项。
- `uv run pytest tests/contracts/test_checkpoint_runtime.py tests/contracts/test_task_runtime.py tests/contracts/test_task_runtime_backends.py tests/contracts/tasks tests/integration/bootstrap/test_task_runtime_wiring.py tests/ui/tools/test_unified_task_runtime.py -q` 通过 140 项。
- `uv run ruff check src tests`、`uv run ruff format --check src tests`、`uv run python -B scripts/audit_modularity.py` 和 `git diff --check` 通过。格式检查覆盖 3,177 个文件，模块化审计仍有体量复审提示。

## 全仓回归

以 `uv run pytest tests -q` 分组运行，分别执行智能助手、UI、性能及其余目录。首次分组合计 13,479 项通过、18 项失败、26 项跳过。隔离复测解决了 11 项环境干扰，包括 5 项临时文件权限、5 项证据采集读取其他测试的临时文件、1 项缺少合成配置。按用例去重并计入复测后为 **13,490 项通过、7 项失败、26 项跳过**。另用 `uv run pytest tests/converter/tests_translation_entry_collection.py -q` 显式运行默认未收集的 23 项，全部通过。

- 2 项工程数据库来源路径残留、4 项 UI 断言失败。UI 涉及任务中心恢复按钮、术语预检按钮、助手输入框布局和长方案名窗口宽度。用 `32e947db` 和修复后的两个图模块分别复跑相同 6 项，两组均失败。本次未修改这些逻辑。
- 1 项离屏 UI 性能测试超过窗口打开时间预算。实测 P95 为 2.527 秒，预算 1.576 秒。该测量与其他测试并行，不能据此归因于本次修改。

## 兼容性与限制

- 已错误提交为完成的历史记录无法仅凭计数判定是否应重放。合法提前退出也可能低于上限，下游还可能已有外部副作用。保留原件，先核对图定义、退出条件、调用记录与产物，再单独补做确认缺失的工作。本次不自动修改用户检查点。
- 只执行了一部分的迭代会从轮首重放，已执行的子节点可能再次产生副作用。人工确认期间取消的合成验证也符合此规则。FR7.13.7.3 暂不支持多层循环，这里只验证内层中断能阻止外层提交。
- `GraphWorkloadAdapter` 按运行时取消令牌报告取消，终态由 `TaskRuntime` 提交。绕过运行时直接调用 `executor.cancel()` 时，令牌仍未置位，适配器可能返回 `COMPLETED`。旧版和修复版在线性图与循环图上都能复现。修复版取消后循环保持可恢复，返回结果不含历史迭代。本次未调整这一独立控制路径，应通过运行时取消任务。
