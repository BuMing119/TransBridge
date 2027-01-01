# FR36 工作台 Python SDK、Codex 入口与本机审核

2027-01-01 · Epic `workbench-python-api` · S01～S12 · [需求草稿](../../../requirements/workbench-python-api.md) · [实施计划](../../../../plans/workbench-python-api/plan.md) · [ADR-060 提议](../../../adr/060-workbench-python-api.md)

Windows 源码环境可显式开启开发版。用户为当前窗口授权后，独立脚本能读取启动时选区、做自定义分析并把命中项交给原表格。可另行授予参考、控制和送审权限。只有本机用户能确认写入或撤销。真实 Codex 桌面和干净安装环境尚待验收，安装版入口关闭。现有工程、翻译文件格式、CLI 和 MCP 无迁移要求。

## 实施文件

下表生产路径相对 `src/transbridge/`，同一目录下的文件用顿号分隔，根目录文件另标。此前已有的需求草稿、规划与索引只记录本次改动。

| 任务 | 文件和操作 | 实际变化与原因 |
|---|---|---|
| S01 | 根目录新增 `scripts/probe_workbench_connection.py` | 以合成计数探测两个解释器之间的认证、往返与退出，不需要真实工程 |
| S01～S02 | 新增 `infra/workbench_ipc/` 下的 `__init__.py`、`pipe.py`、`listener.py`、`discovery.py` | PipeServer 管理可取消的 Windows 管道，拒绝远程客户并限制当前用户。Listener 发布、撤销发现记录，致命错误立即撤权，避免界面继续等待 |
| S02 | 新增 `sdk/` 下的 `_pipe.py`、`_pipe_security.py`、`_credentials.py`、`_discovery.py` | 用 Windows 用户访问控制和凭据管理器将短期认证材料与公开启动标识分离。标准库双向认证后只传限长字节帧 |
| S02 | 新增 `sdk/` 下的 `__init__.py`、`client.py`、`session.py`、`_schema.py`、`protocol.py`、`values.py` | connect 显式绑定窗口。两端共享 JSON 1.0 方法和参数校验，返回只读值、结构化错误、能力与限额，不依赖 Qt |
| S02～S04 | 新增 `application/workbench_api/` 下的 `__init__.py`、`ports.py`、`session.py`、`scopes.py`、`live_context.py` | Grant、WorkbenchSession、LiveContext 校验身份、范围及期限，分离连接和授权。重连保留操作与事件序号，清除行引用和送审依据，拒绝过期读取结果 |
| S02～S04 | 新增 `ui/coordinators/workbench_bridge.py`、`workbench_dispatch.py` 及 `ui/workbench/external_control/__init__.py`、`port.py` | WorkbenchBridge 随窗口授权和失效。GuiDispatch 有界排队，WindowPort 进入 Qt 时再次核对绑定和修订，隔离上一轮的迟到通知 |
| S02～S03 | 修改 `ui/app.py`、`ui/main_window.py` | 启动、关窗与应用退出接入协调器。仅 Windows 源码环境且显式启用时创建服务，默认不监听 |
| S03 | 修改 `ui/shell/tool_windows.py`、`assistant_navigation.py`、`ui/tools/smart_assistant/panel.py`、`panel_header.py`，新增同目录 `codex_dialog.py` | 助手标题栏注入键盘可用的窗口入口。显示工程、版本、来源、权限、时限、手工命令、连接状态及撤权入口，无需配置内置模型 |
| S03 | 新增 `ui/coordinators/codex_launch.py`、`resources/codex/API.md`、`check.py`、`sdk/__main__.py` | 按工程 ID 复用独立工作区，保留用户修改的指南和脚本。启动命令只携带公开标识与路径，独立解释器运行脚本，握手后才显示已连接 |
| S04 | 新增 `ui/workbench/external_control/state_reader.py`、`state_observer.py` 和 `sdk/context.py` | 捕获真实跨页选区、视图修订、已提交工作副本及变化类别。切换工程、版本或来源失效 |
| S04 | 修改 `ui/context.py`、`ui/workbench/contracts.py`、`step2.py`、`inline_edit.py`、`ui/dialogue/controller.py` | 暴露可编辑投影、工作台部件与草稿占用查询，避免读取未提交正文或强制失焦 |
| S05 | 新增 `sdk/entries.py`、`application/workbench_api/queries.py`、`ui/workbench/external_control/entry_reader.py`，修改 `ui/project_rows.py` | 冻结读取器，按键或来源分批读取。按完整序列化身份复用引用索引，限制游标与读取量，超时未交付的页面不能作为写入依据 |
| S05 | 修改 `persistence/project_store/reads.py`、`repository.py` | 内部读取函数改为 read_cursor_rows，iter_entries 结束数据库连接后按消费量解码，免去读首批就解码整页的开销 |
| S06～S07 | 新增 `sdk/workbench.py`、`operations.py`、`application/workbench_api/view_operations.py`、`ui/workbench/external_control/navigation.py` | 视图操作使用预期修订和操作 ID。直接选择上限 200 行。大集合先分片校验，结果完整才发布，旧版分析即使命中为空也不能覆盖新视图 |
| S06～S07 | 修改 `ui/workbench/row_selection.py`、`translation_table.py`、`translation_table_sorting.py` | 按完整身份检查整组选区，支持替换、增减、保留多选定位和恢复排序，避免先清空再发现错误 |
| S07 | 新增 `ui/workbench/external_control/result_view.py`、`result_request.py`、`result_bar.py`，修改 `ui/workbench/project_paging.py`、`resident_rows.py` 和 `ui/coordinators/project_coordinator.py` | 将临时结果限制在原表格，保留零结果、退出按钮、过期提示与恢复锚点。持久化时保留原筛选 |
| S08 | 新增 `sdk/references.py`、`application/workbench_api/references.py`、`ui/workbench/external_control/references.py` | 从有效术语和本来源同主题对话取证，复核资料版本。关联参考不授予额外可改目标 |
| S09 | 新增 `sdk/translation.py`、`application/workbench_api/proposals.py` 和 `ui/workbench/external_control/edit_review.py`、`edit_flow_review.py`、`edit_flow.py` | 限已读取的送审选区，沿用工作台真实编辑规则。原窗口持有待审列表，逐项核对冲突与最终差异。无远程确认接口 |
| S10 | 新增 `application/workbench_api/commit.py`、`operations.py` 和 `ui/workbench/external_control/commit.py` | 操作记录约束状态迁移。提交前复验批准子集、草稿、修订、授权和取消状态，整批成功或退回核对 |
| S10 | 新增 `persistence/workbench_operations/` 下的 `__init__.py`、`connection.py`、`codec.py`、`store.py` | 在用户本机 `TransBridge/workbench/operations.sqlite3` 事务登记规范请求、审查决定和证据。相同标识异内容拒绝，诊断日志不保存业务正文 |
| S10 | 修改 `application/projects/gui_facade.py`、`variant_edit_commit.py` 和 `persistence/v2/variant/aggregate.py` | 已登记的工作副本命令可在后台准备差量与对齐变更，再分派至窗口执行原生命周期提交，避免锁内等待 Qt |
| S11 | 新增 `application/projects/variant_lookup.py`，修改同目录 `assistant_undo.py`、`result_merge.py`、`result_sources.py` | 共享 target_records 稀疏读取，延迟行集按明确差量撤销，保留现有助手逆向校验及结果合并 |
| S11 | 新增 `application/workbench_api/history.py`、`ui/workbench/external_control/operation_history.py`，修改 `ui/shell/window_lifecycle/auto_save.py` | 依据工作副本、失败状态与已保存回执核对结果。历史列出可恢复项与保留原因，用户确认后整批复验。未知结果禁止自动重做 |
| S12 | 根目录新增 `installer/workbench_sdk.py`，修改 `.gitignore`、`build.bat`、`transbridge.spec`、`installer/collect_licenses.py`、`installer/setup.iss` | 可选组装隔离的 Windows x64 CPython 3.14.11、SDK 和许可证。使用 SHA-256 在解压和执行前核对外部可执行归档，业务数据仍直接比较。升级前检查解释器占用 |
| 文档 | 修改根目录 `README.md`、`README_EN.md`、`docs/requirements.md`、`docs/requirements/workbench-python-api.md`、`docs/INDEX.md`、`plans/INDEX.md`、`plans/workbench-python-api/plan.md`、`docs/changelogs/INDEX.md` | 标明开发版开关、实际范围、验证与回退步骤，登记本次增量，保留需求草稿和 ADR 提议状态 |

