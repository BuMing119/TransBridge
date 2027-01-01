# 全软件交互简化与本地排障日志实施计划

2026-12-25 · 独立项目 `desktop-interaction-and-logging`。产品方向已确认，方案草稿。基线为 `b457ac39`。2026-12-26 S01～S10 已接入开发版，S11 已执行离线复查，未完成跨平台实机验收。各项测试命令与遗留范围见[联验报告](../../docs/test-reports/desktop-assistant-and-local-logs-2026-12-26.md)和[本轮增量](../../docs/changelogs/desktop-interaction-and-logging/story-01-to-11/2026-12-26-001-desktop-feedback-and-local-logs.md)。

| 任务 | 开发版结果和限制 |
|---|---|
| S01 | 任务结果与技术详情分开，按实际能力显示动作。旧历史缺少部分完成标记时不补推。2026-12-27 [工程失败提示、导出文案与日志目录名复测](../../docs/changelogs/desktop-interaction-and-logging/story-01-to-11/2026-12-27-003-project-feedback-and-log-names.md) |
| S02 | 建项使用“导入其他格式…”和“同时导入已有译文”，更新帮助、语言资源、主题和设置反馈 |
| S03 | 列表保留有效选择，工程重建限定当前版本和重试次数，未保存的编辑继续阻止退出 |
| S04 | 普通导出自动检查，100 个合成文件实际重试 15 个失败项。限仍能重建安全输入的操作，跨插件套用等无此保证时不开放重试 |
| S05 | 术语关联和预览按业务状态判断，替换前核对已审阅目标，保留独立同步确认。同一查询后台刷新时[保留刚选择的目标页](../../docs/changelogs/desktop-interaction-and-logging/story-01-to-11/2026-12-26-002-terminology-navigation.md) |
| S06 | 合并后仅补存记录，普通进度由事件驱动，保留日志查看与离线找回 |
| S07 | 私信与讨论结果未知时保留同账户草稿并只读核对。私信草稿随桌面进程结束而释放 |
| S08 | 按组记录模型实际参数，复用组内未变材料。流式业务回调实时交付，响应在结束或中断时整体保护后写盘，进程崩溃可能缺最后一次响应 |
| S09A、S09B | 已接入同步比较、工程和文件发布明细，保留已完成与待核实的区别。无法安全分类的扩展字段不记录 |
| S10 | 可打开本机日志目录，清空和正式删除会话分开处理。仅在临时目录实测跨进程占用、到期和超限。保留 14 天、5 GiB 初值 |
| S11 | 离线服务、合成工程、Qt 离屏布局与键盘检查见报告。未遍历每个真实账号、物理屏幕与系统辅助技术组合 |

## 接手入口

1. 先读 [FR35 的行为、示例和边界](../../docs/requirements/desktop-interaction-and-logging.md) 和 [ADR-059 的职责、恢复与日志约束](../../docs/adr/059-desktop-interaction-and-logging.md)。相关既有行为见[需求总表](../../docs/requirements.md) FR3.4、FR4.5～4.6、FR19.11、FR19.15、FR22.3、FR26 和 FR32。沿用 [ADR-046](../../docs/adr/046-purpose-aware-data-projection.md) 的业务保真规则。
2. 从 S01 开始，先写能复现现状的聚焦测试，再沿生产入口修改。下文源文件相对 `src/transbridge/`，测试按文件名在 `tests/` 中定位。每项完成后在本计划标注实际状态、验证命令、遗漏和增量记录。验收时用合成工程、临时目录、模拟服务和假凭据。
3. S01 后分别推进 S02～S07 和 S08。先落实 S08 的目录、写入及凭据约束。S09 中的同步部分依赖 S07、S08，工程和文件部分依赖 S03、S04、S08。S10 统一验收 S08、S09 的日志生命周期，S11 汇总所有入口。新日志写入、容量与安全清理须一起通过验收。
4. 移除聊天中的计划任务编号播报由[助手首发计划 S03](../assistant-conversation-interaction/plan.md) 负责。FR35 S06 只验证联动效果，S08 负责本地调用明细。两项目分别记录验收状态，助手专属改动未完成时注明关联验证待办，其他工作继续。

## S01　让普通任务结果只显示业务信息

