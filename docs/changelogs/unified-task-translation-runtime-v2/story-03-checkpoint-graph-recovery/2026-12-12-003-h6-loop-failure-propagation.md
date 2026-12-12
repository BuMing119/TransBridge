# H6 助手循环内人工终止与失败传播

2026-12-12 · [统一任务运行时 S03](../../../../plans/unified-task-translation-runtime-v2/stories/story-03-checkpoint-graph-recovery.md) · FR7.13.7.3～FR7.13.7.5 · [ADR-011](../../../adr/011-graph-orchestration-engine.md)

## 问题与修复

两轮循环收到“终止”后，旧执行器仍调用两次 `write` 和一次 `after`。确认结果已经是失败，循环却继续执行，用最后一个动作的成功覆盖了失败。另一个可重现的窗口在 `hitl_result` 已保存、循环节点尚未提交时。此时重启会再次执行确认之前的 `prefix`。

- 修改 [graph_executor.py](../../../../src/transbridge/smart_assistant/graph_executor.py)。`_dispatch_node` 仅保存新决策。`_dispatch_loop` 在重放前检查已有终止决定和上一轮明确保存的失败，执行中立即返回首个失败子节点的原始结果。失败轮不推进计数，取消仍保留可恢复的循环。`_bfs_one_level` 为失败依赖的后继动作、循环和确认生成未执行结果。条件节点可处理普通工具失败，不能越过用户终止。执行器复核后为 646 行，仍负责调度和提交。
- 新增 [graph_termination.py](../../../../src/transbridge/smart_assistant/graph_termination.py)。`confirmation_result` 统一构造即时和恢复时的决定结果。`saved_loop_termination` 检查循环体内的确认和已记录的条件目标，不重新选路。`blocked_by_termination` 沿依赖边查找受终止影响的节点，覆盖中间动作已跳过的情况，并保留独立并行路径。
- 新增 [test_graph_loop_failure_h6.py](../../../../tests/smart_assistant/test_graph_loop_failure_h6.py)。12 项用例覆盖两轮终止、直接和经条件到达的确认落盘后中断、重复恢复、直接和间接后继控制节点、独立路径、首轮或次轮失败、末子节点失败、旧检查点中的失败、普通错误恢复分支和确认期间取消。

## 验证

离屏 Qt，合成工具和独立临时检查点。默认临时路径过长，改用工作区内的 H6 专属短路径。最初 6 项中 5 项复现错误，取消恢复用例通过。追加故障注入后也复现了 `prefix` 重放和后继控制节点启动。修复后，人工终止时 `write` 和 `after` 均未调用，恢复前后合计只调用一次 `prefix`。

- `uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-h6-01a26970/focused tests/smart_assistant/test_graph_loop_failure_h6.py tests/smart_assistant/test_graph_loop_recovery.py tests/smart_assistant/test_graph_checkpoint_runtime.py tests/smart_assistant/test_graph_context_lifecycle.py tests/smart_assistant/test_graph_task_completion.py` 通过 56 项，含 H6 的 12 项。另有 3 条 SWIG 弃用警告。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_failure_h6.py` 通过。
- `uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_failure_h6.py` 通过，3 个文件均符合格式。
- `git diff --check -- src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_failure_h6.py` 通过。按分工未运行全仓套件，未访问真实服务。

## 兼容性与遗留

执行接口和检查点格式保持不变。旧记录中已被成功覆盖且已提交的结果不自动改写，既有工具副作用无法撤回。缺少已保存终止决定的部分迭代仍按原规则从轮首恢复。H7 的分支调度与 M10 的跨轮决策隔离由后续任务处理。