**职责复核**　已有 AppContext、Step2PreviewWidget 超过仓库的常规拆分阈值。本次只接入原有投影、表面接口和视图状态，新增授权、调度、审核和结果生命周期均在独立模块。直接重组既有窗口和投影可能改变信号顺序，后续若要在这两个类中扩展职责，应先抽离相应的投影或视图接口并回归分页、恢复和草稿。其余涉及的大文件 MainWindow、GuiProjectCommandFacade、对话控制器、ProjectRowsCollection、分页与表格只接入原职责，选择状态独立在行选择模块。

## 测试文件与证据

以下路径相对 `tests/`。除安装器回归外均为新增。

| 文件 | 检查内容 |
|---|---|
| `contracts/workbench_api/test_protocol.py`、`test_sdk.py` | 双端白名单、无效参数、版本、超限、不可变数据、脚本调用和等待语义 |
| `application/workbench_api/test_session.py`、`test_operations.py`、`test_references.py` | 握手和过期页、操作状态与恢复证据、参考权限和资料过期 |
| `integration/workbench_api/test_transport.py`、`test_discovery.py`、`test_desktop_connection.py` | 真实 Windows 管道、当前用户凭据、失败与撤权、独立 SDK 对实际 Qt 工作台的两次读取 |
| `integration/workbench_api/test_entry_scan.py`、`test_workbench_scripts.py` | 一致分页、引用与失效、三段计划示例的工作台行为、迟到结果、分片和脚本退出 |
| `integration/workbench_api/test_commit.py`、`test_edit_flow.py`、`test_operation_recovery.py` | 确认后竞态、授权取消、丢失响应、保存与重开核对、部分撤销 |
| `integration/gui/test_external_launcher.py`、`test_external_workbench_state.py`、`test_external_navigation.py`、`test_external_results.py` | 实际主窗口入口、跨页选区、草稿与焦点、恢复和持久筛选 |
| `ui/tools/smart_assistant/test_codex_launch.py`、`ui/workbench/test_gui_dispatch.py`、`test_external_review.py` | 工作区与手动回退、界面队列和取消、逐条审查与冲突 |
| `integration/workbench_api/test_workbench_performance.py`、`sdk_benchmark.py` | 合成工程、独立客户端计时、查询次数、解码行数、内存与 Qt 心跳 |
| `packaging/test_workbench_sdk.py`，修改 `packaging/test_installer_upgrade.py` | 嵌入式归档校验、解释器隔离、协议互通和许可证，临时安装、升级、占用与卸载 |

