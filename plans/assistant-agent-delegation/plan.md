# 智能助手动态多 Agent 分阶段实施计划

**状态**　2026-12-25，架构方向已确认，实施计划草稿。S01～S18 已接入[桌面程序](../../docs/changelogs/assistant-agent-delegation/desktop/2026-12-25-001-desktop-defaults.md)，默认启用调查、审查、确认修改和高级功能。见[使用方法](../../docs/dev/assistant-agent-templates.md)。[发布验收](#s12-release)尚未完成，真实模型效果和成本仍待实测。

**依据**　[FR7.13.6 主代理与动态子代理协作](../../docs/requirements.md#fr7-13-6)、FR7.13.1／7／8／9、FR9.9、FR11、FR30 与 [ADR-057](../../docs/adr/057-assistant-agent-delegation.md)。本计划接替 [agent-upgrade](../agent-upgrade/plan.md) S06 的授权设计和 S07，保留其余已交付能力。

## 交付目标

用户一次提出“检查选中对话的术语和人物语气，先给报告”。主代理分配独立调查，两个子代理能根据不同的中间结果追加查询。用户可以继续提问、停止其中一个任务、回查具体证据。主代理明确报告已检查范围和缺口。仅当请求包含修改并且程序核验授权与原值后，才通过正式入口提交。

首版以同一请求、同一工程与版本、一层只读调查为界。保留 RESPOND、ReAct、Plan、正式翻译与校对。排除子代理写入、任意文件访问、自动恢复付费调用、共享长期记忆和跨代理自由通信。无需新框架、运行时、任务中心或图格式。

## 顺序与发布条件

| 阶段 | Story | 可验证交付 | 需求 |
|---|---|---|---|
| 1 基础解耦 | S01–S02 | 关闭委派时基线不变，旧计划可读，每次模型请求可单独阻止 | FR7.13.6.1、.8、.13，FR9.9、FR11 |
| 2 独立循环 | S03–S04 | 无 Qt 的单实例自主调查，越权零执行 | FR7.13.6.3、.4、.6 |
| 3 业务读取与技能 | S05–S06 | 固定范围内的读取可追溯，技能缺省与空授权可区分 | FR7.13.6.4、.5、.9，FR7.13.1 |
| 4 主请求集成 | S07–S09 | 单实例受理、版本保护、任务隔离、证据核验、唤醒与回答 | FR7.13.6.2、.7、.9、.13，FR30 |
| 5 并行与恢复 | S10–S12 | 桌面提供只读并行审查，按[首版发布条件](#s12-release)验收 | FR7.13.6.2、.4～.9、.12、.13 |
| 6 审查与修改 | S13–S14 | 可审查、可拒绝、可追溯的本地修改 | FR7.13.6.10、.12 |
| 7 高级能力与兼容迁移 | S15–S18 | 可选模板、模型、继续调查和多项目隔离 | FR7.13.6.1、.5、.11 |

关键顺序为 S01 → S02 → S03 → S04 → S05/S06 → S07 → S08 → S09 → S10 → S11 → S12。S05 与 S06 按 S04 的工具约束并行。S07 首次写入前验证格式保护，S08 注册任务时即隔离。S11 的重启恢复依赖 S10 的持久化预算，控制用例可提前准备。阶段 4 仅在受控开发环境开放。

S12 是只读委派首个发布检查点。S13 与 S15 可从 S12 分别推进，集中修改和高级能力独立启用。S18 复跑兼容矩阵并检查后续扩展。

## 代码基线与改造边界

文中生产路径相对 `src/transbridge/`，测试路径相对 `tests/`。下文称“助手”指 `smart_assistant/`，“请求层”指 `application/assistant_requests/`，“界面”指 `ui/tools/smart_assistant/`。写明“新增”的文件、类型和工具均为计划项。测试名未给完整目录时按文末测试组定位。

| 处置 | 现有位置与依据 | 约束 |
|---|---|---|
| 保留业务入口 | [工具目录](../../src/transbridge/smart_assistant/tools/)、[任务运行时](../../src/transbridge/application/tasks/runtime.py)、翻译、术语、工程命令、确认与撤销 | 禁止在 Agent 内重写批量翻译、正式编辑、上传或任务状态机 |
| 复用协议与存储 | [原生工具](../../src/transbridge/smart_assistant/native_tools.py)、[控制回执](../../src/transbridge/application/assistant_requests/control_results.py)、[会话事务](../../src/transbridge/application/assistant_requests/transactions.py)、[附件存储](../../src/transbridge/persistence/assistant_transcript_store.py) | 保留调用配对、原归属与提交顺序，调查材料可回查 |
| 拆分和扩展 | [单轮调用](../../src/transbridge/smart_assistant/chat_worker.py)、[执行准入](../../src/transbridge/smart_assistant/request_execution.py)、[任务事件](../../src/transbridge/application/assistant_requests/task_events.py) | 前台、计划、委派共用身份校验，各自处理准入与结果。当前无 effect 的任务绑定写死 propose_plan，不能直接套用 |
| 新增完整能力 | `application/assistant_agents/` 的数据、范围、授权、预算、候选规则与读取端口，助手 `agents/` 的循环和适配器 | 应用层不导入 UI、模型 SDK 或具体运行器。每个可独立维护的行为有独立模块，装配层注入依赖 |
| 清理或迁移 | [角色注册](../../src/transbridge/smart_assistant/agents/agent_registry.py)、[图动作](../../src/transbridge/smart_assistant/graph_executor.py#L443)、[启动入口](../../src/transbridge/ui/app.py#L163) | 清理空注入与重复初始化。公开类型、预设 ID、旧图字段先兼容。不要恢复已删除的旧调度器与线程 |

ConversationOrchestrator、GraphExecutor、RequestExecutionGate、ToolExecutionHandler 与 ChatWidget 所在文件已超过 500 行。按 [ADR-056](../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md) 先复核职责，新增行为抽成可独立测试的模块，原文件最多做窄接线或移除旧职责。

## 阶段 1　保持当前路径可用

### S01　固定基线与移除无效分派

**依赖**　无。先保存自动化基线和失败清单。

- 固定本次改造前的版本标识、读写实现和合成样本。覆盖普通分派、已归档请求、旧图、手动 Skill、原生及桥接任务，包含同会话双请求。保留可独立运行的旧版读写环境供 S07、S12 交叉验证，避免用新版读写器模拟两端。
- 在助手 `agents/agent_registry.py` 核对并删除未消费的 `_ALL_AGENT_IDS`。移除 `ui/app.py` 重复预初始化，保留 `tools/__init__.py` 在全部工具注册后解析并冻结。
- 从 `graph_executor.py` 移除恒空的私有实例注入和上下文切换分支。保持 `graph_types.py`、`graph_checkpoint_identity.py`、`checkpoint_manager.py` 中旧图身份、字段和结果往返。核对包级公开导出。
- 调整 `prompts.py`，仅按实际能力声明委派。关闭功能时仍按已有规则选择直调、Plan 和业务任务。

**验收与测试**　扩展 `test_agent_tool_integration.py`、`test_graph_checkpoint_runtime.py`、`test_tool_prompt_layering.py` 和工具 Schema 合同测试。重复初始化结果一致，历史带角色字段的图按原身份恢复，简单统计请求无新增模型调用。 用 `test_archival.py`、`test_request_repository.py`、`test_skill_launch_design.py`、`test_task_control_scope.py` 记录旧归档还原、手动启动和普通任务跨轮次管理行为。

### S02　抽取不依赖 Qt 的模型单轮调用

**依赖**　S01。

- 在助手新增 `llm_turn_runner.py`，从 `chat_worker.py` 抽取原生调用、取消、用量回调、错误归类与完整响应判定。流式刷新与 UI 桥留在前台适配器，文本调用路径保持兼容。
- 复用 `infra/llm_client.py`、`llm_tool_calling.py` 和 `llm_usage.py`。定义可拒绝单次发送的接口，贯穿 [LimitedLLMClient](../../src/transbridge/infra/limited_llm_client.py#L115)、[OpenAI](../../src/transbridge/infra/openai_tool_calling.py#L258) 及 [Anthropic](../../src/transbridge/infra/anthropic_tool_calling.py#L77) 适配器。每次实际调用前进入，结束或异常后退出。兼容降级重试独立申请，外层不得重复占用同一并发槽。
- 透传 `purpose`、`usage_callback` 与发送许可。沿用 UsageAttempt 的 `attempt_id` 和 `retry_of`。旧客户端仍可用于原有路径，无法逐次阻止发送的客户端禁止用于委派。回调只报告用量，不承担发送前检查。

**验收与测试**

- 为 `test_chat_worker.py`、`test_conversation_orchestrator_lifecycle.py`、`infra/test_limited_llm_client.py` 增加流式分片、取消、截断、重试和重复回调。主会话输出顺序、原生调用 ID、实际用量去重及估算回退与基线一致。
- 扩展 `infra/test_openai_tool_calling.py`、`test_anthropic_tool_calling.py`、`test_llm_usage.py`。模拟首次调用因可选参数被拒，在重试前分别暂停、取消、撤权或耗尽额度，断言实际发送次数保持 1 且并发槽归还。允许降级时最多发送 2 次，尝试 ID 不同且关联正确。已有输出或网络状态不明时不得兼容重发。

## 阶段 2　让单个子代理自主完成任务

### S03　独立消息历史与受限推理循环

**依赖**　S02。仅使用模拟查询端口，无生产工具权限。

- 新增应用层 `models.py`、`ports.py`、`budget.py`，描述 AgentTask、AgentRun、AgentResult、预算和运行许可。区分模型提出的目标与程序签发的身份。
- 助手 `agents/` 新增 `agent_loop.py`、`agent_context.py`、`agent_prompt.py`、`agent_protocol.py`。每轮核验取消、预算与上下文容量，调用模型、解析、执行查询、成对保存观察，直至 `finish_agent`。复用 ContextBudget 与 `application/assistant_context/protocol.py` 的消息组校验。
- 超限时按完整消息组缩减可回查材料，仍超限则返回部分结果或明确失败。子历史不写入主请求 context_heads。每个实例单独取得可取消的客户端。 将 S02 的逐次检查接到实例许可，先用模拟父请求和本地预算验证排队中、两轮间、同轮重试前的状态变化。 委派调用先按窗口、配置和可用预算确定正数输出上限，无法保证则不发起请求。普通调用保持原配置语义。

**验收与测试**　新增 `smart_assistant/agents/test_agent_loop.py` 和 `test_agent_context_isolation.py`。模拟模型根据不同首查结果分别追加全文查询或结束。验证空结果、非法完成、截断和无限调用均有界退出，兄弟实例和主会话看不到私有消息。 在首轮前撤权时零发送，在首次失败后暂停则无第二次发送，恢复时重新验权。

### S04　实例级授权与执行护栏

**依赖**　S03。

- 新增应用层 `capabilities.py` 和助手 `agents/agent_tool_view.py`、`agent_tool_executor.py`。按 ADR-057 计算精确能力，分开“父请求获准”和“主模型已加载”。可选限制缺省时保留已有权限，显式空列表、限制交集为空或缺必需工具时拒绝整批受理。未知工具及运行中被禁用的工具均拒绝执行。
- 适配 `tool_registry.py`、`tools/base.py`、`guardrails/permission.py`、`guardrails/input_validator.py` 和 `tool_observation_publisher.py`。实际查找、护栏、帮助、观察与重试都不得退回全局授权。主会话加载 namespace 的行为不变。
- 核对 `mcp/adapter.py` 的正式能力清单及兼容注册表路径。`list_tools` 与 `call_tool`（含 `_call_legacy_tool`）均按实时入口许可排除内部能力，禁止猜名或从正式入口回退。对子运行禁用全局帮助、父控制、递归委派、终止其他任务和改变工作台的工具。

**验收与测试**　新增 `smart_assistant/agents/test_agent_tool_isolation.py`。结合 `test_mcp.py`、`test_tool_execution_security.py` 验证猜名、跨 namespace、伪造 scope、借重试换工具、直接调用 `set_filters` 均在执行前失败。合法查询仍完成输入输出校验。 在两种 MCP 入口验证内部只读工具不可列举、按名调用零执行，已列出的工具撤权后也不得执行。

## 阶段 3　接入真实只读业务能力

### S05　固定来源、选区和术语的查询

**依赖**　S04。

- 新增应用层 `scope.py`，在 `request_scope.py` 和 `ui/project_rows.py` 的入口适配中捕获版本绑定读取器、来源身份和选区。复用 `application/workbench_filters.py` 的匹配规则及 `application/io/mutation.py` 的 EntrySnapshot。大工程按键或分页读，不为每个实例复制整个工程。
- 助手 `tools/` 新增 `entry_queries.py`、`terminology_queries.py` 与 `dialogue_queries.py`。拟用内部名 `query_scoped_entries`、`read_entries`、`lookup_terminology`、`read_dialogue_context`。避开已撤下的工作台搜索名。查询不依赖当前 UI 筛选，全文可分段回查，返回覆盖与分页事实。
- 复用 `application/translation/terminology_run_snapshot.py` 的 freeze 和 resolve。关联对话超出授权范围、词条缺失或版本已失效均明确返回，不扩大范围。
- 新增应用层 `read_evidence.py`。按运行保存由程序签发的读取凭据，绑定请求修订、分派、来源、版本、完整 EntryKey 或材料身份、调查快照和实际交付的字段与区间。工具返回时登记候选片段，按最终请求里保留的观察区间和对应模型尝试确认交付，未发送或交付不明不计覆盖。以冻结的授权选区为分母，同一目标、版本和身份合并已读区间，区分完整、部分和未读。

**验收与测试**

- 新增 `application/assistant_agents/test_agent_scope.py`、`smart_assistant/agents/test_scoped_queries.py`。覆盖 201 条跨页、200 字符之后存在差异、同键异原文、空选区、失效来源、切换工程和术语换版。对照 `test_workbench_request_filters.py` 确认主工作台筛选和选区不变。
- 新增 `application/assistant_agents/test_read_evidence.py`。模拟列表命中 1000 条、其中 20 条全文交付，重复读取、重叠分段、片段缺口和观察截断不能增加完整数。补齐分段后只增一次，空选区或未知分母不得报 100%。

### S06　技能按需解析与冻结

**依赖**　S04，与 S05 约定能力名称。

- 修改 [SkillLoader 与 SkillSpec](../../src/transbridge/smart_assistant/skills/skill_loader.py#L74)，保留 `tools.allowed` 键是否存在。沿 `skill_registry.py` 传给新增的 `skill_resolver.py`，不得用列表真值回退到默认授权。保持 `skill_executor.py` 及原手动技能快照行为。
- 主代理只读取候选名称、描述和所需能力。接纳时校验 enabled、required_tools 与 allowed_tools，按 S04 取交集，冻结声明状态、版本、正文及限制。必需工具不能反向授予权限。
- 在仓库 `data/skills/` 增加术语审查和角色语言审查技能。保留 `translate_with_terms.toml` 的正式翻译用途。禁止通过 ChatWidget 发送伪用户消息或从历史记录恢复新的授权。

**验收与测试**

- 新增 `smart_assistant/agents/test_agent_skill_loading.py`，回归 `application/assistant_requests/test_skill_context.py` 和界面 `test_skill_launch_design.py`。覆盖热重载、多技能交集、必需工具不可用及提示词要求越权。已启动实例不随技能文件更新。
- 用真实 TOML 解析到受理。无工具表、仅有 `[tools]` 均不追加限制，`allowed = []` 必须拒绝，非空列表只能收窄。验证错误类型、交集为空和缺必需工具均零子模型调用，旧 `translate_with_terms.toml` 仍能手动启动。

## 阶段 4　贯通主代理、任务和结果

### S07　原生委派协议、会话兼容与原子受理

**依赖**　S05、S06。先接模拟任务端口，用 S01 冻结的旧版完成存储验证，再允许保存真实委派。

- 统一 `request_protocol.py`、`native_tools.py`、`request_execution.py` 和请求层 `control_results.py`、`control_operations.py` 使用的控制名称、阶段和禁止混调规则。按主执行阶段暴露 `delegate_agents`。其他阶段、普通计划或业务步骤含有委派时整轮拒绝。
- 请求层新增 `agent_delegation.py`，在 `models.py` 扩展 ExecutionDispatch 与旧记录反序列化。校验非空就绪项、请求版本、作用域、材料引用、能力和整批预算。既支持 answer 也支持 execution。拒绝模型提供运行身份、权限、路径或确认字段。
- 先改 [UserRequest.to_dict 与 ExecutionDispatch.from_dict](../../src/transbridge/application/assistant_requests/models.py#L195)。普通分派即使在混合会话中也省略 `delegation`，不得让递归 `asdict` 写出 null。旧记录缺键沿用原语义，损坏的新载荷明确拒绝。保持 `archival.py` 的旧请求校验值。
- 在 [SessionSnapshot.to_dto](../../src/transbridge/application/sessions/models.py#L286)、`persistence/v2/schema.py`、`repository/session_repository.py` 与 `repository/json_repository.py` 实现按会话选择的外层格式。沿用旧版对未来格式的拒绝与写保护，兼顾快照读取和目录恢复。不可仅设内部标志或全局升版。
- 让 [附件清理器](../../src/transbridge/persistence/assistant_attachment_cleanup.py#L197) 与仓储共用按实体判定版本的规则。扫描当前会话、备份和保留副本时识别两种受支持格式，核对归档和材料引用后再判断哪些附件可以回收。
- 在 `control_operations.py` 为 `delegate_agents` 单独暂存父调用，沿用 Session 的 `assistant_state`。调整 `conversation_manager.py` 和会话保存入口，防止普通保存、切换或关闭把待处理的父调用单独写入消息历史或 transcript。
- 扩展 [控制回执事务](../../src/transbridge/application/assistant_requests/control_results.py#L94)。预留前先查已提交回执，再核对暂存的调用 ID、参数、原请求修订和轮次。受理时将父消息、唯一回执、整批分派和格式保护一起发布并清除暂存。拒绝或恢复未受理调用时只补齐父消息和拒绝回执，清除暂存，不启动任务、不升级格式。

**验收与测试**

- 新增 `application/assistant_requests/test_agent_delegation.py`。与 `test_native_tools.py`、`test_request_protocol.py`、`test_control_results.py` 联验。覆盖重复/冲突调用、伪造身份、部分非法、落盘失败和受理后中断。断言每次调用恰好一条回执，整批要么全部受理，要么零启动。
- 扩展 `test_request_repository.py`、`test_archival.py`、`persistence/test_session_request_storage.py`、`persistence/v2/test_session_catalog_recovery.py`。按 ADR-057 第 6 节用新旧实现交叉读写。普通记录往返无新增键，旧归档校验不变。混合会话受保护，旧版无法覆盖、删除或隔离原件，重建目录后仍能定位，新版仍可完整恢复。首次事务失败不升级，后续归档和关闭功能不降级。
- 在 `test_control_results.py`、`test_conversation_manager.py` 和 `test_request_control_binding.py` 中模拟父调用暂存后、首次受理提交前中断。分别验证新版直接恢复，以及旧版继续原请求并保存后再切回新版。旧版能直接续办，新版重复恢复也只有一条拒绝回执，历史配对完整，旧版后续修订和结果不被覆盖，零子任务、零子模型调用。
- 扩展 `persistence/test_assistant_attachment_cleanup.py`。同一目录下放入普通会话、委派会话、仅由归档或备份引用的材料及无引用附件。预览和执行均只选中无引用附件，清理后仍能回查证据。另放入不支持的未来格式或损坏引用，验证整次清理明确中止且零删除。

### S08　隔离后台任务、核验证据与保存终态

**依赖**　S07。

- 助手新增 `agents/agent_runtime.py`、`agent_task_runtime.py`。经 `bootstrap/composition.py` 装配现有任务服务。扩展 `tools/task_manager.py` 和 `task_runtime_bridge.py` 的未启动预留与绑定能力，拆出委派专用准入。禁止复制 PlanTaskRuntime 的共享工作台上下文。
- 预留时将委派种类和可信请求、修订、分派及 job/run 身份绑定到原生任务与桥接任务。调整 [task_control.py](../../src/transbridge/smart_assistant/tools/task_control.py#L15)，让普通查询与控制在匹配 ID、枚举、选根和批处理前排除委派。缺失归属不得放行。保留普通任务跨轮次管理和用户任务中心入口。
- 按“预留与订阅 → 整批事务 → 复验并启动”连接 S07。事务失败撤销预留并清理订阅，提交后启动失败只结清对应运行。任务从受理到结果发布前一直阻塞相关事项，实际排队和暂停由 TaskRuntime 展示。
- 将 S05 的读取凭据接入 `finish_agent`。请求层新增 `agent_results.py`，核对每项发现、建议的来源、身份、版本、原值及引用区间，重新计算覆盖。拒绝伪造或失效依据，允许限次纠正，仍有缺口则报告部分结果或失败。
- 通过 `task_events.py` 核对终态归属和事件序号。Worker 暂存核验材料与读取凭据，由 `RequestService.transact(artifact_refs=...)` 原子发布引用、覆盖、摘要、事件与分派终态。存储失败可补交，未引用材料沿会话清理路径回收。

**验收与测试**

- 新增 `smart_assistant/agents/test_agent_runtime.py`、`application/assistant_requests/test_agent_results.py`。模拟预留到一半失败、启动时撤权、结果和终态乱序、重复事件、缺失附件及写盘失败。没有保存依据的 completed 不能作为成功，补交不再次调用模型。
- 注入不存在的凭据、兄弟实例凭据、同键异原文、越界片段、过期版本和虚报全量，断言不进入可信报告且不抹除独立的有效发现。验证普通任务工具从预留开始就看不到委派，原生与桥接路径均覆盖。 最后一页查询成功但下一轮被暂停或预算阻止时，该页零交付，不计入完整数。

### S09　释放前台与主代理自动汇总

**依赖**　S08。

- 在界面 `request_binding.py`、`request_control_binding.py`、`request_turn_selection.py` 接入控制分支。委派受理后 release 并 wake，禁止走普通读取工具的直接续轮。子运行不得占用 SessionController 的单个前台任务槽。
- 请求层 `scheduler.py`、`dispatch.py` 保持基于事项的就绪判定。终态保存后通知原会话，按新租约继续。扩展 `application/assistant_context/state_projection.py`、`state_queries.py`、助手 `state_query_protocol.py`，受限投射状态，提供 `read_agent_result` 按运行和版本分页。
- 主代理只汇总当前有效结果。问答沿用 `report_answer_coverage`，执行项仍需业务结果。为委派回答在 `request_protocol.py`、`native_tools.py` 和请求层 `control_operations.py` 同步定义结构化发现引用，保持普通回答参数兼容。提交时重新核对引用，由程序按目标生成完整读取数、缺口和全量标记，拒绝无依据的引用。不同目标不得相加，回答覆盖不能替代读取覆盖。
- 在请求层 `control_results.py` 为委派回执和派生页记录原始来源。将 `read_request_state`、`read_agent_result` 与 [RequestService.read_result](../../src/transbridge/application/assistant_requests/service.py#L160) 中的委派材料统一按当前授权核验。每次分页、重读或复用回执都核对原请求、修订、范围、分派及运行。来源缺失或失效时拒绝返回正文，保留原始回执供审计。
- 在 `application/assistant_context/projection.py` 和助手 `context_runtime.py` 复验历史及摘要的来源。旧修订不能作为当前依据。已失权材料仍在上下文时，按 [ADR-041](../../docs/adr/041-assistant-context-compaction.md) 阻止该上下文发往摘要或执行模型，保留原文与调用配对并提示核对范围。

**验收与测试**

- 串联 `test_scheduler.py`、`test_decision_context.py`、`test_state_queries.py` 和 `test_request_control_binding.py`。模拟用户提出检查、追加问题、切换会话再返回。验证新问题优先、自动唤醒一次、跨请求回查拒绝、摘要不泄漏技能和路径、仅调查无正式执行凭据。
- 在 `test_task_control_scope.py` 及状态查询测试中创建同会话请求 A、B，分别含原生、桥接委派和普通任务。B 不能探知 A 的子任务或翻阅其下一页。核对普通 `get_task_status` 的列表、计数、按 ID 查询和错误提示，隐藏 ID 与不存在的 ID 返回一致。A 的专用入口能回查本次结果，普通任务查询行为不变。另验主代理自行补造引用、合并不同目标的计数时无法改变正式报告的依据与范围。
- 扩展 `test_request_repository.py`、`test_control_results.py` 和 `application/assistant_context/test_compaction.py`。先读取一页委派结果并通过通用回查取得派生页，再分别测试同一请求的修订号递增、修订不变但撤权、范围收窄三种情况。用原页和派生页的 `message_id` 调用 `read_request_result`，并尝试继续翻页。断言旧页无法重取，压缩和重开后不再发送已无权读取的内容，审计原件仍在，普通工具结果回查不变。

## 阶段 5　并行、控制与首版交付

### S10　限额并行与成本归属

**依赖**　S09。

- 把受控单实例调度扩展为有界并行，复用 `application/translation/ai_request_budget.py` 的公平排队。助手装配层注入同一预算实例，按运行分配排队通道。模型容量为 1 时串行。主轮等待、工具执行、暂停及排队期间不占出站额度。
- 把 S02 逐次发送接口接入 AgentBudget。区分上下文窗口、并发槽和累计费用。每次尝试按输入及输出上限原子预留父子额度和调用次数，排队获准后紧邻发送复验修订、许可、暂停、取消、截止时间和预算。兼容重试须释放前次并发槽并重新申请。禁止单轮外层持槽再申请内层槽。 将 S03 的正数输出上限同时用于请求参数和本次预留，输入或可用额度变化时重新计算。
- 请求层新增 `agent_usage.py`，通过请求事务持久化父子累计用量和每次预留、发送及结算状态，按 `attempt_id` 去重。入账失败禁止发送。确定未发送可释放预留，已发送或结果不明时保留占用，核对实报或保守估算后归还差额。扩展 `observability/collector.py` 展示用量来源，迟到实报只校正差额。
- 初始试验值为并行 3 个实例，每批最多 6 项，每实例 12 轮、40 次工具、40,000 累计 Token、300 秒，父请求的子运行合计 120,000 Token。出站并发服从实际模型配置，多批次共用父预算。此组数值须按 S12 的实测调整，不能声称已验证。

**验收与测试**

- 新增 `application/assistant_agents/test_agent_budget.py` 和 `smart_assistant/agents/test_agent_parallelism.py`。以事件屏障验证并发 1、3、超额排队、暂停、工具等待、重试、取消、晚到用量及预算恰好耗尽。
- 重跑两家适配器的 S02 用例。两个实例争抢最后一份父额度时最多一个发送。验证跨批次、预留写入失败、首尝试失败后暂停或撤权、晚到实报替换估算。无死锁、无重复结算、无未登记的占用。 覆盖 OpenAI 配置 `max_tokens=0`、参数降级和剩余额度小于默认上限。检查实际发送参数有正数上限且不超过预留，无可用上限时零发送。

### S11　父子控制、失联恢复与故障隔离

**依赖**　S09、S10。使用 S08 的任务归属和 S10 持久化的用量与预留记录。

- 扩展请求层 `task_controls.py`、`task_events.py`、`reducer.py` 和助手 `tools/request_task_control.py`。单个子运行的控制原因按 run 保存。父暂停阻止新调用并请求暂停在途任务，继续不清除兄弟独立暂停。支持用户明确要求的单项取消，按当前请求核验目标，含糊指令不得猜测。
- 将 `cancel_agent` 接到上述同一控制边界。原事项全在等待时，用户仍能通过任务中心直接控制。不得为等待中的事项额外抢占前台租约。取消一个运行只中断该客户端。
- 统一核验请求、修订、分派、运行及许可。普通 `stop_task` 的指定 ID、无 ID、`all_tasks` 批量以及父任务级联路径均不得触达委派。批量确认不改变授权范围。
- 请求层新增 `agent_recovery.py`，连接 `recovery.py`、`deletion.py` 和原撤销检查。修订、替换、取消或撤权使旧授权失效。处理旧终态以结清原分派，禁止推进新请求。对关闭、删除、丢失 job 和有材料但终态未保存分别核对，失联调查不得自动付费重跑。
- 重启后先恢复跨批次的累计用量与未结算预留，再允许新增付费尝试。核对原运行是否可能已发送，无法确认时沿 S10 保守结算。关闭、取消或过期后收到的用量只更新原账目，不能触发新任务。

**验收与测试**

- 新增 `application/assistant_requests/test_agent_recovery.py` 和 `smart_assistant/agents/test_agent_cancellation.py`。回归 `test_request_task_control.py`、`test_reconciliation_deletion.py`。验证三个实例中一个失败、一个独立暂停、一个完成。父暂停再继续、关闭时回调、旧版本晚到均不串状态。业务写入 outcome_unknown 仍走原核对流程。
- 扩展 `test_task_control_scope.py`。沿用 S09 的双请求样本，组合指定 ID、无 ID、批量与暂停、继续、停止。验证原生和桥接任务的候选、影响列表、返回状态及实际调用次数。无权操作零执行，任务中心仍可直接控制指定子任务。
- 分别在预留后、可能已发出、实报待提交和已结算后中断重启。核对剩余额度、重复回调、晚到实报、重开调查和未结算额度不足。不得重置预算、重复收费或自动重发。

<a id="s12-release"></a>

### S12　聊天与任务中心联验及首版发布条件

**依赖**　S10、S11。首个只读版本的发布检查点。

- 在界面新增 `agent_binding.py` 和 `agent_progress_view.py`，复用 `request_progress_view.py`、`request_timeline_view.py`、`task_monitor.py`。按 run_id 绑定行，展示目标、状态、覆盖量、模型、技能、工具摘要、耗时、用量、错误及可用控制。未知进度不虚构百分比。
- 结果只读，展开不发起推理。界面线程更新控件，后台处理大数据和存储。会话切换、行重排、关闭及重开时释放旧订阅并验证视图代次，防止取消错行或旧回调污染新视图。窄窗口允许换行，保留键盘焦点和停止入口。
- 运行文末首版场景矩阵与成本对照。功能关闭时恢复原工具和提示，保留已受理任务的控制和历史回查。开启后主代理无需用户指定子代理名称即可完成双维度审查。

**验收与测试**　新增 `ui/tools/smart_assistant/test_agent_binding.py`、`test_agent_progress.py`。覆盖窗口缩放、不同 DPI、键盘操作、快速切换、重复关闭和大量进度事件。对照请求列表、任务中心、最终报告和重开后的证据。通过模拟测试后单列真实模型结果与未验证限制。

**首版发布条件**　以下五项均须有通过记录。桌面开发版本默认启用，正式发布仍需记录测试版本、样本、断言和结果，按文末场景复测。缺失或失败的检查不得标为已验收。

| 检查项 | 必须观察到的结果 |
|---|---|
| 会话兼容（S01、S07） | 新版可读旧会话及归档，旧版可读写新版普通会话。首次受理前中断，旧版仍能续办，新版重开不重放。已受理的会话在旧版安全拒绝或只读，禁止覆写和删除。目录重建、归档、混合格式附件清理及关闭功能后，新版仍能回查原件。 |
| 报告证据（S05、S08、S09） | 只读报告每条发现和建议均可回到实际交付的授权内容。列表命中 1000 条、仅读完 20 条时只报完整读取 20 条。虚构、借用、过期及越界引用无效，重开后范围一致。 |
| Skill 授权（S04、S06） | 缺省、显式空和非空限制分别验收。拒绝的批次零启动、零子模型请求，旧手动技能仍可用。 |
| 出站与恢复（S02、S03、S10、S11） | 两家适配器在暂停、取消、撤权或额度耗尽后均不能重发。重启不重置预算，未结算额度不重复释放，估算和迟到实报不重复累计。 |
| 任务隔离（S08、S09、S11） | 同会话两个请求在原生和桥接路径均无法越权查询、分页或控制。指定 ID、无 ID、批量及候选均覆盖。修订或撤权后，通用回查和派生回执不能绕过委派限制。任务中心仍能由用户直接管理。 |

## 阶段 6　聚合候选与集中提交

### S13　建议聚合、分歧裁决与修改审查

**依赖**　S12。

- 新增应用层 `findings.py`。复用 S08 核验通过的建议及依据。按来源、完整 EntryKey 和调查快照分组，保留缺失与空原文的区别。同基线相同建议去重并保留各来源依据，冲突和过期建议分别呈现。缺证据的建议不得进入修改清单。
- 主代理解释术语、语境和分歧，对有依据但无法可靠裁决的冲突请用户选择，证据不足则标明缺口。新增界面 `agent_result_view.py` 并接入 `result_review.py`。建议、未覆盖范围和实际提交记录分开，查看报告不改变项目。

**验收与测试**　新增 `application/assistant_agents/test_findings.py` 和界面 `test_agent_result_review.py`。覆盖同键异原文、相同建议不同依据、建议冲突、调查后失效、已被 S08 排除的建议、材料缺失及纯分析请求。断言零业务写入。

### S14　按正式命令提交并验证撤销

**依赖**　S13，独立开启集中修改。

- 仅在当前请求有相应执行事项和批准范围时，将核准建议交 `entry_edit_review.py` 和 `tools/_editor_edits.py`。生成确认卡前对照调查基线，提交时再核验来源、字段、版本和确认内容。防止用最新快照替换已过期的调查原值。
- 沿用 RequestExecutionGate、资源互斥、工程命令、`round_undo.py` 与 `undo_capabilities.py`。每次实际修改绑定独立 effect，拒绝、取消、冲突或部分失败均列明已提交与未提交范围。授权变化后重新确认。远程和导出限制保持原语义。

**验收与测试**　扩展 `test_confirmed_entry_edits.py`、`test_request_execution.py`、`test_round_undo.py`、`test_request_undo_binding.py`。分别在调查后和确认后手动改同一词条，均不得覆盖。执行成功有真实凭据，本轮撤销只恢复适用操作。重复投递不重复修改。

## 阶段 7　高级能力与兼容迁移

### S15　可选模板与模型选择

**依赖**　S12。可与 S13 并行。

- 在助手 `agents/agent_spec.py`、`agent_registry.py` 分离兼容预设和可选任务模板。复用 Skill 元数据与现有模型配置解析，只引用已配置的服务标识。区分缺省与明确空的工具限制，禁止模板扩大范围或携带凭据。
- 按实际模型重新计算窗口和出站额度，记录所用配置版本。模型不可用时说明原因，不静默切换或发起额外付费调用。

**验收与测试**　扩展 `test_agent_tool_integration.py` 与 S06、S10 测试。验证禁用、重载、不同窗口、同模板多实例、不可用服务和旧公开导入。自定义模板不影响主会话直调。

### S16　补充指令和显式继续调查

**依赖**　S11、S15。

- 扩展助手 `agents/agent_protocol.py` 和请求层 `agent_delegation.py`。主代理通过 `send_message` 给指定运行提交带来源的补充材料，在下一安全点按序接收。涉及范围、授权、目标变化的内容仍走请求修订。
- `resume_agent` 仅在用户明确继续时根据有效材料创建关联的新尝试。与暂停 job 的原地恢复分开。禁止直接恢复旧确认、跨修订复用许可或重复消费补充消息。

**验收与测试**　扩展 S07、S11 测试。覆盖消息重复、取消与补充竞态、终态之后发送、来源不明、上一次结果缺失和预算不足。不能向其他实例投递。

### S17　多项目并行隔离

**依赖**　S15、S16。首版单请求范围规则持续生效。

- 由应用层分别取得每个工程及版本的授权、读取器、有效术语和请求归属。按独立项目请求安排同模板实例。不得让一个普通请求凭模型提供的项目路径扩大范围。跨项目汇总只能使用明确授权的结果引用。
- 在 `bootstrap/composition.py` 和入口适配层组装各自资源，共用总并发限制。关闭一个项目、撤权或版本变更只影响相应运行。

**验收与测试**　扩展 S05、S10、S11 与 `test_request_session_isolation.py`。两工程使用相同键和相反术语，验证各自读取、取消、结果分页、费用归属及重开互不串用。

### S18　兼容收尾与发布回归

**依赖**　S14～S17。高级能力延期时保持对应入口关闭，不能勾选其验收。

- 核对包级公开导出、旧技能、七个预设 ID、保存的工具计划和 Graph 检查点。只有消费者完成迁移、兼容样本通过且公开 API 的废弃条件明确后，才移除冗余硬编码预设。仍有消费者时保留最小读取兼容，记录剩余依赖及下一次移除条件。
- 对集中修改和高级能力重跑 S07、S12 已建立的兼容矩阵。新增持久化内容沿用首次写入前的版本检查。验证关闭入口、禁用新增能力、运行中取消、重开与旧数据读取。保留仍需的版本保护，记录可用、关闭和未验证功能。

**验收与测试**　复跑 S01 基线、下方各组和旧 Session 样本。比较旧图身份、旧工具调用结果和用户可见行为。确认无重复调度器、无专用旧线程路径、无内部工具向 MCP 泄漏。

## 验证安排

以下命令供编码阶段使用。各 Story 须补齐上述用例后再验收。先跑涉及的具体测试文件，再按阶段扩大范围。新增目录在对应 Story 建立后才执行。所有用例使用合成词条或已授权的脱敏样本，不把用户工程或凭据提交入库。

```powershell
uv run pytest tests/smart_assistant/test_native_tools.py tests/smart_assistant/test_request_protocol.py tests/smart_assistant/test_graph_checkpoint_runtime.py tests/smart_assistant/test_agent_tool_integration.py -q
uv run pytest tests/smart_assistant/test_chat_worker.py tests/infra/test_limited_llm_client.py tests/application/translation/test_ai_request_budget.py -q
uv run pytest tests/infra/test_openai_tool_calling.py tests/infra/test_anthropic_tool_calling.py tests/infra/test_llm_usage.py -q
uv run pytest tests/application/assistant_requests/test_archival.py tests/application/assistant_requests/test_request_repository.py tests/persistence/test_session_request_storage.py tests/persistence/v2/test_session_catalog_recovery.py -q
uv run pytest tests/application/assistant_requests/test_control_results.py tests/smart_assistant/test_conversation_manager.py tests/ui/tools/smart_assistant/test_request_control_binding.py -q
uv run pytest tests/persistence/test_assistant_attachment_cleanup.py tests/application/assistant_context/test_compaction.py -q
uv run pytest tests/application/assistant_requests/test_skill_context.py tests/ui/tools/smart_assistant/test_skill_launch_design.py tests/smart_assistant/test_task_control_scope.py tests/smart_assistant/test_request_task_control.py -q
uv run pytest tests/contracts/security/test_tool_schema_security.py tests/smart_assistant/test_tool_execution_security.py tests/smart_assistant/test_mcp.py -q
uv run pytest tests/application/assistant_agents tests/smart_assistant/agents -q
uv run pytest tests/application/assistant_requests tests/application/assistant_context tests/smart_assistant/test_request_execution.py tests/smart_assistant/test_request_task_control.py -q
uv run pytest tests/ui/tools/smart_assistant tests/smart_assistant -m "not llm and not integration" -q
uv run ruff check src tests
uv run ruff format --check src tests
```

### 首版场景矩阵

| 验收旅程 | 关键断言 |
|---|---|
| 普通提问、统计、既定计划、正式翻译 | 无额外委派，原确认、暂停、结果合入和检查点保持可用 |
| 双维度选区审校 | 子循环走不同查询路径，证据可定位，长文本和同键异原文均正确。主会话无私有历史，未改工程 |
| 一个代理失败或预算用尽 | 其余完成，清楚标记缺口，主代理不将抽样结果写成全面通过 |
| 原子受理与故障恢复 | 在父调用暂存、预留、事务、启动、材料暂存和终态发布各点注入失败。受理前中断后由旧版续办，再由新版核对回执。零重复计费重放，零永久等待 |
| 修订、取消、会话切换与删除 | 旧运行结清但不推进新请求。用同一请求的旧页 ID、派生页 ID 和其他请求分别回查，均不得返回失效或越权内容。暂停不串作用域 |
| 重开与回退 | 禁用委派后仍可回查报告和证据。分别用旧版和新版重开普通及含委派的会话，按 S07 验证保护范围和混合格式下的附件清理 |

阶段 6 另验收冲突建议和授权修改。调查后、确认后两次冲突均能阻断提交，可撤销结果有真实凭据。

以相同模型、选区、术语版本和任务语料对照单代理与多代理。记录调查覆盖率、错误建议、越权或误写次数、主上下文峰值、总输入输出 Token、耗时、重试和恢复结果。零越权、零误写、零重复启动和证据可回查为硬条件。语义质量、时延和预算基线未实测前不承诺收益。真实 API 测试单独标记 `llm`，外部系统标记 `integration`，长耗时标记 `slow`，单列样本、模型、成本和跳过原因。

## 风险、回退与待定项

- **并发成本和遗漏**。先串行证明闭环，再启用并行。额度为 1、模型拒绝工具和能力关闭均有明确降级行为。无法完成时报告缺口，不扩大数据范围。
- **跨存储故障**。任务注册和 Session 提交之间采用可撤销的预留。关停新委派后继续接收已受理运行的终态，保留结果和控制入口。材料与终态不一致只核对，不自动重新调用模型。
- **迁移**。桌面默认启用，宿主仍可分开控制只读委派、集中修改与高级功能。旧 Session 无需批量改写。回退优先关闭同版本功能，禁止为降级删除历史、修改检查点或丢弃结果引用。
- **配置与授权**。S15 由宿主指定本地模板目录，模板只能引用已有服务。S17 在“跨工程汇总”页逐项勾选并确认，离开页面即撤销授权。见[受控装配说明](../../docs/dev/assistant-agent-templates.md)。
- **待实测**。S12 的并发与成本默认值、可接受的时延和报告覆盖目标仍需真实模型与样本对照。
