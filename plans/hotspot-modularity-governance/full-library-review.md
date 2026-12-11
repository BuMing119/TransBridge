# 全库职责复核清单

2026-12-11 · [S14–S19](plan.md#s14s19-全库职责治理) · 基线 `49839982`。下列模块相对 `src/transbridge/`，省略 `.py`。变为包的模块保留同名导入。

111 个重点入口和 276 个多行为类文件重叠 39 个，去重后共 348 个。多行为类指至少两个顶层类存在具体方法，排除仅构造、属性、协议、枚举等常见情况。数值用于发现候选，最终看独立调用方、状态归属和失败时能否单独验证。以下记录每个基线入口的判断，配套调用方改动不另算一项。

## S14 状态归属 · 27 项

- 术语窗口负责冲突定位、草稿动作和写入入口，调用方不再穿透到宿主的私有成员。 `ui/tools/terminology/conflict_review_controller`、`ui/tools/terminology/workflow_controller`、`ui/tools/terminology/export_controller`、`ui/tools/terminology/extraction_cache_actions`、`ui/tools/terminology/workbench_window`。
- 助手会话和预览以作用域、导航、快照和有效性检查协作，关闭仍由窗口负责。 `ui/tools/smart_assistant/session_workspace`、`ui/tools/smart_assistant/panel_sessions`、`ui/tools/smart_assistant/confirmation_preview_binding`、`ui/tools/smart_assistant/source_input_binding`、`ui/tools/smart_assistant/chat_widget`。
- 请求优先级交给 request_priority 持有，旧轮次不可清除新请求。 `ui/tools/smart_assistant/request_binding`、`ui/tools/smart_assistant/request_control_binding`、`ui/tools/smart_assistant/request_confirmation_binding`、`ui/tools/smart_assistant/request_management_binding`、`ui/tools/smart_assistant/request_turn_selection`。
- AI 启动按实例释放，工作线程通过显式进度、完成与退出回调连接。 `ui/tools/ai_translator/task_launch`、`ui/tools/ai_translator/task_worker_binding`。
- 词典视图管理搜索和结果控件，调用方通过查词入口访问。 `ui/tools/dictionary_lookup`。
- 术语事务和读操作统一使用 session 与 transaction，保持同一连接、锁、损坏降级和回滚。 `persistence/terminology/draft_transactions`、`persistence/terminology/conflict_reads`、`persistence/terminology/inbound_review`、`persistence/terminology/repository`、`persistence/terminology/sync_state`。
- 助手复用应用层导入目标、来源及同步结果映射，视图安装和显示留在桌面入口。 `smart_assistant/tools/_source_import`、`smart_assistant/conversation_orchestrator`、`smart_assistant/tools/tool_terminology_sync`。
- 组件入口只导出，样式、标签、按钮、状态与表面各自实现。 `ui/foundation/components/__init__`。

## S15 提示模板 · 4 项

`ai_translator/post_processor/llm_refiner`、`ai_translator/post_processor/quality_gate`、`ai_translator/post_processor/llm_arbiter`、`ai_translator/post_processor/polisher` 共用 `prompt_contract` 的校验与回退。各阶段保留所需变量、默认文本与诊断。新增模板用有效、缺参、非法占位与降级四类用例复核。

## S16 业务包 · 23 项

- `application/tasks/backends`。线程、有限线程池和回调后端各自实现启动、等待与关闭。保留 TaskBackend 和原导入，复用取消、超时测试。
- `application/tasks/history`。历史记录、内存存储、文件存储和事件订阅分开。两种存储验证相同的可见性、排序和写入约束。
- `application/translation/candidate_checkpoint`。候选快照、内存与文件实现分开。保留修订检查、追加日志与旧文件恢复。
- `application/translation/postprocess_checkpoint`。进度模型和两个存储实现分开。共享恢复用例，保留原子落盘和阶段推进。
- `application/terminology/runtime`。运行租约、心跳、工作负载注册、提交守卫和入口各自维护。把提交许可与失效判定留在原路径。
- `application/translation/postprocess_stages`。HTTP、模型客户端适配器与检查、模型阶段分开。契约和装配保留原入口，分别验证错误及批次接纳。
- `application/io/xml_adapters`。EET 与 XT 两种格式各有探测、解析和写回。共用模板与定位，按格式做往返测试。
- `infra/embedding_client`。本地模型加载与远程请求生命周期不同。接口和工厂继续公开，分开验证不可用降级及索引身份。
- `parser/strings_file`。单表解码、插件多表查询、单表编码和插件写盘各有消费者。保留原路径，验证三种表的字节往返。
- `persistence/v2/lifecycle_transactions`。工程与会话各有暂存、提交和回滚。按事务对象分开，共享文件系统契约。
- `fomod/stages`。九个阶段各有 execute。按独立阶段组织，默认顺序留在装配入口，覆盖跳过、取消和发布。
- `fileops/archive`。检查归档与解包是不同操作。共用条目安全规则，分别验证检查、解包和取消。
- `ui/shell/window_lifecycle`。自动保存定时与关闭恢复是两个生命周期。拆出 AutoSaveManager，验证退出时停止与保存回执。
- `ui/shell/file_desk_controller`。快照加载器拥有独立后台周期。拆出加载器，控制器决定应用结果或丢弃迟到快照。
- `ui/dialogue/models`。主题树、对话表和字段表是不同模型。保留原入口，分别验证行列与选择映射。
- `ui/project_management_dialogs`。版本管理、快照历史和属性编辑分文件，共享专属对话框基类。核对关闭及命令回执。
- `ui/shell/task_center`。任务中心面板与控制器独立维护。分离显示和订阅，核对重复打开与销毁。
- `bootstrap/terminology_workloads`。报告、变更记录和历史比对有独立执行器。装配和原有命令入口保留，分别验证参数与产物。
- `application/terminology/benchmark_gates`。基准包读取、证据评估和写出可以独立验收。先隔离读写，让评估只接收数据。
- `smart_assistant/tools/types`。工具结果序列化和执行上下文提交约束不同。原路径继续导出，分别测试结果格式与提交许可。
- `config/paratranz_credentials`。环境变量、不可用和 Windows 存储可独立替换。保留选择策略，验证缺失凭据与后端不可用。
- `application/projections/adapters`。工程和会话发布器分开维护，公共事件契约不变。分别验证版本和事件顺序。
- `ui/paratranz/project_dialogs`。新建与编辑有独立输入与提交路径。共享字段校验，分开验证提交参数。

## S17 流程提取 · 21 项

- `application/projects/lifecycle`。切换准备、活动编辑校验和目标上下文分别交给 transition_preparation、active_edit_rules、target_context。生命周期服务以同一把锁发布代际、存储令牌、租约与保存结果。新增事务类型时复核。
- `ui/workbench/step2`。右键菜单交给 entry_menu，筛选条和重置交给 filters_view、translation_reset。编辑、焦点、迟到页和关闭仍由同一预览控件协调。出现独立页源或子面板时复核。
- `ui/workbench/translation_table`。表头动作由 translation_table_header 产生。视图继续维护行源、选区和滚动锚点，新增渲染策略时复核。
- `ai_translator/translator/auto_translator`。run_inputs 选出可提交候选和送审输入。客户端准备、审阅交接、保存生成术语分步执行，预算、暂停和取消继续限定在一次运行。
- `ai_translator/post_processor/post_processor`。review_inputs 拆分裁决与润色输入，decision_writeback 汇总最终结果。保留预览不写入、失败不覆盖。
- `ai_translator/existing_term_extractor`。existing_term_inputs 规范化候选，提取器继续合并已接纳结果并处理失败批次。
- `application/fomod/publish`。manifest 构建清单，发布器保留暂存、目标冲突复检、替换与补偿。
- `application/io/migration_import`。migration_json 与 migration_entry 分别负责解码和目标映射，共享导入拒绝条件。
- `application/projects/source_registry`。source_registrations 定义登记、关系和快照，legacy_source_registry 迁移旧来源。
- `application/terminology/input_capture`。build_input_snapshot 集中定义冻结输入与租约，捕获入口负责读取和失效检查。
- `application/terminology_sync/inbound`。inbound_actions 独立计算入站处置，保留变更集顺序和提交边界。
- `parser/plugin/plugin_with_context`。record_context 处理记录上下文，遍历器保留解析次序、诊断和未解析字符串报告。
- `quality/evidence`。evidence_capture 采集证据，evidence_manifest 校验清单，入口统一退出码。
- `smart_assistant/tool_execution_handler`。tool_confirmation 判定授权、拒绝及有效期，执行器继续控制重试和中断。
- `smart_assistant/tools/tool_paratranz`。paratranz_tool_specs 独立维护声明，执行路径保留工程切换确认。
- `smart_assistant/tools/tool_translator`。translator_tool_specs 独立维护工具声明，启动与结果提交仍经既有命令。
- `ui/coordinators/parse_coordinator`。单次与批量解析复用插件解析及发布步骤，协调器负责队列推进与取消。
- `ui/paratranz/string_detail_dialog`。string_update 构造保存请求，窗口保留编辑状态和迟到回调校验。
- `ui/paratranz/strings_tab`。string_file_filter 分离文件筛选，分页仍维护当前选择与重置顺序。
- `ui/settings_dialog`。theme_draft 保存草稿值、差异与主题选项，窗口负责预览和提交。
- `ui/tools/ai_translator/task_term_closure`。term_review_merge 合并术语审阅，关闭步骤保留来源次序和快照更新。

## 初判保留 34 项与静态豁免 2 项

其中 `operation_write` 在 S18 改判。其余 33 项保留核心职责，必要的调用方和接线调整随 S14 实施。

- `ui/context`。已登记兼容门面。先迁移窗口到所需操作，最后一个旧调用者迁完再收缩公开面，避免双写。
- `ai_translator/term_database`。同一次查询共享作用域和缓存快照。引入第二套查询策略时再分离策略。
- `ai_translator/term_vector_index`。检索、增量更新和索引身份共同维护。引入新索引后端时按后端分离。
- `application/io/operation_write`。改为同名包。预检与写入必须共享冻结输入，但可独立验证磁盘检查和执行失败，故分离实现并共用 write_input。
- `application/projects/gui_facade`。保留现有命令委托。若出现第二套来源或版本校验，把规则收回所属服务。
- `application/sessions/lifecycle`。准备和切换一起维护当前会话。出现新持久化方式时分离写入实现。
- `application/tasks/runtime`。任务转换、终态和确认共享锁。新增调度策略放入后端，避免拆散状态发布。
- `application/terminology/in_memory`。内存仓储保持与 SQLite 相同契约。新增读取能力时按消费者缩小接口。
- `application/terminology_sync/executor`。执行结果和基线需统一提交。远端结果不明仍经核对流程处理。
- `converter/translation_entry_collection`。条目、索引、冲突和修订共同提交。新增格式继续放到独立编解码器。
- `fomod/pipeline`。保留编排与旧接口桥接，新增阶段放入 stages。兼容入口退役后复查。
- `fomod/xml_fidelity`。定位、补丁和保真校验共用原文快照。出现第二种 XML 方言再分离实现。
- `persistence/terminology/profiles`。方案草稿、发布和选择共享修订约束。新查询模型可独立落地。
- `persistence/terminology/schema`。初始化和结构验证共用 DDL。新增独立迁移版本时按序列拆。
- `persistence/v2/project_save_journal`。写前镜像、提交和补偿是一套协议。新增日志版本或介质时拆编码。
- `persistence/v2/schema`。结构及语义校验有统一入口。新实体校验放到相应类型。
- `smart_assistant/graph_executor`。节点执行、审批、暂停与恢复共用调度状态。新审批策略单独测试。
- `smart_assistant/request_execution`。保留准入、派发租约和任务绑定的单一所有者。新增并行策略时复核。
- `smart_assistant/tools/task_manager`。结果和订阅快照在同一临界区捕获。新增监听策略交既有监听组件。
- `translation_memory/library`。词典版本和记录保存共享一致性。新存储介质时再分离后端。
- `ui/dialogue/controller`。显示、导航与应用当前编辑相互约束。新增独立提交策略时再提取。
- `ui/dialogue/view`。专属控件与可见状态共同更新。新业务判断放控制器。
- `ui/foundation/theme_validation`。统一校验一个主题契约。新主题格式时分离格式解析。
- `ui/main_window`。窗口装配与存续期协调留在入口。业务流程继续交专属组件。
- `ui/settings/dictionary_page`。页面负责表单和读取结果。新增库读取方式时放工作器。
- `ui/shell/file_desk_view`。保留同一快照的展示。新增卡片独立拥有交互后再拆。
- `ui/shell/intent_composition`。意图注册是装配职责。新增命令的执行规则放到对应业务入口。
- `ui/tools/ai_translator/task_run`。保留一次运行的生命期。通过绑定传入事件，避免外部调用其私有方法。
- `ui/tools/ai_translator/task_session`。会话编辑、保存与应用共享同一份结果。新增导出策略单独实现。
- `ui/tools/smart_assistant/message_list_view`。消息、历史与附件共用视口。独立加载策略出现时再拆。
- `ui/tools/terminology/presenter`。已有专属编辑和任务组件。出现第二个会话或独立任务生命周期时复核。
- `ui/workbench/project_paging`。作用域、驻留页与异步结果接纳共用代际。新缓存策略单独实现。
- `ui/workbench/step1`。已登记兼容入口。解析队列已有所有者，共用表单接管后再缩减。
- `ui/workbench/widget`。负责工作台装配与标签页存续期。新工具放到各自模块。
- `parser/eet_number_unicode`。生成的 Unicode 区间表，修改生成来源。
- `ui/shell/context_help_topics`。静态帮助条目，随帮助内容维护。

## S18 多行为类复核 · 276 项

其中 39 项也在前面的重点清单中。S16 的 23 项与本轮新增的 16 项共组成 39 个同名包。每个实现直接引用具体子模块，原入口显式导出。新增包如下。

- `application/history_search/service` → `query`、`refresh`。
- `application/io/operation_write` → `plan`、`preflight`、`publication_result`、`workload`、`write_input`。
- `application/io/plugin_transfer` → `preflight`、`workload`。
- `application/tasks/actions` → `contracts`、`navigation`、`recovery`、`task_center`。
- `application/terminology/incremental` → `builder`、`keys`、`planner`。
- `application/translation/postprocess_report` → `artifacts`、`contract`、`csv_renderer`、`excel_renderer`、`json_renderer`、`render`、`spreadsheet`。
- `bootstrap/history_search` → `composition`、`dictionary`、`project_variant`、`source_scope`、`terminology`。
- `infra/llm_reasoning` → `capability`、`manager`、`scoped_client`、`store`。
- `infra/llm_reasoning_protocols` → `anthropic`、`openai`、`probe_response`。
- `ui/foundation/adapters` → `colors`、`domain_brushes`、`rich_text`、`subscription`、`theme_view`。
- `ui/paratranz/string_dialogs` → `batch_stage`、`create_string`、`sync_translation`。
- `ui/paratranz/term_dialogs` → `form`、`history`。
- `ui/tools/ai_translator/config_view` → `autosave`、`translator_view`、`window_config`。
- `ui/tools/smart_assistant/session_binding` → `conversation`、`session`。
- `ui/tools/smart_assistant/tool_card` → `batch`、`single`。
- `ui/tools/terminology/object_views` → `terms_view`、`versions_view`。

### 其余 222 个基线文件

下列分组排除重点清单和上述新增包。每组说明共同保留原因和下次重审条件。代码已随调用接口调整的文件亦在原组，未强制每个辅助类型独占文件。

- **翻译计划与术语视图（5）**。计划、索引和缓存视图须与本次输入一致。有效术语开关是同一适配器内的准入选项，出现单独部署的查询策略时拆。 `ai_translator/batch_planner`、`ai_translator/project_terminology_adapter`、`ai_translator/project_terminology_runtime`、`ai_translator/shared_term_snapshot`、`ai_translator/term_lookup_cache`。
- **请求、作业与格式契约（9）**。状态值、批次及校验描述同一消息或请求。若增加新的持久化或派发行为，交给外部实现。 `application/assistant_context/models`、`application/assistant_requests/models`、`application/assistant_requests/routing`、`application/assistant_requests/scheduler`、`application/assistant_requests/transcript`、`application/capabilities`、`application/contracts/jobs`、`application/contracts/operation`、`application/fomod/models`。
- **FOMOD 任务执行（2）**。运行守卫和提交守卫随同一任务注册、取消和收尾。若出现第二种任务运行时，按接入方式分开。 `application/fomod/pipeline`、`application/fomod/runtime`。
- **导入、发布与投影（10）**。同批次的输入、变更集和订阅令牌必须配对。立即提交与受保护提交沿用同一极小契约。独立格式或发布协议各自分离。 `application/io/contracts`、`application/io/identity`、`application/io/import_adapters`、`application/io/json_export`、`application/io/mutation`、`application/io/publish/guards`、`application/io/publish/validators`、`application/ports/paratranz`、`application/projections/models`、`application/projections/store`。
- **工程与同步身份（8）**。工程、目标解析、原文索引与来源快照各自保持身份一致。新增远端类型或独立索引生命周期时分离实现。 `application/projects/models`、`application/projects/provisioning_models`、`application/projects/recent_catalog`、`application/projects/remote_binding`、`application/sessions/models`、`application/sync/artifact`、`application/sync/candidate_matching`、`application/sync/models`。
- **任务事件及恢复（5）**。订阅过滤、终态与关闭的配对状态按各自阶段持有。新增恢复存储或外部调度器时复核。 `application/tasks/activity`、`application/tasks/entrypoints`、`application/tasks/events`、`application/tasks/recovery`、`application/tasks/shutdown`。
- **术语、方案与同步（20）**。值对象与校验共享版本和作用域，报表工厂、工作表写入器只服务各自快照。新格式或独立发布链路另建实现。 `application/terminology/browse_queries`、`application/terminology/build`、`application/terminology/conflicts`、`application/terminology/corpus`、`application/terminology/drafts`、`application/terminology/effective`、`application/terminology/extraction`、`application/terminology/feature_gates`、`application/terminology/reducer`、`application/terminology/renderers/quality_excel`、`application/terminology/report_models`、`application/terminology/reports`、`application/terminology/term_facts`、`application/terminology/workloads`、`application/terminology_profiles/browse_queries`、`application/terminology_profiles/entry_projection`、`application/terminology_profiles/importing`、`application/terminology_profiles/projection`、`application/terminology_profiles/write_projection`、`application/terminology_sync/plan_models`。
- **翻译调度和恢复（12）**。预算与租约一起释放，快照和条目共享版本，计划器按同一次调度生成上下文。新增预算池、调度策略或恢复协议时复核。 `application/translation/ai_request_budget`、`application/translation/batch_execution`、`application/translation/candidate_checkpoint_store`、`application/translation/custom_workflow_profile`、`application/translation/legacy_bridge`、`application/translation/planning`、`application/translation/postprocess_snapshot`、`application/translation/proofread_checkpoint`、`application/translation/terminology_run_snapshot`、`application/translation/workload_models`、`application/upload_policy`、`application/workbench_labels`。
- **装配层（8）**。同一生产装配点提供小型端口实现，依赖由入口一次绑定。若适配器被第二个入口独立复用或开始承载业务规则，迁出装配。 `bootstrap/adapters`、`bootstrap/runtime`、`bootstrap/terminology`、`bootstrap/terminology_extraction`、`bootstrap/terminology_publication`、`bootstrap/terminology_review`、`bootstrap/terminology_storage`、`bootstrap/terminology_sync_inputs`。
- **配置、文件与格式（5）**。规则随相同配置快照或原文保真契约变化。出现新配置介质、文件格式或独立阶段时分开。 `config/dictionary_preferences`、`config/repository`、`config/text_encoding`、`fileops/filter_rules`、`fomod/plugin_publishing`。
- **模型服务与远端传输（11）**。请求、响应、渲染块和进度对象依附各自协议。新增可独立替换的后端或渲染器时按实现分开。 `infra/llm_tool_calling`、`infra/llm_usage`、`infra/markdown_renderer`、`infra/project_terminology_llm`、`paratranz/download_progress`、`paratranz/file_publication`、`paratranz/file_transport`、`paratranz/paratranz_client`、`paratranz/project_catalog`、`paratranz/project_upload`、`paratranz/workflow/artifact`。
- **解析和编解码（6）**。记录、编码上下文和游标一起维护字节往返。新增独立格式方言时单独实现。 `parser/eet_binary_codec`、`parser/eet_parser`、`parser/plugin/binary_io`、`parser/xt/sst_codec`、`parser/xt/sst_parser`、`parser/xt/xt_parser`。
- **存储事务与快照（11）**。连接与游标共用锁，工作单元和工厂共用提交协议，快照与指纹共用版本。新增独立存储或事务模式时复核。 `persistence/prepared_project_read`、`persistence/project_lifecycle_uow`、`persistence/project_store/catalog`、`persistence/project_store/records`、`persistence/session_lifecycle`、`persistence/source_artifact_store`、`persistence/terminology/connection_lifecycle`、`persistence/terminology/publish`、`persistence/terminology/queries`、`persistence/v2/filesystem`、`persistence/v2/variant/snapshot`。
- **助手和词典匹配（6）**。执行上下文、工具注册、结果和检索索引分别依附自己的会话或快照。新执行策略或独立索引后端可拆。 `smart_assistant/context_budget`、`smart_assistant/context_summary`、`smart_assistant/observability/models`、`smart_assistant/tool_registry`、`smart_assistant/tools/_export_artifact`、`translation_memory/library_matching`。
- **界面基础、对话和操作（18）**。控件、专用模型和绑定随同一视图更新和销毁。若出现第二个宿主或独立业务状态，按消费者抽取。 `ui/coordinators/open_file_coordinator`、`ui/dialogue/entry_text_fields`、`ui/dialogue/index_delivery`、`ui/dialogue/quest_picker`、`ui/drop_router`、`ui/entry_projection`、`ui/foundation/components/status_feedback`、`ui/foundation/components/text_comparison`、`ui/foundation/locale_service`、`ui/foundation/model`、`ui/guidance/qt`、`ui/operations/facade`、`ui/operations/runtime_adapter`、`ui/operations/scheme_comparison_dialog`、`ui/operations/sync_review_detail`、`ui/operations/sync_review_model`、`ui/operations/upload_policy_editor`、`ui/operations/write_window_layout`。
- **远端项目、分页和订阅（11）**。页码、选择、回调和订阅生命周期必须同步。出现独立页源、异步会话或第二种订阅协议时复核。 `ui/paratranz/_ui_primitives`、`ui/paratranz/contribution_tab`、`ui/paratranz/history_pager`、`ui/paratranz/issues_tab`、`ui/paratranz/widget`、`ui/presentation/subscriptions`、`ui/presentation/task_projection`、`ui/project_recovery`、`ui/project_view_binding`、`ui/projection_consistency`、`ui/settings/storage_restart`。
- **窗口与导航（16）**。页面专用控件和模型随宿主销毁。跨面板复用、异步业务或独立保存策略进入专属组件。 `ui/shell/command_palette`、`ui/shell/context_help`、`ui/shell/dictionary_settings`、`ui/shell/file_desk_widgets`、`ui/shell/navigation_button`、`ui/shell/navigation_rail`、`ui/shell/project_creation_form`、`ui/shell/project_open_choice_dialog`、`ui/shell/saved_dictionary`、`ui/shell/start_center_directory`、`ui/shell/start_center_projects`、`ui/shell/start_creation_panel`、`ui/shell/status_presenter`、`ui/shell/update_dialog`、`ui/source_input_batch_dialog`、`ui/source_supplement_dialog`。
- **翻译、词典和历史工具（20）**。同一任务的输入、恢复和选择各由所属页面或动作管理。第二种工具流程独立变动时按任务拆。 `ui/tools/ai_translator/_rule_editor_widget`、`ui/tools/ai_translator/embedding_model_controller`、`ui/tools/ai_translator/embedding_model_dialog`、`ui/tools/ai_translator/project_terminology_controller`、`ui/tools/ai_translator/quick_run_presenter`、`ui/tools/ai_translator/result_actions`、`ui/tools/ai_translator/scope_presenter`、`ui/tools/ai_translator/task_activity_panel`、`ui/tools/ai_translator/task_empty_recovery`、`ui/tools/ai_translator/task_merge_dialog`、`ui/tools/ai_translator/task_recovery_persistence`、`ui/tools/ai_translator/task_recovery_prompt`、`ui/tools/ai_translator/task_result_dialog`、`ui/tools/ai_translator/task_scope`、`ui/tools/ai_translator/task_session_preparation`、`ui/tools/ai_translator/task_source_selection`、`ui/tools/ai_translator/task_source_table`、`ui/tools/dictionary_results`、`ui/tools/fomod/fomod_panel`、`ui/tools/history_search/presentation`。
- **助手工具界面（12）**。消息、确认、时间线和会话行各自维护其视图代次。若产生脱离当前视图的独立任务或呈现方式，再分离。 `ui/tools/smart_assistant/change_preview_view`、`ui/tools/smart_assistant/confirmation_view`、`ui/tools/smart_assistant/input_view`、`ui/tools/smart_assistant/message_bubble`、`ui/tools/smart_assistant/panel_header`、`ui/tools/smart_assistant/request_progress_view`、`ui/tools/smart_assistant/request_timeline_view`、`ui/tools/smart_assistant/result_review`、`ui/tools/smart_assistant/session_row`、`ui/tools/smart_assistant/skill_launcher`、`ui/tools/smart_assistant/task_binding`、`ui/tools/smart_assistant/task_monitor`。
- **术语工具界面（16）**。查询页与它的异步回调共享请求代次，预览值和表格共享行身份。新增查询源、写入途径或独立视图时复核。 `ui/tools/terminology/async_actions`、`ui/tools/terminology/async_row_filter`、`ui/tools/terminology/build_view`、`ui/tools/terminology/change_review_dialog`、`ui/tools/terminology/conflict_review_dialog`、`ui/tools/terminology/conflicts_view`、`ui/tools/terminology/inbound_review`、`ui/tools/terminology/operation_notice`、`ui/tools/terminology/paged_dispatch`、`ui/tools/terminology/source_browser`、`ui/tools/terminology/sync_dispatch`、`ui/tools/terminology/sync_projection`、`ui/tools/terminology/term_browsing`、`ui/tools/terminology/workflow_bar`、`ui/tools/terminology_profiles/import_preview_model`、`ui/tools/terminology_profiles/source_import_controller`。
- **工作台与后台请求（11）**。工作线程、取消对象、呈现模型由对应动作或面板成对回收。新增独立工作队列或可复用控件时分离。 `ui/workbench/cards/write_card`、`ui/workbench/dialogue_reading_order`、`ui/workbench/profile_refresh`、`ui/workbench/remote_target_view`、`ui/workbench/save_presenter`、`ui/workbench/selection_actions_bar`、`ui/workbench/stage_row_paint`、`ui/workbench/terminology_alignment_worker`、`ui/workbench/terminology_preview`、`ui/workbench/workflow_actions_view`、`ui/workers`。

### 迁移后复查

基线 276 项中 46 个原路径退出候选，230 个仍符合扫描条件。以下 5 个新路径进入候选，共 235 个。它们没有第二套独立执行流程。

- `application/io/plugin_transfer/workload.py`。执行对象与其私有单次运行上下文共享取消和提交边界。第二种执行策略出现时复核。
- `application/projects/source_registrations.py`。登记、关联与注册表快照共享来源身份。出现独立持久化格式时复核。
- `application/terminology/build_input_snapshot.py`。来源、租约与冻结基线共同构成一次构建输入。第二种租约策略出现时复核。
- `application/translation/postprocess_checkpoint/checkpoint.py`。条目、检查点与端口共用版本及恢复约束。新存储实现留在独立模块。
- `infra/llm_reasoning/capability.py`。能力键、状态与补丁是一个协议的值对象。新增协议在独立实现中处理。

新增或越过复核线的路径另有 `bootstrap/terminology_workloads/commands`、`ui/project_rows` 和 `ui/tools/terminology/paged_models`。依次保留生产命令委托、读取令牌和分页状态。若新增命令规则、另一种来源或另一种分页协议，先把相应实现放到专属模块。