Windows 开发环境使用仓库 Python 3.12.12 和合成工程。命令沙箱访问 Windows 管道、凭据或硬链接时遇到 WinError 5，经批准在沙箱外复测。未更改客户端权限策略。最终合并回归 **1009 通过、2 跳过、3 项慢测另跑**。两项跳过分别是主回归未提供嵌入包和 Windows 目录符号链接权限不足（WinError 1314）。前者另行验证通过。

~~~powershell
uv run --offline --no-sync --no-cache pytest `
    tests/application/workbench_api `
    tests/contracts/workbench_api `
    tests/integration/workbench_api `
    tests/integration/gui/test_external_workbench_state.py `
    tests/integration/gui/test_external_results.py `
    tests/integration/gui/test_external_navigation.py `
    tests/ui/workbench/test_external_review.py `
    tests/ui/workbench/test_gui_dispatch.py `
    tests/ui/tools/smart_assistant/test_codex_launch.py `
    tests/packaging/test_workbench_sdk.py `
    tests/integration/gui/test_external_launcher.py `
    tests/integration/gui/test_project_paged_workbench.py `
    tests/integration/gui/test_project_paged_edits.py `
    tests/ui/test_workbench_draft_focus.py `
    tests/ui/test_dialogue_draft_focus.py `
    tests/ui/test_inline_edit_recovery.py `
    tests/smart_assistant/tools/test_original_match_tool_paths.py `
    tests/ui/tools/smart_assistant/test_change_review.py `
    tests/ui/tools/smart_assistant/test_confirmed_entry_edits.py `
    tests/integration/bootstrap/test_project_result_receipts.py `
    tests/application/projects `
    tests/integration/entrypoints `
    tests/packaging/test_package_baseline.py `
    tests/ui/tools/test_unified_task_progress.py `
    tests/persistence/project_store `
    tests/security/test_data_boundaries.py `
    tests/security/test_secret_canary.py `
    tests/ui/test_interaction_filters.py `
    tests/ui/test_translation_table_sorting.py `
    tests/ui/test_save_recovery.py `
    tests/application/assistant_requests/test_round_undo.py `
    tests/application/assistant_requests/test_round_undo_domains.py `
    tests/ui/test_entry_refresh.py `
    tests/persistence/v2/test_translation_epochs.py `
    -q --basetemp=.tmp-p-fr36-close -m "not slow and not llm" --tb=short -rs
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
~~~

Ruff 检查和格式检查通过，Git 空白检查通过。单独执行以下验证。

- `uv run --offline --no-sync --no-cache python -I scripts/probe_workbench_connection.py` 及分开的 `--serve`、`--launch` 路径通过，合成计数为 3。100 次连接前后进程句柄均为 222，线程均为 1。当前机器安装 Codex 26.1218.14179.0，已检查协议注册。URL 处理器测试使用替身，未发送真实消息。
- `$env:TRANSBRIDGE_WORKBENCH_PIPE_BENCHMARK='1'` 下运行 `uv run --offline --no-sync --no-cache pytest tests/integration/workbench_api/test_workbench_performance.py -q -s -x`，3 项通过。另加 `-k named-pipe` 的独立复测 1 项通过，见下表。
- 提供本地 `TRANSBRIDGE_WORKBENCH_PYTHON_ZIP` 后执行 `uv run --offline --no-sync --no-cache pytest tests/packaging/test_workbench_sdk.py -q`，3 项通过。嵌入解释器在中文空格路径使用合成凭据与 3.12.12 服务端互通。
- `$env:TRANSBRIDGE_RUN_INSTALLER_TESTS='1'` 下运行 `uv run --offline --no-sync --no-cache pytest tests/packaging/test_installer_upgrade.py -q --basetemp=.tmp-p-fr36-inst --tb=short`，2 项通过。使用临时 AppId 和测试载荷。
- 工作台联验覆盖三种非空译法命中四行、30 项建议中 2 项冲突、其余 28 项确认、人工修改 1 项后只撤销 27 项。确认后任一目标变化，整批重新核对。

| 数据量与连接 | 热状态 P50 / P95 | 全量读取 |
|---|---|---|
| 1 万，进程内协议往返 | 7.59 / 8.14 ms | 0.97 s |
| 10 万，进程内协议往返 | 7.92 / 8.21 ms | 8.52 s |
| 10 万，独立进程与 Windows 命名管道 | 7.73 / 8.40 ms | 8.97 s |

独立复测中，打开工程 34.68 ms，预载 3.61 s，两次握手 28.09 / 31.29 ms，首次状态 7.58 ms，屏外三条 20.71 ms，首批 50 条 22.17 ms，取消 0.54 ms。每页 200 条扫描，2516 次 SQL，解码 10 万行，GUI 解码 0 行。宿主峰值 587.25 MiB，增量 24.34 MiB。Qt 回调最大 0.47 ms，5 ms 心跳间隔 P95 为 11.52 ms，最长 20.21 ms。先前一轮曾出现约 234 ms 的心跳间隔，与第二代垃圾回收重合，需要继续监测。

## 待验与回退

- 当前只在 Windows 源码环境以 `TRANSBRIDGE_WORKBENCH_API=1` 启用。未进行真实 Codex 桌面工作区的信任、预填、拒绝及获准执行全流程，也未调用模型或传递真实翻译。尚未在无 Python、uv 的干净机器上完成正式安装包 A～C 演练。未执行全仓 pytest 或正式发布构建。
- `TRANSBRIDGE_CODEX=0` 保留手动命令。取消 `TRANSBRIDGE_WORKBENCH_EDITS` 可关闭送审和历史入口。彻底回退前断开、退出结果、核对在途提交及保存，再取消 API 开关并重启。保留用户工作区和操作证据。