**依赖**　无。FR35.2～3、FR35.7。

- 从 `ui/shell/task_navigation.py` 的结果和诊断分支做第一条贯通测试。普通结果当前直接拼接编号、英文状态、诊断和整段详情。`ui/operations/execution_result.py` 已区分正文和详情，但仍可能把诊断原文放进正文。核对 `ui/operations/execution_dialog.py` 与 `ui/shell/task_center/panel.py` 的提示气泡和读屏文本。
- 复用现有任务状态和能力，将成功、部分完成、取消、确定失败与待核实映射为玩家能理解的状态和动作。用相同事实生成普通结果与按需技术详情。检查普通结果、诊断和日志各自的真实去向，不能把日志字段出现在源码里当成玩家已经看到。补充共享展示函数时只处理真正共用的状态，不建统一错误大表。保留正式任务的内部身份、归属校验和完整异常链。
- 在 `ui/guidance/state_machine.py`、`ui/operations/runtime_adapter.py` 移除重试工厂、运行编号说明。检查 `ui/main_window.py`、`ui/shell/intent_composition.py`、`ui/shell/task_center/controller.py`，一次失败只在所属入口说明一次。无可用重试动作时不能承诺重新发起必定安全。
- **验收**　扩展 `test_desktop_task_navigation.py`、`test_task_center.py`、`test_execution_result_ui.py`、`tests/ui/guidance/`。同一错误从后台和窗口两路到达仅提示一次。两项任务同文失败可分别追查。一般结果、复制和气泡无内部编号，诊断能定位原运行。业务键、路径和原文保持不变。

## S02　建项、帮助与非核心页面

**依赖**　S01。FR35.1～4、FR26.2～3。

- 在 `ui/shell/project_creation_form.py`、`start_center_controller.py`、`start_center_landing.py` 对齐“导入其他格式…”和“同时导入已有译文”。同步文件选择标题、错误指向、说明、帮助与测试。非插件入口仍只在创建页，保留格式校验、默认取消和草稿。核对 `ui/coordinators/parse_coordinator.py`、`migration_coordinator.py` 的错误码。当前 `ui/workbench/translation_import_dialog.py` 一次选一个来源，不为防御分支新造多格式混投。
- 核对 `ui/shell/context_help_topics.py`、`tool_windows.py`、`ui/settings/center_layout.py`、`ui/settings_dialog.py` 和 `ui/tools/ai_translator/custom_profile_view.py`。从正式桌面启动，区分可选组件、设置缺项、测试宿主、暂时忙碌与真实接线故障。帮助说用途和操作，删掉架构解释。主动切换主题失败要指明当前主题。
- 同步 `ui/i18n/messages.pot` 和 `ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po`。仓库目前未跟踪编译后的 `.mo`，按现有资源加载和构建流程验证，不手工提交生成文件。核对词典、结果处理设置、更新安装、历史搜索和模型管理的空态、失败、取消与缺少配置，避免错误弹窗直接拼接异常。
- **验收**　扩展 `tests/ui/foundation/test_locale_service.py`、`test_project_creation_form.py`、`test_project_creation_file_workflow.py`、`test_command_palette_help.py`、`test_settings_keyboard_navigation.py`、`test_update_controller.py`。无账号也能创建本地工程。取消非插件选择后原输入不变。缺少组件时没有可进入的无效空页。检查实际界面、语言回退和帮助中均无旧按钮名称。正常帮助搜索仍能找到专有格式和用户熟悉的术语。

## S03　自动更新列表，保护工程、草稿和退出恢复

**依赖**　S01。FR35.4。

