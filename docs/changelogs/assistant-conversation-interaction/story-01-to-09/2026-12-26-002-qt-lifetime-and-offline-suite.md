# 助手 Qt 用例隔离与全仓离线复测

2026-12-26 · [智能助手 S09](../../../../plans/assistant-conversation-interaction/plan.md) · [桌面交互和日志 S11](../../../../plans/desktop-interaction-and-logging/plan.md)

## 诊断

此前进程在附件或旧确认卡附近提前结束。修复前用原筛选条件重跑两次，每次 629 项通过，均未取得历史退出现场的堆栈。最后打印的用例名不能确定故障源。

- 在 34 项对照中，关掉面板和调用 `processEvents()` 后，部分窗口、卡片和焦点监听仍留到下一条用例。业务层的 `dispose()` 和 Qt 对象销毁是两个步骤。显式交还窗口后，同一组对照没有残留。
- 扩大到全部助手用例后，还发现独立创建的卡片以及已交给 Qt 等待删除的对象。逐条检查新窗口的归属，只对指定对象处理延迟删除。最终离屏对照在每条用例结束时记录到的顶层窗口和焦点监听均为零。
- 临时实验用定时回调访问已销毁的 `QLabel`。默认处理下进程以 `0xC0000409` 退出，未输出 Python 栈。修复后，迟到回调和外层夹具清理时注入的第二个异常均在原用例报告中保留完整堆栈，后续用例仍执行。故障注入可复现这一退出机制，无法证明此前每次退出都由它引起。

## 改动

下表中的助手文件均位于 `tests/ui/tools/smart_assistant/`。这些处理只在测试进程中生效。

| 文件 | 操作和原因 |
|---|---|
| `conftest.py` | 新增用例级窗口隔离，复用 `own_window`，避开先前已有的窗口和 Qt 内部对象。覆盖从 setup 到外层 teardown 的异常记录，恢复原 `sys.excepthook`，遇到未处理的回调异常时报错。 |
| `test_qt_lifetime.py` | 新增回归，保留 Python 强引用直至用例清理完成，核实隐藏窗口、子控件和等待删除的窗口已销毁，共享窗口仍在。 |
| `test_attachment_composer.py` | 解析完成后暂不派发结果，指定父控件处理延迟删除，确认父控件及上传绑定均已销毁，迟到结果不能写回。 |
| `test_request_lifecycle_panel.py` | `environment` 将真实面板交由夹具销毁，避免焦点订阅留给后续用例。 |
| `test_desktop_agent_journey.py` | `desktop` 注册面板，保留业务关闭顺序。 |
| `test_v2_chat_recovery.py` | `chat_environment` 在异常路径也关闭所有重开的面板。 |
| `test_chat_bindings.py` | 登记宿主和可重建面板，覆盖关闭后隐藏的窗口。 |
| `test_agent_progress.py` | 显式登记请求列表和独立进度卡，覆盖没有父窗口的测试场景。 |
| `test_agent_result_review.py` | 登记审查界面的父窗口、独立视图与对话框。 |

全仓复测还发现以下问题。

| 文件 | 操作和原因 |
|---|---|
| `tests/contracts/projects/test_authoritative_mutation_paths.py` | 将共享提交模块纳入直接写入扫描，检查重置与状态变更都通过共享操作提交。 |
| `tests/integration/bootstrap/test_assistant_request_wiring.py` | 同时验证暂停原因写入日志、操作提示在界面显示及实际任务状态。 |
| `tests/integration/bootstrap/test_pending_source_references.py` | 读取磁盘快照，分别核对元数据落盘时的未保存来源、路径修复后正式保存的版本及绑定。 |
| `src/transbridge/persistence/project_store/archive.py` | 工程包导出日志从导出已校验的引用和保存版本取值，避免日志要求额外的活动工程摘要方法。 |
| `tests/ui/test_project_export_records.py` | 覆盖带和不带还原点的包，核对日志记录的工程、版本与修订号。 |
| `tests/test_translation_memory_gui.py` | 旧词典无法读取时验证错误只在结果区出现，复制不可用，日志保留版本信息，换回可用词典后恢复。 |
| `src/transbridge/ui/shell/file_desk_source.py` | 打开源文件时保留领域诊断。资源目录超出授权时明确说明如何重试，日志保留原因码。 |
| `tests/ui/test_file_desk_source.py` | 校验授权范围、具体提示和日志，也核对没有覆盖当前工程和未保存的翻译。 |
| `src/transbridge/ui/coordinators/source_add_operation.py` | 拖入插件时区分同名、重复内容和授权问题，添加成功后视图加载失败只重试加载，不重复添加。 |
| `tests/ui/test_plugin_drop_workflow.py` | 验证重复来源的操作建议与诊断记录，覆盖工作台再次刷新失败后恢复。 |
| `tests/ui/test_save_recovery.py` | 构造和启动工作线程失败时核实日志、可见提示、未保存状态与回调次数。 |
| `tests/ui/test_logging_setup.py` | `isolated_logging` 退出时还原每个既有处理器的过滤器，避免影响后续术语筛选测试捕获原始异常。 |
| `docs/test-reports/desktop-assistant-and-local-logs-2026-12-26.md` | 补充单进程、原生窗口与全仓验证的命令、结果及边界。 |
| `docs/changelogs/INDEX.md`、`docs/INDEX.md` | 增加本记录入口，保留首次开发增量。 |

## 验证与遗留

在 Windows 使用现有 uv 环境。完整参数、首轮失败与复测差异、跳过和警告统计见[联验报告](../../../test-reports/desktop-assistant-and-local-logs-2026-12-26.md)的「单进程与全仓复测」。

- `uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant -q -ra --durations=6 --basetemp=out/q26/wholeqt --tb=short` 单进程离屏 631 项通过，12 项跳过。改用 `QT_QPA_PLATFORM=windows` 执行 `test_window_native_interaction.py`，12 项全部通过。
- `uv run --offline --no-sync --no-cache pytest tests -m "not llm" --deselect=tests/contracts/paratranz/test_terms_api_contract.py::test_live_terms_list_smoke_requires_explicit_dedicated_project -q -ra --durations=12 --basetemp=out/q26/ok --tb=short` 离屏 14,610 项通过，25 项跳过，1 项排除，退出码 0。首轮超出窗口打开耗时阈值的性能测试独立和全仓复测均通过，未修改阈值。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests`、`uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 及 `git diff --check` 通过。
- 未验证真实外部服务、安装器升级和人工屏幕操作。默认沙箱中的一次词典剪贴板读回为空，指定离屏环境后通过。旧退出缺少现场堆栈，无法排除其他触发原因。
