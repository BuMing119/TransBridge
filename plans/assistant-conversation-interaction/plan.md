# 智能助手首发实施计划 · 对话简化与共享模型预设

**状态**　2026-12-25 产品范围已确认，实施计划为草稿。2026-12-26 S01～S08 已接入桌面开发版，S09 完成离线场景验证。真实模型和实机发布检查未完成。见[本轮增量](../../docs/changelogs/assistant-conversation-interaction/story-01-to-09/2026-12-26-001-conversation-and-models.md)和[联验报告](../../docs/test-reports/desktop-assistant-and-local-logs-2026-12-26.md)。

| 任务 | 开发版结果和限制 |
|---|---|
| S01 | 会话统一使用 schema 7，归档使用 v2。旧会话保留原位，不迁移。工程、版本和图检查点另行管理 |
| S02 | 删除跨工程分享与模板角色。图执行和恢复仍使用 `ActionNode.agent` 与 `StepResult.agent_instance_id`，清理须等图格式迁移 |
| S03 | 读取和已授权检查免确认，修改保留确认。计划进度、错误和重试按操作显示 |
| S04 | 通过真实用户原文、目标、版本和消费状态核对操作。保留内部 `resume_agent`，直至普通委派能在一次事务内验证前次证据、单次授权、执行关联和费用归属。过期或未确认的控制不自动重发 |
| S05 | 在原对话查看进度，任务中心按项操作。后续修改只采用授权交集内的建议，确认前复验，可撤销 |
| S06 | 设置支持服务账户、模型预设、默认值和子任务许可。保留单模型入口 |
| S07 | 输入与选择一起保存。A/B/A 排队、已建批次恢复、原任务重试已用模拟服务验证。跨账户无法安全定位时需澄清 |
| S08 | 本轮选择键在本地解析。按用户原话核对显式指定，每次发送前复验配置及权限。未覆盖的自然语言可能要求用户澄清 |
| S09 | 真实 Qt 面板配合模拟服务验证选模、分工、单项超时、拒绝、手工改译、确认和撤销。真实模型选择质量、联网费用对照和物理显示器仍待验证 |

