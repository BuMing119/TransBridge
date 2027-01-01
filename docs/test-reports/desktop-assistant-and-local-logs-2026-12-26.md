# 桌面助手、任务反馈与本地日志联验

2026-12-26 · Windows · Python 3.12.12 · pytest 9.1.1 · 基线 `b457ac39` 与本轮工作区

**结论**　已接入开发版。用临时工程、合成插件、假凭据、模拟模型服务、模拟 ParaTranz 及离屏 Qt 验证。实际模型质量、联网费用、物理显示和系统辅助技术尚未验证，不能据此签署发布验收。

| 项目 | 本轮记录 |
|---|---|
| [FR7.18 与 FR7.19](../../plans/assistant-conversation-interaction/plan.md) | [对话与共享模型预设 S01～S09](../changelogs/assistant-conversation-interaction/story-01-to-09/2026-12-26-001-conversation-and-models.md) |
| [FR35](../../plans/desktop-interaction-and-logging/plan.md) | [桌面反馈与日志 S01～S11](../changelogs/desktop-interaction-and-logging/story-01-to-11/2026-12-26-001-desktop-feedback-and-local-logs.md) |

## 助手的可观察结果

- 从桌面助手面板发送检查任务。主会话选择精校，术语指定快速，语气指定精校。服务替身收到的模型分别为 `quick-test` 和 `proof-test`，主会话仍为 `proof-test`。按项显示用量，两个子任务各计 30 个模拟 token。查看报告、翻页和选择建议不再调用服务。证据见 `test_desktop_agent_journey.py` 和 `test_agent_journey.py`。
- 后续要求只改术语，确认卡只出现对应建议，提交后可撤销。拒绝确认不写入。确认前手工改译则停止写入，保留用户修改。一个子任务超时不覆盖另一项的结果。检查单项进度、依据与修改范围分别见 `test_agent_progress.py`、`test_agent_result_review.py`、`test_change_review.py`。
- 普通读取、已授权检查及只读计划不反复确认。暂停、继续、停止与明确重查依据用户原话定位检查。否定、引用、目标不清会拒绝执行或要求澄清。逐项记录控制结果，目标过期时其余项仍可处理。暂停后可安全重试，写入不明时只能先核对。见 `test_agent_intent.py`、`test_agent_messages.py`、`test_operation_confirmation.py`。
- 设置中分别创建两个服务账户和预设，另设全局环境变量。显式账户使用自身凭据，缺少必需凭据时零发送。同账户模型共用并发上限，跨账户重建输入。模拟 A、B、A 排队，分别在建批前后重开，核对两轮共六次实际路由目标、顺序及材料。关闭旧预设不能触发隐式切换。见 `test_model_presets.py`、`test_model_preset_dialog.py`、`test_routing_recovery.py` 和 `test_agent_provider_matrix.py`。
- 已移除编号命令、独立调查窗口、模板角色与跨工程分享。图格式仍有角色和实例字段，图执行、检查点与恢复测试仍使用它们。保留内部重查操作的原因见[计划 S04](../../plans/assistant-conversation-interaction/plan.md)。未发布旧会话保留原位，不迁移或降级读取。

### 动态委派 S12 五项记录

