# M10 助手跨轮分支与嵌套循环状态隔离

2026-12-12 · [统一任务运行时 S03](../../../../plans/unified-task-translation-runtime-v2/stories/story-03-checkpoint-graph-recovery.md) · FR7.13.7.3～FR7.13.7.5 · [ADR-011](../../../adr/011-graph-orchestration-engine.md)

## 问题与修复

旧执行器只按节点 ID 恢复分支、确认、循环计数和结果。两轮检查依次为真、假时调用了两次 `yes`，2×2 循环只调用两次 `body`，首轮“继续”还会替第二轮授权。内层“终止”已保存而外层尚未提交时，恢复会重放外层的前置动作。

- 新增 [graph_loop_scope.py](../../../../src/transbridge/smart_assistant/graph_loop_scope.py)。`LoopScope` 以祖先循环及轮次定位本轮子节点。保留顶层节点和归属明确的首轮平键，重复名称、共享目标及其后续条件链使用独立键。调度范围排除 `loop_back`，编码前检查前缀是否与图内名称冲突。
- 修改 [graph_execution_state.py](../../../../src/transbridge/smart_assistant/graph_execution_state.py)。`loop_position` 同步读取该次调用的进度及上轮结果，兼容早期 V2 仅保存末子节点的记录。`complete_iteration` 在锁内一起提交计数、子节点结果和循环结果，清除已被新完整轮次替代的路径键。`loop_started` 区分已有执行证据的零计数和从未启动的循环。
- 修改 [graph_executor.py](../../../../src/transbridge/smart_assistant/graph_executor.py)。`_select_branch`、`_dispatch_node`、`_dispatch_loop` 传递当前路径，确认回调仍使用原节点 ID。循环体开头的条件读取当前父级传入的结果，顶层取 H7 的有效前驱。判环区分同名节点实例。执行器复核为 657 行，键规则由独立模块负责。
- 修改 H6 的 [graph_termination.py](../../../../src/transbridge/smart_assistant/graph_termination.py)。`saved_loop_termination` 在外层前置动作开始前，沿已保存的条件目标和内层循环检查终止决定。对于已启动的旧循环，允许沿已记录的共享路径识别平键“终止”，不据此恢复“继续”，并排除独立顶层同名决定。
- 新增 [test_graph_loop_scope_m10.py](../../../../tests/smart_assistant/test_graph_loop_scope_m10.py)。31 项覆盖跨轮选路、共享条件链、直接及经条件的嵌套、取消和中断、同轮决策恢复、第二轮终止、重复恢复及旧 V2 兼容。沿用 H6 的失败传播和 H7 的显式分支调度。

## 验证

离屏 Qt、合成工具、独立临时检查点。先在内存中复现两轮误选与 2×2 少跑，随后使用文件检查点验证。补测还复现了共享条件链只询问一次、旧共享终止后重放前缀和回边阻断旧末子结果回填。修复后两轮分别执行 `yes`、`no`，2×2 执行四次，第二轮终止只写一次且外层计数仍为 1。中断后恢复两次不重复执行已提交工作。

- `uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m10-01a26972-finalfocused tests/smart_assistant/test_graph_loop_scope_m10.py --tb=short` 通过 31 项。
- `uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m10-01a26972-final tests/smart_assistant/test_graph_loop_scope_m10.py tests/smart_assistant/test_graph_loop_failure_h6.py tests/smart_assistant/test_graph_conditional_routing_h7.py tests/smart_assistant/test_graph_loop_recovery.py tests/smart_assistant/test_graph_checkpoint_runtime.py tests/smart_assistant/test_graph_context_lifecycle.py tests/smart_assistant/test_graph_task_completion.py tests/smart_assistant/test_step_plan_compiler.py --tb=short` 通过 116 项，含 M10 的 31 项和 H6、H7 全部回归。两次运行均有 3 条 SWIG 弃用警告。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_loop_scope.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_scope_m10.py` 通过。
- `uv run --offline --no-sync --no-cache ruff format --check --diff --no-cache src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_loop_scope.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_scope_m10.py` 通过，5 个文件符合格式。
- `git diff --check -- src/transbridge/smart_assistant/graph_execution_state.py src/transbridge/smart_assistant/graph_executor.py src/transbridge/smart_assistant/graph_loop_scope.py src/transbridge/smart_assistant/graph_termination.py tests/smart_assistant/test_graph_loop_scope_m10.py` 通过。按分工未运行全仓测试或全仓 Ruff，未访问真实服务。

## 兼容与限制

仅修正底层图接口已接收的递归子节点。未增加产品入口或修改 Phase 2 需求、检查点版本、身份验证及顶层键。旧记录中无法证明属于当前轮的同意需要重新确认。历史上已提交为完成的错误结果不自动重放。普通动作执行后若整轮尚未提交，且无已持久化的终止决定，仍可能按原规则从轮首重放。并行同名确认的实时回复仍由原有节点 ID 接口接收，本次未变更该交互协议。