**需求与架构**　[FR7.18 对话检查与修改](../../docs/requirements.md#fr7-18)和 [FR7.19 共享模型预设](../../docs/requirements.md#fr7-19)规定用户可见行为。[ADR-057](../../docs/adr/057-assistant-agent-delegation.md)规定委派与恢复边界，[ADR-058](../../docs/adr/058-assistant-conversation-interaction.md)提出交互和选模方案。

## 目标与现状

译者在原会话中提出检查要求、补充语境、查看建议并决定哪些修改可以提交。主助手按任务选择获准的模型，用户也可以明确指定。查看依据、切换模型和恢复会话均不启动额外检查。

实施前的基线 `b37a5d19` 支持并行检查和确认修改，当时采用独立进度窗口、编号指令、本地模板和单服务别名。[当前桌面说明](../../docs/dev/assistant-agent-templates.md)介绍会话和模型预设。[动态委派计划](../assistant-agent-delegation/plan.md)的 S01～S18 记录底层能力，本文的 S01～S09 跟踪首发调整，两组任务分别验收。

## 首发范围

| 决定 | 实施边界 |
|---|---|
| 工程隔离 | 移除跨工程汇总页、入口、候选枚举、临时分享及其撤权和轮询。各工程仍可独立并行，分别管理授权和清理。术语库、翻译记忆与版本对比保持不变 |
| 进度与建议 | 移除“调查进度与依据”窗口及全部入口。聊天显示进度，词条建议附带理由，任务中心提供逐项控制。请求列表保留未完成工作和纠错入口 |
| 对话控制 | 移除编号指令的生成、复制、解析和输入引导，以及消息投递面板。自然语言与直接操作共用授权校验，仅提示影响结果的投递失败 |
| 子代理与技能 | 移除自定义子代理、模板、独立别名文件及固定角色调度。保留通用子代理、技能规则、受限查询和手动 Skill |
| 会话存储 | 普通任务与委派任务共用当前会话格式。保留保存、切换、重开、归档、撤销及故障恢复。未发布的对话和归档不提供迁移或降级读写，既有文件保留原样 |
| 模型预设 | 用户统一管理同一服务或不同服务下的多个模型，手动切换会话主模型。主助手按任务从获准的预设中选择，预设不授予角色或工具权限 |
| 执行与提交 | 保留独立上下文、证据与版本复验、消息去重、预算、授权、用量、诊断、正式修改确认及撤销。技术明细按需查看 |

独立代理编辑器、跨服务自动故障切换、定价系统和新任务调度器不在首发范围内。

## 技术约束与回退

- 追加检查优先复用普通委派。S04 须验证证据权限、单次授权、新旧执行关联及费用归属。若无法满足，保留必要的内部协议，并记录差距、风险及移除条件。
- 预设与凭据按 ADR-058 第 4 节隔离。发送时捕获主模型，接纳时与输入一起保存。排队、重启和原任务继续均沿用各自的绑定。绑定失效时停止相关发送。
- 同版本回退时关闭新委派，保留在途控制、结果回查和用量结算。结果不明的操作先核对记录，禁止自动重发。工程、词典、翻译文件及独立图检查点沿用各自的存储规则。

## 典型对话

> **用户**　帮我检查选中台词里的术语和人物语气。
>
> **进度**　正在检查术语和人物语气　〔停止〕
>
> **用户**　这段里的“大人”是对领主的敬称。
>
> **助手**　有 5 处译名与术语表不一致，另有 3 处称呼值得调整。比如同一位领主在相邻两句里被称为“大人”和“主人”。〔查看 8 条建议〕

进度在原位更新，完成后折叠。用户追问“哪几句提到了主人？”时可直接查看原句。若只完成了术语检查，助手说明“发现 5 处译名不一致。人物语气检查中断，还没有结论。”用户明确要求修改后，确认页展示原译文、拟写入译文和影响范围。示例中的数量以实际检查结果为准。

## 典型界面的验收样例

| 场景 | 用户看到的内容 | 验收重点 |
|---|---|---|
| 单项仍在运行 | 正在检查人物称呼 | 不列授权工具、技能名、轮次、模型尝试或只读声明 |
| 自动模式关闭，助手查询词条与术语并分工检查 | 正在检查术语和人物语气 | 不逐项要求确认。随后要求修改译文时仍须核对差异并正式确认 |
| 一次网络中断同时触发请求暂停和重试入口 | 网络连接中断，检查未完成。〔重试〕 | 仅在可安全重试时提供按钮。同一失败只显示一次，诊断详情不进入提示 |
| 修改结果尚未核实 | 尚未确认修改是否生效，请先查看操作记录。 | 不显示直接重试按钮，不把结果未知写成修改失败 |
| 打开某条依据 | 词条 INFO:123，原文 Sword，检查时译文“刀” | 缺少语境时省略该行，不显示序列化词条键和内部版本 |
| 选定两种译法中的一种 | 已选“大人” | 选定不写入。需要确认修改时展示原值、目标值和影响条数 |
| 提交前发现译文改变 | 这条译文已改动，请重新核对。 | 只标出受影响的词条，保留用户改动 |
| 检查达到用量上限 | 已达到本次检查的用量上限，剩余 12 条未检查。 | 仅在数量可核实时给出数字。正常调用不逐次提示费用 |
| 用户查看任务历史 | 术语检查已结束，语气检查已停止 | 逐项依据实际状态显示，不用“已记录生命周期变化”占位 |

## 模型选择验收样例

准备三个合成预设。“快速”和“精校”可用于子任务，分别标注“适合低成本术语检查”和“适合语气与上下文”。“私人”只供主对话手动选择。分别用同服务和不同服务两种组合测试。

| 用户行为 | 应观察到的事实 |
|---|---|
| 主对话选择“精校”，问“你能用哪些模型做检查？” | 仅列快速、精校及可公开说明。查询不创建子任务，不连接候选服务做探测 |
| “术语交给快速，语气用精校” | 两项实际调用分别使用指定模型。主模型仍为精校，按任务记录真实用量 |
| “术语尽量节省用量，语气重点看上下文” | 主助手能根据两项说明自主分配。用真实模型另测选择质量，不硬编码预设名或把标签当成价格承诺 |
| 明确点名已停用的快速或未获准的私人 | 不启动无效批次，不改用精校，不泄漏隐藏配置。说明指定模型不可用于该项检查 |
| 用精校发送第一条问题，仍在排队时切到快速并发送第二条，路由前重启 | 恢复后按原顺序分别由精校、快速处理。两条输入不合批，切换本身不发请求 |
| 切换后补充原任务，再明确指定快速重查 | 补充、重试和自动继续沿用原绑定。重查另建关联工作，仅向快速发送获准材料 |
| 已有单模型或当前目录为空 | 有可用单模型时无需补配置。无可用模型时引导打开设置，不出现空白选择或循环重试 |

## 实施顺序与验收

| 任务 | 前置条件 | 验收结果 |
|---|---|---|
| S01～S02 | 依次执行 | 同版本会话可恢复，各工程独立运行，旧格式与自定义代理的专用路径已移除 |
| S03～S05 | S02 完成后依次执行 | 日常读取免确认，同一失败只提示一次，可在原会话控制检查、核对建议并确认修改 |
| S06 | S02 完成 | 设置可按服务账户独立保存和测试预设，现有单模型配置继续可用 |
| S07、S08 | 均依赖 S06，可并行 | 排队输入与子任务使用各自绑定的模型，凭据、数据权限和预算保持有效 |
| S09 | S01～S08 完成 | 联合验证对话、选模、恢复及隔离，记录发布检查结果 |

生产路径相对 `src/transbridge/`。下文“界面”指 `ui/tools/smart_assistant/`，“请求层”指 `application/assistant_requests/`，“运行器”指 `smart_assistant/agents/`。按文件名在 `tests/` 中定位现有测试。新模块按职责拆分，避免继续扩张 ChatWidget、RequestBinding 和 ConversationOrchestrator。业务判断独立于 Qt，磁盘、网络与大结果读取走后台。

<a id="session-format"></a>

### S01　删除旧对话兼容，保留当前格式恢复

- 对照 [ADR-057 第 6 节](../../docs/adr/057-assistant-agent-delegation.md) 审计 `persistence/v2/schema_versions.py`、`persistence/v2/schema.py`、`persistence/v2/migration.py`、`persistence/v2/session_archives.py`、会话仓储、`application/sessions/models.py`、请求序列化和附件清理。去掉仅为兼容旧对话设置的格式分流、旧字段补写及降级保护。一个当前格式同时支持普通任务与委派，不以首次分派切换格式。
- 按[上下文计划 S08](../assistant-context-compaction/plan.md)移除 `application/assistant_context/migration.py` 中的 `import_legacy_summary` 及 `smart_assistant/context_runtime.py` 的导入分支。当前格式的摘要链、原文和证据引用须完整恢复。
- 删除 `tests/persistence/legacy_session.py` 和 `test_session_compatibility.py` 中只证明旧版互通的夹具与用例。先把仍有效的损坏保护、并发保存、归档及清理断言移入当前格式测试。不得误删同版本恢复、全局未知格式防护、Project/Variant 迁移或独立任务恢复。
- 验收用 `test_session_request_storage.py`、`test_session_catalog_recovery.py`、`test_assistant_attachment_cleanup.py`、`test_archival.py`、`test_compaction.py`。当前会话保存并重开，核对完整历史与摘要、任务归属、预算和附件。受理前后崩溃不重复调用，损坏引用不删除文件。
- 按 [ADR-040 决策 3](../../docs/adr/040-assistant-user-request-lifecycle.md) 回归 `test_routing_recovery.py`。同版本恢复待路由输入、已保存的 RESPOND 回执及逐项消费位置。重开不重复回复或创建请求，不要求旧解析器读取或重放存档。

### S02　删除自定义代理与跨工程汇总

- 删除界面 `agent_project_review.py`、`agent_project_access.py` 及结果页、进度卡的汇总入口。请求层 `agent_projects.py` 移除独立分享所用的候选、授权令牌、读取和监听。仅移除分享专用配置和装配。保留 `projects_enabled` 及工程绑定服务，供 `desktop_investigations.py` 获取原选区、核验编辑权限并恢复会话。
- 删除运行器 `agent_templates.py`、`desktop.py` 的模板与 `models.toml` 加载、`agent_options.py` 的模板合并、模板字段及声明，贯穿提案、工具、材料、恢复和包导出。先迁出 `agent_models.py` 仍使用的标识校验。继续使用当前助手服务直至 S06 接入，保留多客户端与并发能力。
- 核对 `agent_registry.py`、`agent_spec.py`、`smart_assistant/tools/__init__.py`、包导出与图检查点。移除七个固定角色的自动初始化、分派及无消费类型。独立公开接口或图身份有实际使用时只保留必需部分，记录消费者和清理条件。不得删除技能、术语及对话查询。
- 清理 `test_agent_project_review.py`、`test_agent_templates.py` 中只验证已删除功能的用例。保留或迁移 `test_desktop_agent_projects.py`、`test_assistant_agent_projects.py`、`test_agent_tool_integration.py`、`test_graph_checkpoint_runtime.py` 与技能隔离断言。两个工程的相同词条使用相反术语，验证结果、暂停、取消、删除、授权互不影响。无旧模板目录读取和汇总入口。

### S03　统一操作确认与失败提示

- 按 [ADR-058 第 3 节](../../docs/adr/058-assistant-conversation-interaction.md#确认策略) 在应用层统一判断权限与确认要求。核对 `smart_assistant/session_controller.py` 的手动确认分支、`smart_assistant/tool_execution_handler.py`、`smart_assistant/graph_executor.py` 及界面 `request_confirmation_binding.py`。保留委派控制由 `request_binding.py` 单独接收的路径。计划执行仍须创建执行引擎，不能把跳过卡片当作已执行。
- 在请求层 `control_results.py`、`agent_delegation.py`、`agent_findings.py` 和运行器 `agent_loop.py` 保留分类原因。界面 `request_control_binding.py`、`message_history_view.py` 及结果页按同一规则说明操作、影响和下一步。技术回执及异常仅进入脱敏诊断。
- 将主对话 `smart_assistant/conversation_orchestrator.py` 的启动、调用失败和重试，`smart_assistant/service_readiness.py` 的服务检查，界面 `request_context_preparation.py`、`request_context_status.py` 的上下文错误，以及 `ui/tools/ai_translator/llm_connection_controller.py` 的连接测试纳入同一提示规则。请求暂停仍由 `RequestBinding.fail()` 保存状态。编排器、暂停回调与重试入口对同一失败只更新一条提示，重试按钮附在原提示上。
- `request_timeline_view.py` 按真实状态描述结束、失败和停止，覆盖 `agent.terminal`。本项负责修改 `ui/tools/smart_assistant/plan_execution_binding.py`，移除聊天中的计划任务编号播报，保留实际进度。无业务影响的事件仅供诊断。复用 `input_view.py` 的观测开关和 `session_binding/conversation.py` 的用量入口。隐藏内部投递数、轮次、工具、权限检查、模型计费过程及常规免责声明，不影响实际记录。[全软件计划](../desktop-interaction-and-logging/plan.md) S06 只核对聊天反馈，S08 记录主、子任务每次实际调用，S10 处理删除会话后的明细清理。
- 扩展 `test_session_controller.py`、`test_request_execution.py` 和 `test_confirmation_lifecycle.py`。分别在自动模式关闭和开启时运行普通只读、已授权委派、可选确认、强制确认、越权及混合计划。前两类均零确认，可选确认分别为一次和零次，强制确认始终一次，越权零执行。拒绝后不得产生业务写入。
- 用 `test_conversation_orchestrator_lifecycle.py`、`test_network_retry_recovery.py`、`test_service_readiness_view.py`、`test_llm_connection_controller.py` 和 `test_settings_connection_feedback.py` 覆盖密钥无效、网络中断、上下文超限、重试和写入结果未知。断言同一失败仅一条可见提示，独立失败分别显示，已保存状态可回查，结果未知不重发。
- 扩展 `test_request_control_binding.py`、`test_request_history_binding.py`、`test_request_timeline_view.py`。验证拒绝、额度耗尽、缺材料、未知异常、重开、提示、复制与无障碍名称。错误不得泄漏 JSON、异常名、运行 ID 或凭据。原译文包含这些字面量时须原样显示。

### S04　用对话控制检查，移除编号命令

- 从 `smart_assistant/request_router.py`、运行器 `agent_protocol.py` 到请求层 `agent_routing.py`、`agent_messages.py`、`agent_resume.py`、`agent_cancellation.py` 和界面 `request_input_binding.py` 清除编号命令和精确文本依赖。直接操作传递选中目标。模型只提议关联，应用层验证真实用户来源、对应原文片段、目标和版本。禁止代填伪造的用户消息。
- “继续”恢复唯一明确暂停项。“再检查一次术语”复用已核验结果，建立一次新的关联执行，已结束父请求走 FR30 后续请求。追问依据不启动新检查。目标不唯一时按名称澄清，同名时用可见的工程、版本或范围区分，仍无法辨认时不执行。不得让用户输入内部 ID。补充语境投递一次，目标或范围变化走修订。补充未生效时保留原文并说明影响。
- 按 ADR-058 第 1 节评估合并 `resume_agent`。更新 `test_agent_messages.py`、`test_agent_resume.py`、`test_agent_cancellation.py`、`test_agent_delegation.py`。覆盖同句停止甲并补充乙、引用命令、双击、重放、迟到消息和重启。无明确意图时零新增检查，同一意图只消费一次。

### S05　合并进度与修改建议

- 补齐“先检查、后要求修改”的正常对话路径。沿请求层 `agent_findings.py`、`agent_access.py` 和 `smart_assistant/agent_edit_review.py` 核对后续修改事项与原建议的授权关系。按 ADR-058 第 1 节测试已结束请求的后续修改，未指定、越权或已变化的条目不得写入。
- 将 `agent_binding.py` 里必要的查询、分页和控制分别接入请求卡、结果页及 `ui/shell/task_center/panel.py`。移除 `agent_progress_view.py` 独立窗口、专用订阅和 `request_progress_view.py`、`request_list_view.py` 各入口。按真实身份绑定行，名称仅用于展示。普通问答无空卡，进度原位更新、完成后折叠。保留停止、逐项暂停和继续。
- `agent_result_view.py`、`result_review.py` 就近展示业务键、原文、检查时译文、建议、理由及可用语境。复用 EntryKey 的解析规则。删除“含原文标识”、运行编号和版本数组。选定冲突建议不提交。仅在用户要求修改时按既有策略正式确认一次，提交前重验，批内冲突依现有原子规则停止该批，不暗中部分写入。
- 将 `test_agent_progress.py`、`test_agent_binding.py` 中有效断言迁至实际界面，删除复制指令与独立窗口断言。更新 `test_agent_result_review.py` 要求显示内部 ID 的断言，结合 `test_confirmed_agent_edits.py` 验证同键异原文、分歧、确认后手工改译、重复确认和撤销。未知总量不报百分比，读取 80 条、部分 5 条、未读 35 条不宣称检查完 120 条。

### S06　设置中统一管理模型预设

- 从 `config/llm.py`、`ui/tools/ai_translator/config_presenter.py`、`ui/tools/ai_translator/config_view/` 追踪现有配置和凭据存储。独立封装预设目录的保存、版本校验与公开信息读取，复用现有设置界面和连接测试。模型预设独立于 `AiWorkflowPreset`、Skill 和角色模板，复用现有设置存储。未添加预设时，已配置的单模型仍可直接工作。
- 按 ADR-058 第 4 节实现新增、编辑、测试、启停、删除、默认项以及子任务可用范围。验证名称唯一、空值、服务可用性和选项变化。重名拒绝保存，默认项删除需明确替换或清空。连接测试只由用户主动发起。配置保存失败不破坏原有配置。禁止删除仍被其他预设使用的凭据。
- 按 [ADR-058 的凭据规则](../../docs/adr/058-assistant-conversation-interaction.md#凭据与服务账户) 核对 `config/llm.py` 的 `_resolve_secret`、`_persist_secret` 和 `config/paratranz_credentials/environment.py` 的行为。保留原单模型环境变量入口。显式预设的读写和连接测试按服务账户解析，不得让 `TRANSBRIDGE_LLM_API_KEY` 覆盖指定凭据或跳过保存。保存失败不得报告成功，地址或账户变化不继承旧密钥。
- 以两个模拟服务 A、B 和全局环境变量三组不同的合成凭据测试。环境变量存在时保存两项、修改 B、重开并分别测试连接。再移除环境变量重读，核对 A 未变化、B 已持久化。补测同一服务两个账户、同一账户两个模型、缺少必需凭据和存储写入失败。缺凭据时对应服务零请求。
- 新增配置层目录往返和设置页测试，回归 `test_assistant_context_settings.py`、`test_ai_workflow_profile_repository.py`、`test_credentials_security.py`、`test_llm_connection_controller.py`。覆盖同一服务两个模型、不同服务各一个、取消编辑、并发保存、重启及其他设置页保存。配置文件、导出、日志及对话不出现明文密钥。

<a id="input-model"></a>

### S07　主对话手动选择模型

- 在现有聊天输入区提供能识别当前模型的选择入口。经会话应用服务保存预设引用，沿 `smart_assistant/conversation_orchestrator.py`、`smart_assistant/service_readiness.py`、界面 `request_context_preparation.py` 和 `request_turn_selection.py` 准备相应客户端和预算。避免让多个窗口直接改同一个全局缓存。
- 新会话使用默认值。界面 `request_input_binding.py` 在发送时捕获所选预设。请求层 `service.py` 的 `accept_input` 与输入一起保存预设引用和有效配置版本。保存前切换选择不得改变已捕获的值，保存失败保留草稿且不发起调用。
- 按 [ADR-040 决策 3](../../docs/adr/040-assistant-user-request-lifecycle.md) 调整 `prepare_batch`、请求层 `routing.py`、`turns.py` 及 `smart_assistant/routing_context.py`。按接纳顺序仅合并绑定和权限匹配的连续输入。已建批次、直接回复和新请求沿用输入绑定，重开后仍可恢复。新服务无权接收的历史、摘要、附件和候选信息不得进入路由或执行请求。
- 补充、重试及自动继续使用原任务模型。明确要求换模型重查才建立指定模型的新工作。切换跨服务时重建模型输入，不共享账户缓存，不清空历史。停用或删除所选预设后禁止默默回退。不得改变批量翻译、校对、向量模型或其他会话。
- 扩展 `test_submission_lifecycle.py`、`test_routing.py`、`test_routing_recovery.py` 和 `test_request_session_scope.py`。在接纳前后分别切换，按 A、B、A 连发三条并于路由前或已建批后重启。核对三次路由的实际目标、顺序及材料，消息不丢失、不重复、不跨绑定合批。另测同一输入补充旧任务并新建问题。
- 用 `test_conversation_orchestrator_lifecycle.py` 和 `test_service_readiness.py` 覆盖空目录、两个窗口、上下文变小及失效配置。切换本身零调用，凭据或授权失效后停止相关发送。

### S08　主助手自主为每项工作选模型

- 在主助手可用的只读目录查询和委派上下文中提供同一份公开候选信息。问“有哪些模型可用”不要求选中词条。修改 `application/assistant_agents/proposal.py`、运行器 `agent_protocol.py`、`agent_options.py`、`agent_models.py`、`service_budget.py` 和 `bootstrap/assistant_agents.py`。每项选择通过本轮键在本地解析。复用客户端和配额机制，删除只接收同一账户别名的假设。
- 覆盖显式点名、用途偏好、未指定、不可用、未许可、伪造键和窗口不足。传给模型的公开说明仅作参考，不能变成工具或授权。确认未选中或账号不同的模型不会收到额外上下文。不得用提示词代替本地检查。
- 扩展 `test_agent_models.py`、`test_desktop_investigation_protocol.py`、`test_agent_provider_matrix.py`、`test_agent_budget.py`。沿用 S06 的两套模拟服务及第三组环境变量凭据。覆盖主对话、并行子任务、重试和撤权。在模拟服务内核对所收凭据与目标账户匹配，只记录匹配结果、模型、任务、尝试和用量。断言同账户共享限额，跨服务不复用客户端或凭据，变更地址、换密钥或撤权后原任务零新发送。明确指定不可用时整批未受理，不能自动换模型。

### S09　端到端验收与文档同步

实施时先执行每项对应的聚焦测试，再按以下命令联验。改动后的新增测试应纳入对应目录或单列执行。

```powershell
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_agents tests/application/assistant_context tests/smart_assistant tests/ui/tools/smart_assistant -m "not llm and not integration" -q
uv run --offline --no-sync --no-cache pytest tests/config tests/bootstrap tests/infra/test_agent_provider_matrix.py tests/paratranz/test_credentials_security.py tests/ui/test_settings_connection_feedback.py tests/ui/tools/test_llm_connection_controller.py tests/ui/tools/test_unified_task_config.py tests/ui/tools/test_custom_profile_presenter.py tests/persistence/test_session_request_storage.py tests/persistence/test_assistant_attachment_cleanup.py tests/persistence/v2/test_session_catalog_recovery.py -m "not llm and not integration" -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check
```

- 扩展 `test_desktop_agent_journey.py`、`test_agent_journey.py` 和 `test_request_session_isolation.py`。真实聊天入口回放本文示例。再用“主对话选精校，术语用快速，语气用精校”，确认两个模型的实际调用、主模型不变、按项回查和汇总用量。追加“术语直接改，称呼先别动”，只确认目标词条，核对实际结果并撤销。分别测试权限拒绝、单项超时和用户中途编辑。
- 自动模式关闭时从普通只读查询开始，确认委派无需逐项批准、修改仅确认一次。模拟网络中断及暂停回调，核对一条提示和一个可用的重试入口。开启自动模式重测强制确认和越权拒绝。
- 让全局环境变量与两个服务账户同时存在，连续发送切换前后的问题，重启后核对路由、补充、重试、自动继续及指定模型重查的实际目标、凭据匹配结果、材料范围和调用次数。未知写入结果只核对，不重发。
- 窄面板及 100%／150% 缩放下验证键盘选择、折叠、焦点、停止、空结果、禁用、重排和会话切换。后台读取不阻塞输入。人工复查普通界面、系统消息和模型回复，不出现被删除的入口、开发术语及重复免责声明。
- 复核生产路径，确认编号命令、模板加载、跨工程分享和双格式专用分支均已移除。对仍由图检查点或公开接口使用的类型，记录使用方及保留依据。
- 按[动态委派 S12](../assistant-agent-delegation/plan.md#s12-release)分别记录会话恢复、报告证据、Skill 授权、出站与恢复、任务隔离五项结果。离线回放和真实模型评估分别记录，未执行项保留待验证状态。
- 依据实际交付与验证结果更新本计划、[桌面说明](../../docs/dev/assistant-agent-templates.md)、需求和索引。开发版既有测试仅作为回归基线。
