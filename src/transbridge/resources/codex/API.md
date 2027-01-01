# TransBridge 工作台脚本

在当前项目的工作区根目录使用 PowerShell。先检查同目录的 `check.py`，核对工作台给出的解释器、启动标识与脚本路径，再执行本次连接命令。命令不会自动发送。需要信任工作区或批准访问时，请让用户核对弹窗中的目录、命令和授权范围。

自编脚本放在 `scripts/`，把命令末尾的 `check.py` 路径整体换成脚本的相对路径。用户资料放在 `knowledge/`。请勿在工作区记录启动标识、凭据或未获准保存的原译文。没有本次启动命令时，请用户从 TransBridge 智能助手重新打开连接。

## 按需读取

先查看 `app.info.capabilities`、`app.info.fields` 和 `app.info.limits`。授权最长 60 分钟，一次连接一个脚本。脚本退出后，行引用、捕获范围及游标失效。新脚本在授权期内可用本次命令重新连接。

下面的例子只统计启动选区中有译文的行数。读取时取最新已提交值，尚未提交的输入只显示 `row.editing` 占用标志。把 `at="launch"` 省略即可查询调用时的选区，超出权限时会失败。

~~~python
from transbridge import sdk as tb

with tb.connect() as app:
    scope = app.context.capture_selection(at="launch")
    print(sum(bool(row.translation.strip()) for row in scope.entries()))
~~~

允许读取当前来源并控制视图时，可以把脚本计算的命中项交给原窗口。始终传入读取所得的 `ref`，不要按原文或行号推断身份。零命中也能展示。

~~~python
from transbridge import sdk as tb

with tb.connect() as app:
    start = app.context.snapshot()
    with app.data.entries.scan(scope="source", fields=("translation",)) as rows:
        hits = [row.ref for row in rows if not row.translation.strip()]
        view = app.ops.workbench.show_results(
            hits, title="缺少译文", select="all", focus="first",
            expected_view=start.view_revision,
        ).wait(timeout=10)
        print(view.count)
~~~

| 目的 | 调用与注意事项 |
|---|---|
| 读取与观察 | `state = app.context.snapshot()`。若 `state.ready` 为假，等待筛选完成。用 `app.events.changes_since(state.cursor, timeout=1)` 查看变化类别，遇到 `EVENTS_LOST` 重新取快照 |
| 分批分析 | `scan(scope=...)` 支持 `launch`、`selection`、`filtered`、`source`。默认每页 50 条，上限 200 条。局部授权时 `partial` 为真，统计只含可读范围。读取失效须丢弃该轮汇总 |
| 控制视图 | 对 `app.ops.workbench` 调用 `filter`、`select`、`focus`、`show_results` 或 `restore_view`，传入上一步完成结果的 `expected_view` 值，即对应的 `view_revision`。用 `.wait(timeout=10)` 读取实际结果。遇到 `VIEW_CHANGED` 先与用户核对 |
| 选择与展示 | `select(refs, mode="replace", expected_view=...)` 支持替换、增加（`add`）、移除（`remove`）。单次至多 `app.info.limits.max_selection` 条。大量命中在分页工作台用 `show_results` 一次交给 SDK 分片，脚本退出后用户仍能查看、退出结果 |
| 查询参考资料 | 在另行授权后用 `app.data.terminology.lookup(term)` 和 `app.data.dialogue.context(ref)` 查询。只引用明确关联，不按表格位置推断前后句 |

## 送审与恢复

用户明确允许送审后，可把下例中的替换规则改成用户要求的规则。用户在工作台逐项批准。参考行不能作为修改目标。

~~~python
from transbridge import sdk as tb

with tb.connect() as app:
    target = app.context.capture_selection(at="launch", for_edit=True)
    changes = [
        tb.TranslationEdit(row.ref, translation=row.translation.replace("旧称", "新称"))
        for row in target.entries() if "旧称" in row.translation
    ]
    if changes:
        op_id = tb.new_operation_id()
        print(op_id, flush=True)
        print(app.ops.translation.propose(target, changes, operation_id=op_id).status)
~~~

每批最多 200 条。完整读取送审选区并保留默认字段。可在 `TranslationEdit` 里提供 `stage` 或 `reason`。收到 `awaiting_review` 表示已送达，用户可在原窗口选择批准项。脚本退出后仍能审核。主动撤权会终止尚未提交的建议。

超时或断线后在同一授权下用 `app.ops.history.status(op_id)` 核对。`staged` 表示已应用到工作台，保存结果另行确认。用 `cancel(op_id)` 取消在途操作，或用 `request_undo(op_id)` 请求本机审核撤销。连接过期、权限不足或结果无法核实时，请用户在原工程的操作历史中检查。不要重发结果不明的修改。
