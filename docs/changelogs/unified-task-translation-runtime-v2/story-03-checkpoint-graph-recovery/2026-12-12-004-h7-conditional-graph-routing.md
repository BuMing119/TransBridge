# H7 助手条件图只执行选中分支一次

2026-12-12 · [统一任务运行时 S03](../../../../plans/unified-task-translation-runtime-v2/stories/story-03-checkpoint-graph-recovery.md) · FR7.13.7.2、FR7.13.7.5 · [ADR-011](../../../adr/011-graph-orchestration-engine.md)

## 问题与修复

有显式 `conditional` 边时，条件节点递归执行了一次目标，外层队列又调度了两条出边。条件为真时实测调用 `start → yes → yes → no`，为假时调用 `start → no → yes → no`。决策保存后触发暂停，目标仍会提前执行。修复后，带汇合的示例分别只调用 `start → yes → join` 和 `start → no → join`。

- 修改 [graph_executor.py](../../../../src/transbridge/smart_assistant/graph_executor.py)。`_select_branch` 复用已保存的选择。`_bfs_one_level` 只提交显式路由的决定和完成状态，目标由下一层队列执行，经过暂停和取消检查。普通依赖边保留原有含义，没有显式条件边的条件节点继续内联执行。`execute_graph` 在正常换层和恢复时均按有效路径调度。交接时执行器为 633 行、27 个方法，路径计算已独立拆出。
- 新增 [graph_routing.py](../../../../src/transbridge/smart_assistant/graph_routing.py)。`prepare_routes` 在图的执行视图中补全单侧声明的具名目标，保留原图和检查点身份。`GraphRouting` 排除未选路径独占的后继，保留尚未决策的依赖和仍可达的汇合点，按前驱去重。连续条件沿活动入边回溯到有结果的节点。多路汇合时按入边声明顺序取最后一个有效输入，线程完成顺序和检查点键排序不会改变分支。
- 修改 [graph_execution_state.py](../../../../src/transbridge/smart_assistant/graph_execution_state.py)。`complete_node` 允许路由节点完成而不复制目标的工具结果。`branch_decisions` 提供选择快照。`_restore_inline_results` 识别旧版已提交在条件节点下的工具结果，恢复时归给选中的目标。目标已有结果时保留该结果，避免重放。
- 新增 [test_graph_conditional_routing_h7.py](../../../../tests/smart_assistant/test_graph_conditional_routing_h7.py)。25 项覆盖真假分支、单侧边、重复边、共享目标与多层汇合、无关并行失败、普通失败纠错、人工终止、回调、暂停取消、故障及旧检查点恢复。

## 验证

使用离屏 Qt、合成工具和 H7 独立临时检查点。首批 14 项用例在修复前有 13 项失败。追加连续条件与并行失败的场景时，复现了直接运行走 `no`、恢复后走 `yes` 的差异。修复后两次均走 `yes`。把失败工具也接入汇合点并交换入边顺序后，两种声明顺序各自的直接执行和恢复结果一致。

- `uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-h7-01a26971/focused tests/smart_assistant/test_graph_conditional_routing_h7.py tests/smart_assistant/test_graph_loop_failure_h6.py tests/smart_assistant/test_graph_loop_recovery.py tests/smart_assistant/test_graph_checkpoint_runtime.py tests/smart_assistant/test_graph_context_lifecycle.py tests/smart_assistant/test_graph_task_completion.py tests/smart_assistant/test_step_plan_compiler.py` 通过 85 项，含 H6 的 12 项。另有 3 条 SWIG 弃用警告。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_routing.py tests/smart_assistant/test_graph_conditional_routing_h7.py` 通过。
- `uv run --offline --no-sync --no-cache ruff format --check --no-cache --diff src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_routing.py tests/smart_assistant/test_graph_conditional_routing_h7.py` 通过，4 个文件均符合格式。
- `git diff --check -- src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_routing.py tests/smart_assistant/test_graph_conditional_routing_h7.py` 通过。按分工只运行相关回归和局部 Ruff，未运行全仓套件，未访问真实服务。

## 兼容性与边界

保留原检查点格式和 H6 终止、纠错及恢复行为。旧版已经发生的外部副作用无法撤回。工具产生副作用后、节点结果持久化前发生进程中断，仍无法仅凭检查点保证不重放。循环跨轮决策隔离由 M10 处理。