- `ui/shell/task_center/controller.py` 已在动作结束后刷新。和 `task_navigation.py` 合并重复请求，处理记录消失和版本变化。`ui/shell/command_palette.py` 已重查搜索结果，直接更新可见列表。`ui/tools/ai_translator/task_history_dialog.py` 刷新后不再要求再刷新一次。保持关键词、滚动和有效选择，旧点击不得应用于新行。
- 沿 `persistence/project_store/opening.py` → `ui/coordinators/project_open_operation.py` → `ui/project_view_binding.py` 验证正式分页路径。单测覆盖 `project_coordinator.py` 非分页分支清空旧内容后的情况。先确认是否有更新的有效工作台，再按 ADR-059 第 2 节重载或进入现有恢复视图。已提交的工程创建、切换或来源更新只重建界面。
- 检查 `ui/workbench/project_paging.py`、`inline_edit.py`、`ui/dialogue/editing.py`、术语编辑、`ui/shell/project_save.py` 和 `ui/shell/window_lifecycle/lifecycle.py`。保留草稿，真实未保存仍阻止静默退出。简化 `ui/shell/save_recovery.py` 弹窗，包内已有“恢复说明.txt”，保留恢复条件和校验。
- **验收**　扩展 `test_project_open_guards.py`、`test_project_open_operation.py`、`test_inline_edit_recovery.py`、`test_dialogue_draft_focus.py`、`test_save_completion_state.py` 和 `test_save_recovery.py`。模拟 A 晚于 B 返回、连续变化、重载失败、关窗时保存未完成、备份后又有编辑。无空白假成功、刷新循环、跨版本提交或丢稿。

## S04　一次导出和只重试失败文件

**依赖**　S01。FR35.5、FR4.5～4.6。

- 先回归已有自动导出，再追踪 `ui/operations/` 下 `coordinator.py`、`plan_dialog.py`、`plan_presenter.py`、`plan_view.py`、`write_dialog.py`、`write_feature.py`、`write_batch.py` 和 `production.py`。普通路径仅“导出”，后台沿用 `application/preflight/operation.py` 和具体格式检查。FOMOD、跨插件套用和多方案输出保留各自的真实选择与冲突处理。
- `runtime_adapter.py` 有 `failed_subset_factory` 和 `retry_failed`，不能据此认定生产请求已接通。沿 `production_support.py` 检查请求生成、结果身份和可重试标志，复用安全子集能力。根据原输入和各输出结果重新准备失败范围，一次点击只创建一次新尝试。未能证实发布结果时先查文件，变化后重新确认覆盖。
- `execution_result.py` 不再要求关闭后逐个写回。同步执行窗口和任务中心的文件结果、查看原因、打开输出位置及可用动作。无法重建安全输入时给出具体修复路径。
- **验收**　扩展 `test_operation_plan_coordinator_async.py`、`test_batch_output_conflicts.py`、`test_target_plugin_workflow.py`、`test_fomod_execution_feedback.py`。核对 85/15 案例的实际写入名单及次数，再加入多方案同名、取消、连续点击、写出后持久性未知、确认后目标变化。旧文件、备份、已成功输出和格式保真不受损。

## S05　术语与同步的决定不再依赖文案

**依赖**　S01。FR35.3、FR35.5。

- 从 `bootstrap/terminology_sync_inputs.py` 和 `application/terminology_sync/` 输出可区分的关联状态与原因。将 `ui/tools/terminology/sync_view.py`、`sync_presenter.py` 的“同步映射”“另一 Variant”字符串判断一起移除，保留首次关联、更换关联的不同权限与确认。稳定状态决定动作，显示文案集中在现有 `sync_copy.py` 等对应展示位置。
- 用户发起同步后自动检查并生成必要的影响摘要，显示新增、变更、冲突及待处理项。保留独立同步和双向写入的正式确认，过期选择重新核对。已有“下载并保存”仍直接处理确定项。
- **验收**　扩展 `test_sync_presenter.py`、`test_sync_view.py`、`tests/contracts/terminology_sync/test_desktop_assistant_parity.py`。将可见文案换成不同语言，确认行为与调用次数不变。更换关联只确认一次，拒绝或目标变化零写入。检查无来源、无权限、已有冲突及部分完成。

## S06　AI 结果和助手进度

**依赖**　S01。FR35.2、FR35.5。