按[动态委派发布条件](../../plans/assistant-agent-delegation/plan.md#s12-release)分别追踪。下表均为开发环境的离线证据。

| 项目 | 样本、断言和结果 | 证据入口 |
|---|---|---|
| 当前会话恢复 | 通过。当前会话、归档、目录重建、附件清理和中断重开沿用已核实的材料，旧的提交或模型调用不因重开重放 | `test_session_request_storage.py`、`test_session_catalog_recovery.py`、`test_assistant_attachment_cleanup.py`、`test_agent_recovery.py` |
| 报告证据 | 通过。命中 1,000 项而只交付 20 项时完整读取计 20。重复读取不扩张范围，伪造、借用、过期、越界和有缺口的证据均不可用 | `test_read_evidence.py`、`test_scoped_queries.py`、`test_agent_recovery.py` |
| Skill 授权 | 通过。缺省、显式空和非空限制分别处理，非法声明不扩大权限，拒绝的工作不能启动或发送。手动技能和内置技能单独处理 | `test_agent_skill_loading.py`、`test_agent_scope.py`、`test_desktop_investigation_protocol.py` |
| 出站与恢复 | 通过。两类适配器使用替身检查发送、暂停、取消、撤权和额度限制。重启不重置预算，迟到用量只修正差额 | `test_agent_provider_matrix.py`、`test_agent_budget.py`、`test_agent_task_runtime.py` |
| 任务隔离 | 通过。不同请求的查询、分页、控制和结果读取受归属约束。失效的选择与授权无法转为普通控制。用户能在任务中心直接管理 | `test_agent_context_isolation.py`、`test_agent_task_runtime.py`、`test_request_session_isolation.py`、`test_task_center.py` |

路由脚本以原始合成对话和模拟响应做离线回放，因输入协议改变更新 16 条样本的输入摘要。回放通过，真实评估要求的 13 项未执行，状态保留 `not_passed`。未启动收费调用，不能推断线上选模、实际费用或回复措辞。

## 桌面入口走查

下表记录正式入口的反馈和动作。引号内为界面文字或断言核对的片段，数量来自合成样本。窗口、任务、工程和文件均通过实际代码操作，网络响应、系统目录打开、凭据存储和安装执行使用替身。测试文件名相对 `tests/`，同一用例可能覆盖多个入口。

| 入口与条件 | 可见反馈和允许动作 | 日志或测试证据 |
|---|---|---|
| 任务中心、后台通知和执行窗口遇到失败 | 任务名和结果就地显示，例“AI 翻译 · 运行中”。部分读取区分完整、部分和未读。同一次操作只提示一次，同文失败仍各自可查。按能力显示取消、重试或技术详情 | 诊断保留原运行身份。`test_task_center.py`、`test_desktop_task_navigation.py`、`test_execution_result_ui.py` |
| 开始页、建项、拖放与导入 | “导入其他格式…”和“同时导入已有译文”用途分开。拖入多义文件时显示“文件符合多种格式，无法自动判断。”目标变化后要求核对再导入 | 工程组保存来源与应用结果。`test_start_center_guided_project.py`、`test_safe_drop_router.py`、`test_project_import_records.py` |
| 工程、版本、历史还原与工作台恢复 | 旧回调不接管新版本。工作台缺失时最多自动重试一次。回到原版本后还原点列表主动重读并按身份恢复选择。记录消失后禁用原动作 | 工程组区分还原、备份和保存。`test_project_open_guards.py`、`test_project_management_dialogs.py`、`test_v2_project_transfer.py` |
| 工作台改状态、清空译文、编辑与对话树 | 写入结果未明时显示“无法确认修改结果，请保留未提交的译文并核对当前词条。”。保留可复制草稿。记录字段读取失败时保留当前词条 | 诊断留存失败位置。`test_workbench_draft_focus.py`、`test_dialogue_editing_flow.py`、`test_record_fields_view.py` |
| 导出、写回及批量处理 | 首次点击自动核对。100 份合成插件中散布 15 个失败项，“重试失败的文件”仅重做 15 份。首次和重试的检查、替换尝试分别为 100 与 15，85 份成功文件未被重写。覆盖需要重新核对 | 导出组可追到原运行、来源、方案、备份及目标。`test_write_failed_subset.py`、`test_project_export_records.py` |
| FOMOD 构建和发布 | “检查文件”核对范围。检查失效或输出变化时停止提交，不沿用旧确认。文件已经产生而保存未确认时提示核查 | 导出组保留清单和发布结果。`test_fomod_execution_feedback.py`、`test_fomod_journey.py` |
| 词典、历史搜索和术语 | “无法读取词典”时提示检查目录与权限。搜索失败保留关键词和选择。关联后显示影响摘要，替换前核对原目标，拒绝或过期时不写入。同步单独确认 | 技术详情保留逐项原因。`test_dictionary_results.py`、`test_history_search_interactions.py`、`tests/ui/tools/terminology`、`tests/contracts/terminology_sync` |
| AI 翻译、校对、润色与结果合并 | “合并结果待核对”时停止自动重试，查看原工程。已确认写入但任务记录未保存时只补存记录。旧日志可离线找回 | 翻译组关联调用和通道日志。`test_ai_result_background.py`、`test_workflow_progress.py`、`test_proofread_log_recovery.py` |
| 助手检查、变更与切换会话 | 原对话显示进度和依据。网络中断显示“网络连接中断，检查未完成。”。允许安全重试时提供一次入口。修改未明时核对操作记录 | 助手组记录主调用、压缩、子任务和工具结果。`test_assistant_local_logs.py`、`test_operation_confirmation.py` |
| ParaTranz 项目、上传和下载 | 权限不足显示“当前账号没有操作权限，请联系项目管理员。”。登录过期可重新登录，远端提交未明时先核对 | 同步记录区分比较、命中、未改动、逐批提交与确认。`test_sync_diagnostics_logging.py`、`tests/contracts/paratranz` |
| ParaTranz 私信、讨论和回复 | 断线、超时或仅受理时提示“还不能确认”，保留草稿，提供只读核对。切换账号不继承，私信草稿限同窗口、同账号，退出应用后释放 | 不收录私信正文和异常回显。`test_paratranz_discussion_mail_pagination.py`、`test_paratranz_draft_focus.py` |
| 菜单、帮助、设置、主题、更新和退出 | 主题预览失败显示“当前主题”和实际明暗状态。设置保存失败保留编辑。安装失败、取消与关窗时清理超时分开处理，未保存时保持窗口可用 | 应用运行日志。`test_main_window_shell.py`、`test_help_and_about.py`、`test_ui_settings_dialog.py`、`test_update_download_flow.py`、`test_runtime_task_shutdown.py` |
| 帮助 → 打开日志文件夹 | 无需工程或账号，打开当前根目录。说明文件披露内容、空间和分享风险。失败时说明影响，不上传、不打包 | `test_logging_setup.py`、`test_local_logs.py`、`test_local_log_retention.py` |

### 普通界面与排障入口的区别

检索运行编号、Variant、重试工厂、预检、阻塞项、回执、未接入、请刷新、重新打开、枚举、诊断码和异常插值后，结合上游数据与实际控件复核。任务技术详情保留编号。文件名、FormID、EditorID、工程 ID、词条键和用户译文原样保留。搜索别名与隐藏计划摘要不作为普通正文统计。菜单注册完整性由正式装配检查，空路由器只用于测试。旧版模板和编号命令的说明以历史设计为限。

检查了按钮、气泡、辅助名称、帮助和默认复制内容。切换到另一个工程或版本后，确实需要用户重新选择目标的提示保留。未逐条人工穷举第三方响应、所有语言资源或历史记录组合。

## 日志可还原性和清理

1. 用 `read_events`、`read_requests` 仅从保留组读取调用，逐项对照实际交给 SDK 的业务参数，覆盖重复材料、修改后的消息、工具、重试、拒绝及中断。传输凭据、认证头和私信排除。日志仍会包含对话、游戏原文、译文、工具参数与路径，分享前需检查。翻译原始响应在对应通道的 `.log` 中，组内事件用于关联。
2. 超出 4,096 项或 64 MiB 估算队列上限时允许舍弃明细并报告不完整，避免等待队列拖住操作。流式业务回调实时交付，响应结束或中断后再整体处理跨片段的凭据回显。强制结束进程可能缺最后一次响应。磁盘满、目录冲突或日志写入失败不能改变业务结果。验证了第三方客户端调试输出和写盘失败时的控制台保护。
3. 在隔离目录用固定时钟、小配额和跨进程读写占用复查同名、链接越界、未知文件、说明文件冲突、活动任务、延迟写入及清理失败。删除会话成功后写入删除标记，扫描与重试在后台进行。清空聊天不触发删除。标记写不进去时当前进程会阻止写入并尝试补记，磁盘恢复之前须留意日志不完整提示。
4. 容量样本每组 50,000 条，分 500 批，每批 100 条。合成翻译组 19,465,343 字节，校对组 28,315,344 字节，合计 47,780,687 字节，约 45.6 MiB。默认设置均保留。把配额降到 1 KiB 后较早的翻译组被清理，最近完整校对组受保护。保留 14 天、5 GiB 初值，实际占用可以高于配额。未在真实用户目录执行清理试验。

## 界面和结构复核

- Qt 自动化核对焦点、Enter 与 Esc、加载和禁用、重复点击、取消、关窗与迟到回调。离屏图像分别复查了 396 像素宽聊天输入区、380 像素宽预设设置、590 × 430 导出结果、465 × 340 还原点窗口及 720 × 600 的私信和讨论。覆盖 100%、125% 或 150% 缩放、浅深主题及部分大字体情形，各页面取样不同。
- 实机项未执行，包括系统读屏、跨显示器 DPI、系统文件管理器实际打开、安装包生成及真实更新安装。双窗口配置冲突使用过期快照模拟。真实线上传输、账单与长期磁盘分布仍待复测。
- 以 500 行或主类 30 个方法为界复查职责。会话编排、图执行、请求与工具执行、引导建项、私信与讨论、设置、任务运行、术语窗口和消息列表等沿用原有协调职责。模型绑定、确认、证据、日志、送达核对、失败项重试与合并记录分别独立维护。现有 `conversation_orchestrator.py` 为 662 行，`graph_executor.py` 为 664 行。继续增加独立行为前需复查拆分。会话格式与帮助条目按数据声明维护。

## 命令和结果

按目录拆分执行，路径集合用下列 PowerShell 等价写法表示。每组使用独立的短临时目录。助手 Qt 组另按测试文件分段验证。各组有重叠，不累计为唯一用例数。

```powershell
$flags = @('-m', 'not llm and not integration and not slow', '-q', '--tb=short', '--disable-warnings')
$files = Get-ChildItem -LiteralPath 'tests/ui' -Filter 'test_*.py' -File | Sort-Object Name
$first = $files | Where-Object Name -LE 'test_start_center_primary_contrast.py' | ForEach-Object FullName
$last = $files | Where-Object Name -GT 'test_start_center_primary_contrast.py' | ForEach-Object FullName

uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_agents tests/application/assistant_context tests/smart_assistant @flags --basetemp=qa-tmp-pilot-26/finalcore
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant @flags
uv run --offline --no-sync --no-cache pytest tests/config tests/bootstrap tests/infra tests/paratranz/test_credentials_security.py tests/ui/test_settings_connection_feedback.py tests/ui/tools/test_llm_connection_controller.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_custom_profile_presenter.py tests/persistence/test_session_request_storage.py tests/persistence/test_assistant_attachment_cleanup.py tests/persistence/v2/test_session_catalog_recovery.py @flags --basetemp=qa-tmp-pilot-26/models2
uv run --offline --no-sync --no-cache pytest tests/config/test_storage_location.py tests/contracts/security tests/contracts/tasks tests/contracts/io tests/application/projects tests/contracts/projects tests/security tests/persistence/v2 tests/smart_assistant/test_graph_checkpoint_runtime.py @flags --basetemp=qa-tmp-pilot-26/io2
uv run --offline --no-sync --no-cache pytest tests/ui/characterization tests/ui/foundation tests/ui/guidance tests/ui/operations @first @flags --basetemp=qa-tmp-pilot-26/finalhead
uv run --offline --no-sync --no-cache pytest @last tests/ui/tools tests/ui/ux tests/ui/workbench --ignore=tests/ui/tools/smart_assistant tests/contracts/terminology_sync tests/application/terminology_sync tests/contracts/paratranz tests/application/translation/test_proofread_log_recovery.py tests/application/sessions tests/application/test_local_logs.py tests/application/test_local_log_retention.py @flags --basetemp=qa-tmp-pilot-26/finaltail
uv run --offline --no-sync --no-cache pytest tests/ui/test_logging_setup.py tests/application/test_local_logs.py tests/application/test_local_log_retention.py tests/smart_assistant/test_assistant_local_logs.py tests/ui/tools/test_workflow_logging_client.py tests/ui/tools/test_workflow_log_lifecycle.py tests/ui/tools/test_workflow_log_writer.py tests/application/translation/test_proofread_log_recovery.py tests/ui/test_project_export_records.py tests/ui/test_project_import_records.py tests/contracts/paratranz/test_sync_diagnostics_logging.py @flags --basetemp=qa-tmp-pilot-26/locallast
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_progress_disclosure.py tests/ui/tools/smart_assistant/test_request_session_scope.py tests/ui/tools/smart_assistant/test_operation_confirmation.py tests/ui/tools/smart_assistant/test_desktop_agent_journey.py tests/ui/test_settings_component_presentation.py tests/ui/test_runtime_task_shutdown.py tests/ui/test_record_fields_view.py tests/ui/test_main_window_shell.py tests/ui/operations/test_fomod_execution_feedback.py tests/ui/tools/test_ai_result_background.py tests/ui/test_project_management_dialogs.py tests/ui/test_project_management_integration.py tests/ui/test_v2_project_transfer.py @flags --basetemp=qa-tmp-pilot-26/extra4
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_project_paged_workbench.py tests/integration/gui/test_ui_foundation_startup.py tests/paratranz/test_openapi_070_contract.py tests/integration/bootstrap/test_terminology_sync_inputs.py @flags --basetemp=qa-tmp-pilot-26/remain1
uv run --offline --no-sync --no-cache python scripts/evaluate_assistant_requests.py --replay tests/fixtures/assistant_request_routing/synthetic_captures.json
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

| 分组 | 结果 |
|---|---|
| 助手核心 | 2,027 项通过 |
| 助手 Qt | 初次拆分覆盖 629 项，13 项按标记排除。加入生命周期回归后的完整单进程结果见下文 |
| 配置、启动、服务客户端与会话存储 | 684 项通过 |
| 工程、安全、文件操作与持久化 | 1,815 项通过，5 项跳过 |
| 桌面前组 | 2,444 项通过，1 项 Windows 符号链接用例跳过，1 项按标记排除 |
| 桌面后组及术语、同步与会话 | 2,365 项通过，15 项按标记排除，1,536 条警告未逐条归因 |
| 日志联验 | 130 项通过 |
| 确认、助手旅程、退出、工程还原和写入补测 | 151 项通过 |
| 离线装配与 ParaTranz 请求合同 | 81 项通过 |
| 路由回放 | 16 项合成记录通过，未做真实模型评估 |
| 静态检查 | Ruff 检查通过，3,353 个文件格式合规，`git diff --check` 通过 |

### 复测和适用边界

- 术语扩大回归一度出现连续五次翻页后少前进一页。用可控队列复现刷新覆盖未完成的翻页并修正，分页错误也只在原位提示一次。[后续复测记录](../changelogs/desktop-interaction-and-logging/story-01-to-11/2026-12-26-002-terminology-navigation.md)包含完整命令，聚焦 35 项、扩大 503 项均通过。
- 沙箱内临时工程硬链接或替换操作曾返回 Windows 拒绝访问，长路径也曾影响检查点持久化。相关测试改用获准的本地测试环境和较短的隔离目录。Windows 路径规则、符号链接能力等条件导致部分跳过。初次分组排除带 `llm`、`integration`、`slow` 标记的用例，后续全仓离线复测保留了慢测和集成测试。
- 联验发现旧测试宿主缺少新操作参数、断言仍期待旧版提示、无结果时误认合并成功以及删除会话时标记可能被并发检查。按实际失败原因修复宿主、更新用例、保护合并结果并串行写入删除标记。上表是不同阶段的分组结果。后续局部变更另行复测，FOMOD、布局和操作路由 104 项通过，历史还原与操作证据 89 项通过，合并及结果保护 77 项通过，术语界面 125 项通过。
- 初次混合运行和助手整组提前退出的问题已单独复查。另一次离屏组合曾出现 Windows 访问冲突，单独复验通过，没有足够证据将其归为同一故障。
- 失败项重试依赖本进程保留的安全输入，不能可靠重建的跨插件操作不提供该入口。历史任务缺少部分完成标记时不补推。结果未明、候选已变化或权限失效时禁止自动重放。

## 单进程与全仓复测

初次分组运行在附件或旧确认卡附近提前结束。原输出没有可定位的调用栈。后续找到测试窗口和焦点连接跨用例存活的问题，并用迟到回调复现了 PyQt 无栈退出。完整对照与影响范围见[助手 Qt 用例隔离与全仓离线复测](../changelogs/assistant-conversation-interaction/story-01-to-09/2026-12-26-002-qt-lifetime-and-offline-suite.md)。

- 用例清理时只处理新建、没有父对象的窗口。已有窗口和 Qt 自有对象不会被强制关闭。新增回归通过保留强引用验证隐藏窗口、子对象和等待删除的对象已经销毁，共享窗口保持可用。
- 临时注入实验中，访问已释放的控件曾使 Windows 进程以 `0xC0000409` 退出。安装只在助手测试目录生效的钩子后，同一故障和外层夹具清理异常均归到出错用例，保留 Python 堆栈，下一项照常执行。历史异常没有现场栈，无法断定是同一个回调。
- 使用临时只读探针检查整组离屏运行。新增生命周期回归前，630 项通过，12 项跳过，每条结束时顶层窗口与焦点监听均为零。以下正式复测不加载探针。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONFAULTHANDLER = '1'
$env:TRANSBRIDGE_RUN_INSTALLER_TESTS = '0'
$env:NO_PROXY = '127.0.0.1,localhost,::1'
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant -q -ra --durations=6 --basetemp=out/q26/wholeqt --tb=short
uv run --offline --no-sync --no-cache pytest tests -m "not llm" --deselect=tests/contracts/paratranz/test_terms_api_contract.py::test_live_terms_list_smoke_requires_explicit_dedicated_project -q -ra --durations=12 --basetemp=out/q26/ok --tb=short
$env:QT_QPA_PLATFORM = 'windows'
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_window_native_interaction.py -q -ra --basetemp=out/q26/win3 --tb=short
```


| Qt 生命周期修复阶段 | 结果 |
|---|---|
| 助手 Qt 整组，单进程离屏 | 631 项通过，12 项跳过，156.36 秒，退出码 0 |
| 助手窗口原生 HWND，单独进程 | 离屏跳过的 12 项全部通过，退出码 0 |
| 全仓离线，单进程 | 收集 14,636 项，排除 1 项真实 ParaTranz 账户冒烟。14,610 项通过，0 项失败，25 项跳过，1,301.63 秒，退出码 0 |
| 静态检查 | Ruff 检查和格式检查通过，3,355 个文件格式合规，`git diff --check` 通过 |

全仓保留了慢测和可离线运行的集成测试。25 项跳过中，12 项需要 Windows 原生窗口，8 项受 Windows 路径规则或符号链接权限限制，3 项需要主动启用真实安装器，2 项缺少本地 EET 语料。这一阶段共 18,218 条警告，其中 16,613 条来自 `test_ai_task_async_apply.py` 中直接修改翻译条目的弃用提示。另有旧键在多个来源中重复的运行时提示。后续处理见[弃用警告与主题切换性能复测](../changelogs/maintenance/regression-suite/2026-12-26-001-deprecation-and-theme-performance.md)。

### 首轮与复测范围

- 首轮单进程在 1,930.03 秒内正常完成，14,593 项通过，14 项失败，25 项跳过，1 项排除。首轮期间新增的 3 项测试由最终复跑覆盖。修复期间提前启动的一次复跑在 2% 时主动停止，未计入验证。
- 首轮失败中，窗口打开 P95 为 1.284 秒，当轮限值为 1.172 秒。原阈值下独立重跑通过，耗时 275.23 秒。单独复跑时主题切换和心跳延迟的 P95 分别为 579.1 和 583.4 毫秒，超过 250 和 200 毫秒的建议值。最终全仓复跑中该性能组 8 项全部通过。日志测试与异步筛选联跑从 15 项通过、1 项失败变为连续两次 16 项通过。其余功能和断言的修复见[增量记录](../changelogs/assistant-conversation-interaction/story-01-to-09/2026-12-26-002-qt-lifetime-and-offline-suite.md)。
- 词典界面另在默认沙箱环境下出现过一次剪贴板读回空串，同文件显式离屏运行 5 项均通过。默认环境没有记录实际加载的 Qt 平台插件，不能据此认定系统剪贴板的行为。真实模型和外部 ParaTranz 项目未调用，未运行安装器升级流程。

## 弃用警告与主题切换性能复测

在原离线范围上增加 `-W error::DeprecationWarning -W error::PendingDeprecationWarning`。专门检验旧入口的用例使用 `pytest.warns` 核对预期警告，没有全局屏蔽。第一次严格全仓运行 14,644 项通过、3 项失败、25 项跳过、1 项排除。随后修复了窄窗口账户按钮尺寸、主题检查中的字段名误判和批量标记测试的命令替身。第二次严格运行新增 7 项回归，14,653 项通过，1 项在恢复空会话时失败。重复 14 轮并发测试，捕获 3 次 Windows 会话文件替换被拒绝。去除空历史的多余写入，并对瞬时访问冲突做有限重试。相同 14 轮共 182 项全部通过，第三次严格运行新增 8 项会话与持久化回归，14,661 项通过，仅窗口打开 P95 超限。随后优化动作规则控件复用，新增 1 项界面回归和 2 项采样验证。第四轮有 14,664 项通过，只有 2 万条术语收尾的进度缓冲上限检查失败。任务级请求状态改为独立合并后，原压力测试连续十次通过，另补两项交付顺序与容量回归。

| 最终验证 | 结果 |
|---|---|
| 单进程离线全仓 | 收集 14,693 项，14,667 项通过，0 项失败，25 项跳过，1 项排除。pytest 未报告警告，用时 1,215.94 秒，退出码 0 |
| Windows 原生助手窗口 | 离屏跳过的 12 项全部通过，1.74 秒，退出码 0 |
| 离屏性能，48 行窗口树 | 20 次切换 P95 为 66.1 毫秒，心跳间隔 P95 为 65.8 毫秒，原 250 和 200 毫秒上限恢复为硬检查 |
| 窗口打开和关闭 | 固定 3 组共 60 对样本，打开 P95 为 534.4 毫秒，基线 528.5 毫秒，上限 554.9 毫秒。关闭后主题订阅数为零 |
| 静态检查 | Ruff 检查和格式检查通过，3,361 个文件格式合规，`git diff --check` 通过 |

慢测、离线集成、排除项和跳过条件与上一阶段相同。独立复验和第三次全仓都出现过窗口打开超限，已追踪构造、显示与重复初始化开销。明细、对照数据、验证命令和兼容注意事项见[本轮增量](../changelogs/maintenance/regression-suite/2026-12-26-001-deprecation-and-theme-performance.md)。性能数值来自离屏测量，尚未做原生可见窗口的完整性能验收。
