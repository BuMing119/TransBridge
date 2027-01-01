# 消除非预期弃用警告并恢复主题响应时间检查

2026-12-26 · maintenance/regression-suite · [原性能暂缓记录](2026-11-09-002-advisory-theme-performance.md) · [桌面与助手联验](../../../test-reports/desktop-assistant-and-local-logs-2026-12-26.md)

## 变更缘由

上一轮全仓离线运行有 18,218 条警告，其中 16,613 条来自异步应用测试。生产路径也会直接修改已发布的词条，或用旧版覆盖接口重新添加已有身份。除另有说明，以下为本轮在既有工作区上修改的实现或回归测试。保留兼容接口和它们本应发出的弃用警告，专门覆盖该行为的用例验证警告和数据结果。

应用级样式缓存失效后，逐个控件重置样式会让隐藏页和可见页同时占用主线程。只清应用缓存又会留下旧颜色，初次对照有 8 项界面断言失败。修复后，隐藏控件显示前或主题订阅需要改写局部颜色时才刷新，重复切换只取最后一次的主题。没有引入后台轮询。

## 文件与职责

| 文件 | 变更及原因 |
|---|---|
| `src/transbridge/ai_translator/post_processor/decision_writeback.py`、`src/transbridge/ai_translator/post_processor/post_processor.py`、`src/transbridge/application/translation/review_writeback.py`、`src/transbridge/ui/tools/ai_translator/result_presenter.py` | 后处理在列表中替换有变化的条目。新增 `commit_review_entries`，让整集合校对与润色确认一次按原修订提交，拒绝覆盖预览后的手工修改。旧版阶段更新按完整身份合并同一条目的多个别名，避免重复提交。 |
| `src/transbridge/converter/collection_patches.py`、`src/transbridge/converter/translation_entry_collection.py` | `apply_import_translations` 在锁内核对变更记录版本，按完整身份批量替换。提取旧键重绑、修订和元数据保留逻辑，兼容接口继续发出原有警告。 |
| `src/transbridge/converter/sst_matching.py`、`src/transbridge/migrator/key_migrator.py`、`src/transbridge/translation_memory/manager.py`、`src/transbridge/ui/eet_source.py` | SST 匹配、键迁移、词典套用和 Step1 EET 导入改用同一批量写入操作。保留各自的匹配、跳过和计数规则。 |
| `src/transbridge/infra/__init__.py` | `VectorStore` 改为按需加载，普通界面导入不再初始化 FAISS，原公开导入路径保持可用。 |
| `src/transbridge/ui/foundation/palette_refresh.py`、`src/transbridge/ui/foundation/theme_service.py` | 可见控件和窗口同步刷新。普通隐藏控件共用一次性显示事件过滤器，关闭服务后立即停用。局部调色板更新前先解析挂起的样式。 |
| `src/transbridge/ui/foundation/tabler_icons.py`、`src/transbridge/ui/shell/navigation_button.py`、`src/transbridge/ui/shell/navigation_rail.py`、`src/transbridge/ui/shell/update_button.py` | 同一图标构建时复用颜色相同的位图，导航、账户箭头和更新按钮按实际输入去重。保留状态变化、屏幕缩放和独立调色板更新。账户按钮隐藏或恢复头像时通知父布局重新计算宽度。 |
| `src/transbridge/ui/tools/ai_translator/_theme_support.py`、`src/transbridge/ui/workbench/_project_bar.py`、`src/transbridge/ui/workbench/_theme_support.py`、`src/transbridge/ui/workbench/filters_view.py` | 工作台和 AI 翻译工具设置自定义颜色前先取当前主题的调色板，避免首次显示时覆盖定制颜色。 |
| `src/transbridge/ui/tools/smart_assistant/conversation_presentation.py`、`src/transbridge/ui/tools/smart_assistant/theme_support.py` | 对话工具栏与欢迎页各初始化一次。独立窗口只缓存用内置主题生成的样式字符串，局部调色板按需刷新。重设按钮基础颜色前先释放旧样式，显式主题按实际快照编译。 |
| `src/transbridge/ui/workbench/entry_menu.py`、`src/transbridge/ui/workbench/entry_state_commit.py`、`src/transbridge/ui/workbench/inline_edit.py`、`src/transbridge/ui/workbench/step2.py`、`src/transbridge/ui/workbench/translation_reset.py`、`src/transbridge/ui/workbench/translation_stage_action.py` | 菜单、内联编辑、重置和状态操作核对原来源、集合和修订。提交后读取当前投影，分页批量操作避免逐条取数。 |
| `src/transbridge/ui/workbench/row_selection.py` | 选区按完整身份解析，多个来源同名时拒绝整个请求，保留原选区。 |
| `tests/entry_mutations.py` | 新增测试辅助 `update_entry` 和 `update_entries`，按当前修订构建一批正式变更，返回提交后的条目。 |
| `tests/test_key_migrator.py`、`tests/test_original_match_memory_migration.py`、`tests/test_translation_memory.py` | 验证同名原文独立匹配、目标修订、重复套用统计，以及并发编辑时整批拒绝。 |
| `tests/ai_translator/test_original_matched_entries.py`、`tests/ai_translator/post_processor/test_decision_writeback.py`、`tests/ui/tools/test_ai_translator_slices.py` | 验证校对和润色的成功、拒绝及冲突分支，使用当前版本的数据和正式集合接口。补测同一词条同时按 id 和键上报错误、警告时的批量处理。 |
| `tests/application/terminology/test_build_result_identity.py`、`tests/integration/bootstrap/test_terminology_llm_build.py` | 在术语构建和冲突判断共用样本入库前准备好上下文，保留真实记录类型。 |
| `tests/contracts/io/test_identity_mutation.py`、`tests/contracts/io/test_original_match_identity.py`、`tests/converter/test_translation_entry_collection.py` | 专门测试旧接口的用例明确断言预期警告及身份、元数据行为，未预期警告仍会失败。 |
| `tests/contracts/io/test_original_match_migration.py`、`tests/contracts/io/test_sst_migration_matching.py`、`tests/ui/test_binary_eet_sources.py` | 验证 SST 和 EET 的精确匹配、一次索引发布、重复导入与匹配期间编辑保护。 |
| `tests/contracts/projects/test_authoritative_mutation_paths.py`、`tests/integration/gui/test_app_context_projection.py`、`tests/integration/gui/test_project_paged_edits.py` | 校验工作台提交路径并禁止直接写投影行。整集合测试通过正式操作产生偏差。新增分页编辑、撤销、批量更新与选区验证。 |
| `tests/infra/test_vector_store_import.py` | 新增隔离导入测试，分别验证普通界面与显式向量检索。 |
| `tests/performance/test_ui_foundation_performance.py` | 恢复主题切换和心跳原始硬断言，摘要中标记为 `required`。 |
| `tests/smart_assistant/tools/test_original_match_tool_paths.py`、`tests/smart_assistant/tools/test_translation_task_lifecycle.py` | 验证跨来源同名键拒绝和选区原子性，模拟任务完成时走集合写入命令。 |
| `tests/ui/test_dialogue_lazy_index.py`、`tests/ui/test_save_recovery.py` | 对话索引与保存恢复样本使用有修订检查的编辑。 |
| `tests/ui/test_inline_edit_recovery.py`、`tests/ui/test_inline_edit_shutdown.py`、`tests/ui/test_step2_incremental_rendering.py`、`tests/ui/test_translation_reset.py`、`tests/ui/test_translation_table_sorting.py`、`tests/ui/test_workbench_draft_focus.py` | 核对编辑或确认后当前集合、可见行和选区，保留过期回调、草稿、排序与未提交时的保护。 |
| `tests/ui/test_legacy_migration_safety.py`、`tests/ui/test_prepared_entry_projection.py`、`tests/ui/test_projection_consistency_cost.py` | 验证旧数据迁移和投影一致性。故意绕过提交操作的测试显式核对弃用警告。 |
| `tests/ui/test_navigation_rail_visual_polish.py`、`tests/ui/foundation/test_tabler_icons.py` | 验证相同颜色的渲染次数、状态、尺寸和像素比隔离，以及导航图标的调色板响应。已登录和未登录均验证窄窗口收放后能立即获取新尺寸。 |
| `tests/ui/foundation/test_palette_propagation.py`、`tests/ui/workbench/test_workbench_presentation_details.py` | 覆盖隐藏页多次切换后一次刷新、关闭前后销毁、草稿选区及工程栏和标签自定义颜色。 |
| `src/transbridge/ui/tools/ai_translator/task_feedback.py`、`tests/ui/tools/test_ai_task_feedback.py` | 任务级请求状态独立合并，避免和来源进度争用容量，保留统一交付顺序。验证轮询和兼容信号两种模式。 |
| `tests/ui/tools/test_ai_feedback_polling.py`、`tests/ui/tools/test_ai_partial_task.py`、`tests/ui/tools/test_ai_project_name_scheduling.py`、`tests/ui/tools/test_ai_result_identity_audit2.py`、`tests/ui/tools/test_ai_result_lifecycle.py`、`tests/ui/tools/test_ai_result_recovery.py`、`tests/ui/tools/test_ai_session_preparation.py` | 反馈、部分任务、工程调度、结果身份和会话准备测试改用正式变更并重读当前条目。 |
| `tests/ui/tools/test_ai_task_async_apply.py`、`tests/ui/tools/test_ai_task_session.py`、`tests/ui/tools/test_mixed_completion_integrity.py`、`tests/ui/tools/test_task_recovery_binding.py`、`tests/ui/tools/test_unified_task_progress.py`、`tests/ui/tools/test_unified_task_runtime.py` | 异步应用、任务恢复和进度测试使用正式变更，保持 8,300 条压力样本和原有校验。 |
| `tests/ui/tools/smart_assistant/test_theme_migration.py` | 在独立窗口复用按钮样式时禁止二次创建内置主题注册表，核对深浅色调色板和实际像素。 |
| `tests/ui/workbench/test_workbench_ui_polish.py` | 批量设为存疑走现有工程命令和投影夹具。核对工程快照、当前词条和表格行，旧条目仍保留原状态。 |
| `src/transbridge/ui/tools/smart_assistant/request_session_loading.py`、`tests/ui/tools/smart_assistant/test_request_session_scope.py` | 恢复会话时，仅在对话历史和助手状态均为空时省去多余写入。调度激活、恢复、读取与合并保持原流程，仍报告真实写入错误。 |
| `src/transbridge/persistence/v2/filesystem.py`、`tests/persistence/v2/test_session_snapshot_publication.py` | Windows 会话保存对错误码 5 和 32 做有界重试。以真实文件句柄和故障注入覆盖短暂占用、长时间占用和其他错误。 |
| `src/transbridge/ui/tools/ai_translator/_rule_editor_widget.py`、`tests/ui/tools/test_ai_rule_editor.py` | 重新加载相同动作规则时，复用现有控件和选区。规则变化时照常重绘，载入本身不发编辑信号。 |
| `tests/performance/ui_window_sampling.py`、`tests/performance/test_ui_window_sampling.py` | 独立验证窗口交替顺序、预热、全部原始样本、分组和合并 P95 统计，避免在已有大型测试文件内新增独立职责。 |
| `uv.lock` | 仅将 `faiss-cpu` 1.13.2 更新到 [1.16.1](https://pypi.org/project/faiss-cpu/1.16.1/)。Windows wheel 内的 SWIG 从 4.3.1 变为 4.5.1。独立导入旧版可复现 3 条内建类型缺少 `__module__` 的警告，新版在弃用警告视作错误时通过。 |
| `docs/changelogs/INDEX.md`、`docs/INDEX.md`、`docs/test-reports/desktop-assistant-and-local-logs-2026-12-26.md` | 补充本轮增量入口、测试范围和复测结果。 |

## 性能证据

Windows x64、CPython 3.12.12、PyQt6、`QT_QPA_PLATFORM=offscreen`。以 `tests/ui/fixtures/ui_foundation_window_tree.py` 中的 48 行代表性窗口树，在同一代码和依赖环境下对照刷新算法。旧路径使用本次修改前的 `palette_refresh.py`，两侧均采用优化后的图标代码。每个进程预热后交替切换浅色和深色 20 次，计入处理 Qt 事件，心跳使用 10 毫秒的 QTimer。表中为优化期间的对照，单位毫秒。

| 指标 | 原全树刷新中位数（范围） | 按需刷新中位数（范围） | 原 P95 | 按需刷新 P95 |
|---|---|---|---:|---:|
| 切换 | 231.9（215.1～335.1） | 89.2（82.7～99.2） | 271.8 | 95.3 |
| 心跳间隔 | 231.1（33.5～304.5） | 88.0（40.2～101.0） | 289.5 | 98.1 |

首轮探针中 1,835 个已应用样式的控件有 211 个可见。通过调整图标渲染，在单独导航栏的同一倍率下，构造时创建的 SVG 渲染器由 136 个降至 40 个，首次显示由 126 个降至 29 个。计数不能直接换算为整窗耗时。

### 窗口打开和正式性能复测

中途一次独立复测，窗口打开 P95 为 993.1 毫秒，基线 893.5 毫秒，当轮上限 938.2 毫秒。两组中位数分别是 626.4 和 626.6 毫秒，样本在第 12～16 对同步变慢。再做 20 对跟踪，窗口关闭后的控件数恒定，关闭后的主题订阅为零。没有证据把这一次超限全部归于主题注入。

性能分析发现，独立助手的欢迎页在构造和外层初始化时重复应用主题，每次都要重建并验证整个内置主题注册表。预热后用 cProfile 记录两次打开，按钮处理从 4 次共约 81 毫秒降至 2 次共约 1 毫秒，未再重建注册表。调整后的另一组 20 对跟踪中，基线和注入版的窗口打开 P95 分别为 538.9 和 550.9 毫秒。不同轮次的机器负载会变动，以上只把重复调用的变化归于该优化。

首次优化后独立测量 20 对窗口通过，打开 P95 为 540.5 毫秒，基线 536.7 毫秒。第三次严格全仓再次超限，基线 528.2 毫秒，打开 559.5 毫秒，上限 554.6 毫秒。仅最后两对的注入版耗时约 560 和 561 毫秒，显示阶段的 P95 反而比基线少 1.8 毫秒。构造阶段另有明确的重复开销。两次打开 AI 翻译工具共运行四次规则表刷新，累计约 85 毫秒。默认配置与已构造规则完全相同时改为直接复用。

20 个样本的近秩 P95 是第二慢的样本，容易受短时波动影响。离屏窗口打开固定采三组，每组两对预热、20 对正式采样，交替基线和注入版的先后次序。报告保留各组 P95 以及构造、显示和总耗时的所有正式样本。合并 60 个正式样本取第 57 项，不删除慢样本，不根据结果选择组或决定是否加测。原生 Windows 权威配置保持一组 10,000 行、20 对正式采样。冷启动、主题切换、心跳、内存、超时和全部阈值不变。第一次三组测量的基线和注入版 P95 分别为 527.9 和 531.6 毫秒。

拆分采样逻辑后再做独立测试，13 项通过，用时 125.41 秒。三组的窗口打开 P95（基线／注入版，单位毫秒）分别为 527.0／532.3、534.1／535.3、522.7／532.1。全 60 对基线中位数 514.5（500.3～541.4），注入版中位数 516.8（504.3～541.5）。20 次主题切换的中位数为 62.9（59.9～66.6）。500 次预热后再测 100 次生命周期，常驻内存增量为零，关闭后的主题订阅为零。空闲时没有主题定时器或窗口树扫描，重复选择当前主题没有再次设置调色板或写配置。

| P95 指标 | 实测（毫秒） | 上限（毫秒） |
|---|---:|---:|
| 主题切换 | 66.1 | 250 |
| 事件循环心跳间隔 | 65.8 | 200 |
| 窗口打开 | 534.4 | 554.9（基线 528.5，取基线增幅 5% 和增加 10 毫秒中的较宽者） |

## 验证

- 使用 `uv sync --locked --inexact --no-cache` 同步当前工程环境。预览及实际安装仅更新 FAISS。分别以新旧两个版本写入和读取合成 `IndexFlatIP`，双向核对行数、维度、重建向量、排序与内积分数，均一致。原索引无需迁移。未改动用户向量库。
- `uv run --offline --no-sync --no-cache pytest` 配合 `-W error::DeprecationWarning` 对扩大扫描涉及的 14 个测试文件复验，179 项通过。单独验证隐藏页和工作台颜色 8 项通过。8,300 条异步应用压力回归保留原规模和门槛。
- 旧报告用 id 和本地键同时引用同一词条时，批量提交会遇到重复目标，或在错误与警告并存时重复计数。四组别名回归在修复前均失败，合并后同批词条仍能正常写回，后处理与原文匹配组 237 项通过。
- 严格全量初跑暴露三处问题。主题约束将账户箭头字段名末尾的 `color:` 当成颜色样式声明，改用 `_account_hint_tint`，保留约束和实际调色板比较。先跑 `test_pressed_secondary_action_retains_readable_text` 再跑 540 像素菜单用例，展开时首个按钮的横坐标从 191 变成 231。隐藏头像后账户按钮的推荐尺寸发生变化，父布局仍按旧尺寸分配。调用 `updateGeometry()` 后两种窗口宽度均通过。分别用已登录和未登录样本运行两项新测试，旧实现均失败，修复后均通过。控件、文件工作台、主窗口、主题、导航和图标联跑共 101 项通过。
- 工作台批量标记测试的命令替身原本只返回成功，不会写入工程。去掉对旧对象的就地写入后，这个替身无法再产生提交结果。改用 `CurrentEditingProject` 分别验证两行，仍检查工具栏的显示、计数和清除。工作台、重置操作和分页编辑联跑共 59 项通过。
- 独立主题、欢迎页、会话布局、技能与调色板 39 项通过。严格全量初跑共 14,644 项通过，3 项失败，25 项跳过，1 项排除，用时 1,624.16 秒。三处修正及新增的 7 项回归在下一次整仓运行中通过。
- 第二次严格全仓 14,653 项通过，1 项失败，25 项跳过，1 项排除，用时 1,135.75 秒。失败发生在 `test_real_interrupted_step_receipt_storage_failure_stays_with_original_session` 准入之前。新建会话仅有修订 0 的空快照，后台恢复时的 `save_history` 触发 `ADMISSION_PERSIST_FAILED`。单条重跑 42 次均未复现。连续运行 `test_release_concurrency.py` 14 轮后，182 项中有 3 项出现同一初始暂停。用临时诊断探针捕获异常链，三次均在 Windows 的 `MoveFileExW` 替换会话记录时出现 `WinError 5`。无法从原全仓日志确定当时占用文件的进程。
- 空历史写回原本只会增加空的记录字段和修订。新逻辑移除这一次写入。需要提交时仍持有原写租约，遇到 Windows 访问拒绝或共享冲突，仅重试同一份已验证临时文件的原子替换，依次等待 5、10、20 毫秒。持续失败保留旧快照和原始异常，不重放业务命令。四项会话恢复和四项文件回归纳入最终测试。新增的临时占用、持续错误 5 和 32 三项在修复前均失败。修复后持久化和助手联跑 90 项通过，另以 `--keep-duplicates` 连续运行并发文件 14 轮，182 项全部通过。
- 第三次严格全仓 14,661 项通过，1 项失败，25 项跳过，1 项排除，用时 1,209.27 秒。助手并发组通过，唯一超限的是上文记录的窗口打开 P95。动作规则、默认配置及预检等联跑 50 项通过。新增的控件复用测试在修复前失败。
- 第四次严格全仓 14,664 项通过，1 项失败，25 项跳过，1 项排除，用时 1,234.83 秒。界面性能、采样及超时 13 项全部通过。2 万条术语收尾用例某次轮询读到三个状态，其中两份来源进度和一份任务级请求状态共用同一个淘汰队列。将队列容量设为两个来源时，轮询和兼容信号模式均能复现来源进度被误淘汰。任务级状态改用单独一个位置，只保留最新值，仍按统一序号在完成通知之前交付。原来的来源进度上限、轮询频率和 2 万条压力用例保持不变。
- 反馈与工作线程联跑 34 项通过。单独连续十次运行 2 万条压力用例全部通过。每轮产生 206 条进度，界面实际渲染 6～10 次，来源缓冲最多两条，请求快照最多一份。耗时中位数 0.203 秒（0.125～0.265 秒），Qt 最大事件间隔为 78 毫秒。
- 第五次严格全仓单进程运行收集 14,693 项，14,667 项通过，0 项失败，25 项跳过，1 项排除。pytest 未报告警告，用时 1,215.94 秒，退出码 0。跳过的 25 项中，12 项依赖原生 Windows 窗口，8 项受 Windows 文件名、路径或符号链接权限限制，3 项需要主动启用真实安装器，2 项缺少本地 EET 样本。仅排除真实 ParaTranz 账户冒烟。
- 助手原生窗口在独立进程中使用 `QT_QPA_PLATFORM=windows`，12 项通过，用时 1.74 秒。Ruff 检查、格式检查及 `git diff --check` 通过，3,361 个文件格式合规。

### 复测命令

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONFAULTHANDLER = '1'
$env:TRANSBRIDGE_RUN_INSTALLER_TESTS = '0'
$env:NO_PROXY = '127.0.0.1,localhost,::1'
uv run --offline --no-sync --no-cache pytest tests/performance/test_ui_window_sampling.py tests/performance/test_ui_foundation_profile_timeout.py tests/performance/test_ui_foundation_performance.py -s -q -W error::DeprecationWarning -W error::PendingDeprecationWarning --basetemp=out/q27/perf5 --tb=short
uv run --offline --no-sync --no-cache pytest tests -m "not llm" --deselect=tests/contracts/paratranz/test_terms_api_contract.py::test_live_terms_list_smoke_requires_explicit_dedicated_project -W error::DeprecationWarning -W error::PendingDeprecationWarning -q -ra --durations=12 --basetemp=out/q27/pass5 --tb=short
$env:QT_QPA_PLATFORM = 'windows'
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_window_native_interaction.py -q -ra -W error::DeprecationWarning --basetemp=out/q27/winfinal --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

## 兼容性与复验边界

- 使用仓库锁文件同步 FAISS 即可。未改变工程、译文或索引文件格式。仍支持原有向量库公开导入。只用项目当前类型的合成索引验证双向兼容，未读写实际用户库。
- `PostProcessor.process_entries(..., apply_changes=True)` 在传入的列表中替换有变化的元素。先前保留的对象引用仍表示原版本，需要从列表重读。要写回完整集合，使用 `process(collection)`。通过旧接口直接修改已发布的条目仍会触发兼容性警告。
- 全仓保留慢测与离线集成，未访问真实模型、外部 ParaTranz 账户或执行安装升级。性能数字来自离屏 48 行样本。Windows 原生交互测试单独验证助手窗口，不覆盖可见桌面上的完整性能验收。实机复核时可在多屏缩放环境切换浅色、深色并展开原先隐藏的工作台和助手，检查草稿、选区、明暗和菜单位置。