- 区分 `ui/tools/ai_translator/` 下 `task_merge_review.py`、`task_merge_dialog.py` 的结果写入与记录补存。复用 `application/tasks/result_application.py`、原操作标识及已存在的收尾逻辑。记录失败时安全自动补一次，仍失败给“重试保存”。刷新和关闭不得重复应用。工程保存、结果保存和记录失败分别说明。
- `task_activity.py` 现按日志前缀和图标判断阶段。沿事件来源传递真实状态，保留详细日志，普通进度不解析自然语言。检查 `task_completion.py`、`task_result_flow.py`、`task_progress.py` 和恢复提示。
- 检查 `ui/tools/ai_translator/task_adapter.py` 的 `state.value`，以玩家可用动作说明当前状态。处理 `_polish_preview_dialog.py`、`_llm_log_viewer.py`、`llm_log_reader.py` 的异常与读取失败提示。查看器内主动查看的技术内容保真，窗口状态区只说明读取影响。
- **验收**　扩展 `test_ai_task_action_flow.py`、`test_polish_preview_dialog.py`、`test_llm_log_popup.py`、`test_ai_task_activity.py`、`test_ai_task_history_ui.py`、`test_ai_task_async_apply.py`、`test_failure_diagnostics.py`。模拟合并后记录写失败、部分成功和关窗。断言正文合并一次、额外模型请求为零，独立保存问题不被去重吞掉。 联合助手 S03 在实际聊天入口回放计划启动、暂停与重试，核对无内部编号、失败只提示一次。

## S07　ParaTranz 错误与发送结果

**依赖**　S01。FR35.2、FR35.5。

- `application/ports/paratranz.py` 已有 `ExternalServiceError` 分类。`ui/workers.py` 保留异常对象，但部分订阅者只收到拼接后的字符串。迁移到按实际原因反馈，复用 401 重新登录，分别处理权限、限流、网络、超时、冲突、取消和未知。检查 `paratranz/paratranz_client.py` 已有重试限制，不叠加自动重放。
- 遍历 `ui/paratranz/` 的讨论、私信、词条列表及详情、文件、项目、成员、术语、导出。重点测试 `mails_dialog.py`、`issues_tab.py` 中已发出但未收到结果的情况。保留原账号、对象和草稿，不清除后来输入的文字。只能在能可靠判定时更新为成功或未发送。
- **验收**　扩展 `test_paratranz_discussion_mail_pagination.py` 和相关页测试。模拟服务写入成功后断开、服务明确拒绝、读取失败、切换账号及关窗。核对 POST 次数、草稿和反馈，不能展示裸 HTTP 信息或要求无依据的重发。

## S08　统一日志归属，逐次还原 AI 与助手调用

**依赖**　S01。FR35.6～7，ADR-059 第 3～5 节。

1. **先统一写入位置。** 从 `ui/app.py` 的 `_setup_logging` 和 `ui/tools/ai_translator/workflow_log_store.py` 入手。按 [ADR-059 第 4 节](../../docs/adr/059-desktop-interaction-and-logging.md#log-layout) 统一六类目录、可读名称、完整归属、组内引用与关闭状态。复用 `workflow_log_writer.py` 有界后台写入和有序关闭。将共用的路径和写入能力放在不依赖 Qt 的模块，通过现有装配入口提供，保留原导入路径。新目录先通过凭据和私信隔离用例，失败时不写不安全材料。
2. **记录最终输入。** `infra/llm_client.py` 负责客户端创建。沿 `infra/openai_client.py`、`infra/anthropic_client.py`、`infra/openai_tool_calling.py`、`infra/anthropic_tool_calling.py` 等实际发送路径，核对工具、缓存选项、消息转换和重试修正。每次尝试捕获最终业务参数和值。保留 `workflow_logging_client.py` 的原始响应、流式片段和无效响应，关联同一调用，避免两层重复写全文。沿用 `llm_log_reader.py`，验收原有查看和离线找回功能。
3. **还原主、子任务。** 对照 `smart_assistant/conversation_orchestrator.py`、`conversation_client.py`、`llm_turn_runner.py`、`tool_execution_handler.py` 及 `smart_assistant/agents/agent_runtime.py`。按会话及当轮请求保存未变化的静态版本、引用顺序、当次动态原文和实际返回。区分拒绝执行、已执行、失败和修改结果。收起界面详情不影响记录。跨组不得依赖会过期的原件。
4. **验收。** 扩展 `test_workflow_logging_client.py`、`test_live_llm_logs.py`、`test_business_data_boundaries.py`、`test_proofread_log_recovery.py`、`test_openai_tool_calling.py` 和 `test_anthropic_tool_calling.py`。模拟两模型并发、同一请求内十次调用使用相同工具定义、中途更换定义、历史裁剪、压缩、临时提示、术语注入、缓存参数被拒后重试、空响应、错误 JSON 及流中断。结束后改模板和配置，停用原组装逻辑，仅从保留组逐次还原并与模拟客户端收到的业务参数逐字段逐字比较。未变材料在组内只存一份。正常返回但漏术语或错选工具也须可查，合法 token/password 游戏文本保持原样。

## S09　同步、工程和文件的本地明细

**依赖**　沿用 S08 的写入和目录约定。FR35.6～7。下列两部分都通过才能关闭 S09。

### A　ParaTranz 同步（另依赖 S07）

- 保持 `paratranz/file_publication.py`、`paratranz/sync_diagnostics.py`、`application/categorized_upload/diagnostics.py` 的通用诊断有界。按原检查和执行编号关联上传、下载、匹配及合并明细。只记录实际参与处理的业务内容，保留参与比较但未修改的项和理由。不得重复抄写整包或为了记录再次联网。
- 扩展 `test_sync_diagnostics_logging.py`、`test_file_upload_production.py` 及下载用例。模拟服务返回成功但同名词条错配、部分写入、失败和未知结果。逐项查到当时内容、选择及实际提交范围，未涉及文件不进明细，额外请求为零。

### B　工程与文件（另依赖 S03、S04）

- 沿 `ui/coordinators/project_open_operation.py`、`parse_coordinator.py`、`ui/shell/project_save.py`、`ui/shell/save_recovery.py` 追到 `application/projects/save_result.py` 等实际结果来源。记录打开、导入、保存、备份、恢复的来源和路径、工程和版本、关联词条、失败点及实际保存结果。复用正式回执，区分译文已保存与附属记录失败。UI 只关联操作，不能按界面成功字样推断磁盘状态。
- 沿 `application/io/operation_write/preflight.py`、`application/io/operation_write/workload.py`、`application/io/operation_write/publication_result.py` 和 `application/io/operation_write_batch.py` 记录每个文件和方案的实际输入、输出位置、所用词条及结果、检查、备份、写出和发布状态。覆盖检查阶段即停止、无备份、新建、替换、取消、部分完成及只重试失败文件。关联原尝试和重试，不复制整个插件或工程。
- 扩展 `test_project_open_operation.py`、`test_save_completion_state.py`、`test_save_recovery.py`、`test_batch_output_conflicts.py`、`test_write_batch_sst.py`、`test_target_plugin_workflow.py`。用临时目录对照实际文件和日志，包含正常完成但选错源译文、写出后状态未知、保存与备份分别失败。单凭首次记录可核对来源、相关译文、目标、备份及写入次数。记录失败不改变原结果。

### 共同验收

沿 `application/security/data_projection.py`、`application/security/diagnostic_logging.py`、`ui/app.py` 与各独立出口检查 S08～S09。扩展 `test_logging_setup.py`，两账户合成凭据覆盖异常链、回显、认证头、Cookie、URL 参数、秘密工具字段和跨片段。成功和失败都扫描实际文件、目录名和控制台。凭据及私信正文零命中，保留普通业务文字和必要本地路径。

## S10　打开日志文件夹、删除会话与自动清理

**依赖**　S08、S09。FR35.6～7，ADR-059 第 4～5 节。

- **唯一新增入口。** 在 `ui/shell/action_catalog.py`、`menu_builder.py` 和 `intent_composition.py` 连接“帮助 → 打开日志文件夹”。复用 `ui/shell/file_desk_controller/controller.py` 打开本地目录的现有做法。定位与实际写入一致的根目录，放置 FR35.7 指定的“日志说明.txt”。无工程、无账号也能打开。目录不可用给出实际影响，不触发网络或数据打包，保留现有 AI 查看器。
- **清空与删除。** 以 `application/assistant_requests/conversation_visibility.py` 验证清空不删日志。沿 `ui/tools/smart_assistant/panel_sessions.py` → `application/sessions/gui_facade.py` → `application/sessions/lifecycle.py` 在正式删除结果处处理专属明细。不能以列表暂时移除、按钮点击或关窗判定删除成功。验证删除失败回滚、清理被占用后重试、迟到子任务、重启及不同 owner 隔离。删除工程不触发会话级清理。
- **自动清理。** 在 S08 的非 Qt 日志模块按 ADR-059 第 5 节实现。启动和写入结束后后台处理，以活动任务、会话及跨进程使用状态为准，文件句柄暂时关闭不能证明任务结束。保留 `application/translation/proofread_log_recovery.py` 可离线读取的历史校对文件。扫描限于受管组，严禁在真实用户日志目录试删。
- **验收。** 扩展 `test_main_window_shell.py`、`test_help_and_about.py`、`test_gui_session_management.py`、`test_session_management_actions.py`、`test_session_lifecycle.py`、`test_request_session_isolation.py`、`test_workflow_log_lifecycle.py`、`test_workflow_log_writer.py`、`test_llm_log_popup.py`。用模拟系统目录打开动作、隔离目录、固定时钟及小配额覆盖同秒同名、短码碰撞、非法和超长名称、到期、超限、最新完整任务超限、追加间隙、跨进程占用、链接越界、未知文件、说明文件冲突、目录不可写、磁盘满和中途退出。无误删、重建或自动上传。另用大型合成翻译与校对任务记录日志总量、各组大小和清理结果，复核 14 天、5 GiB 初值。

## S11　全软件复查与交付

**依赖**　S01～S10。逐项验收 FR35.1～7。

- 对照 FR35.1 的每个模块走正式入口，记录入口、触发条件、实际可见文字、预期动作、日志证据、测试和未覆盖原因。在 QA 报告里区分生产可达、仅测试宿主、技术详情、正常业务键和已移除分支。搜索命中数不能冒充界面问题数量。新增发现按对应 Story 补完再收口。
- 搜索 `Run ID`、`Variant`、`重试工厂`、`预检`、`阻塞项`、`回执`、`未接入`、`请刷新`、`重新打开`、异常插值、状态枚举及诊断码，追到显示位置和上游决策。走查帮助、快捷搜索、翻译资源、工具提示、无障碍名称、历史和复制。不得把原文、业务 ID 或明确打开的技术详情当违规。
- 关键场景在正常窗口、小窗口、高 DPI、浅深主题下检查键盘焦点、Enter/Esc、加载与禁用、空态、重复点击、取消、关闭与迟到回调。核对真实服务调用替身、输出文件、已保存内容和脱敏日志。界面自动化与人工视觉结果分开记录。
- 下列命令为开发后验证起点。每个 Story 先执行上列相关测试，并补跑新增用例。最终交付列出运行结果、跳过项和人工验证范围，不能把立项时的文档检查写成代码验收。

```powershell
uv run pytest tests/ui/guidance tests/ui/test_desktop_task_navigation.py tests/ui/test_task_center.py tests/ui/operations/test_execution_result_ui.py -q
uv run pytest tests/ui/operations tests/ui/tools/terminology tests/contracts/terminology_sync tests/application/terminology_sync -q
uv run pytest tests/ui/test_logging_setup.py tests/ui/tools/test_workflow_logging_client.py tests/ui/tools/test_workflow_log_writer.py tests/application/translation/test_proofread_log_recovery.py tests/contracts/paratranz/test_sync_diagnostics_logging.py -q
uv run pytest tests/infra/test_openai_tool_calling.py tests/infra/test_anthropic_tool_calling.py tests/application/sessions/test_gui_session_management.py tests/ui/tools/smart_assistant/test_session_management_actions.py -q
uv run pytest tests/ui/test_main_window_shell.py tests/ui/test_help_and_about.py tests/ui/foundation/test_locale_service.py tests/ui/tools/test_polish_preview_dialog.py tests/ui/tools/test_llm_log_popup.py -q
uv run pytest tests/ui tests/smart_assistant -m "not llm and not integration and not slow" -q
uv run ruff check src tests
uv run ruff format --check src tests
git diff --check
```

**回退**　按入口撤回新增交互，停用新增明细与自动空间清理，保留当前可读日志、原持久化格式及已删除会话的待清理责任。已提交的写入不重放，既有保护和恢复能力不撤销。已删除的日志不能恢复，清理范围必须先经隔离验证。
