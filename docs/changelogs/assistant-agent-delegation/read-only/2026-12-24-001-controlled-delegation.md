# 智能助手只读调查开发与联验

2026-12-24 · [assistant-agent-delegation](../../../../plans/assistant-agent-delegation/plan.md) · S01～S12 · [FR7.13.6](../../../requirements.md#fr7-13-6) · [ADR-057](../../../adr/057-assistant-agent-delegation.md)

## 交付范围

以 `414c111cebce1d854f8f01ff1c2993603b7ac7e0` 为改造前基线。计划仍为草稿。只读流程可在受控装配下运行，S12 尚未通过全部发布检查。桌面默认不提供发起委派的入口。

- S01～S04 保留旧角色、图数据和手动技能路径。主轮和子轮共用模型调用逻辑。子运行持有独立历史、客户端和最小工具集合，工具查找和执行应用同一权限。
- S05～S06 冻结授权选区、来源版本、术语及技能。覆盖率只计确实送达模型的内容。复用请求层的 `digest` 将含原文的完整条目标识、来源和术语快照绑定到定长范围引用，避免在每个回执和派生页重复保存大选区。每次回查仍复核当前权限。
- S07～S09 父调用在受理前单独暂存。整批预留成功并提交后才启动任务。前台释放，收到终态后按事项继续处理。主代理分页读原件并按版本引用发现。普通会话保持 v5，第一次受理委派后使用 v6，关闭能力不会降级。
- S10～S11 通过原生任务池与共享出站预算控制并行，每次实际发送前登记预留，迟到实报校正差额。仅确认未发出的尝试可以直接释放。失联调查要求用户明确继续。保存终态失败先重试一次，再由当前进程在调度时重试保存，不重新推理。
- S12 在请求卡、列表和时间线展示进度和证据。可从任务中心控制单项调查。文字取消仅识别用户明确输入的“停止调查 运行标识”或“取消调查 运行标识”。

受控接入通过 `build_runtime` 的 `use_cases["assistant_agent_resources"]` 提供可信的 `scope_for`、`grants_for`、`client_factory`、`window`、`outbound`，并显式设置 `enabled=True`。关闭新委派并回查已有结果时仍需提供原范围与授权检查。没有可信资源时拒绝读取调查材料。

## 发布检查进展

| 检查 | 已验证的离线行为 |
|---|---|
| 会话兼容 | 通过 Git 导出基线源代码，在独立 Python 进程交叉读写合成会话，覆盖普通会话、归档、暂存中断和已受保护会话。旧版不能覆盖、删除或隔离受保护会话。另测两种格式共存时的附件清理。 |
| 报告证据 | 列表命中 1,000 条、完整读取 20 条时仅计 20。区间重叠不重复计数。伪造证据不能覆盖有效发现，选区缩小、撤权及失效引用阻断回查。 |
| Skill 授权 | 区分未声明、空集合和具体查询，验证无权限、不可用及热加载情况。无效批次不启动子任务。 |
| 出站与恢复 | 两家适配器使用模拟传输。四项调查使用三线程池，出站容量 1 与 3 时峰值分别为 1 与 3，各完成 12 次尝试。验证争抢最后额度、失联预留、迟到实报及终态瞬时保存失败。 |
| 任务隔离 | 验证原生及桥接任务的查询和控制，独立暂停、父暂停、取消重放及错误目标。验证结果分页、派生页、回执和摘要的权限复查。 |

### 同一选区的脚本对照

真实 Qt 面板配合脚本客户端，使用合成 DIAL:FULL 词条 Sword／甲、同一术语快照和同一请求。单个子运行依次查术语和对白，双运行分别使用术语和对白技能。两种路径均完成分页回查与汇总，完整读取 1/1，指出缺少关联台词，未生成写入或额外重试。

| 子运行数 | 子模型尝试 | 主消息峰值估算 | 子输入预留合计 | 子输出上限合计 | 本次离线耗时 |
|---|---:|---:|---:|---:|---:|
| 1 | 5 | 4,697 | 15,581 | 1,000 | 1.313 秒 |
| 2 | 8 | 5,049 | 22,739 | 1,600 | 1.391 秒 |

以上 Token 为上下文估算或预留值。脚本没有真实模型账单，耗时包含本地 UI 和存储。此次对照不能判断语义质量、真实延迟、收益或推荐并发。

## 文件记录

下表路径相对仓库根目录。既有架构记录和用户原有工作区差异不计入本次开发。

| 文件 | 操作 | 变化与目的 |
|---|---|---|
| `data/skills/dialogue_review.toml` | 新增 | 声明对白调查可用查询 |
| `data/skills/terminology_review.toml` | 新增 | 声明术语调查可用查询 |
| `docs/adr/057-assistant-agent-delegation.md` | 修改 | 仅更新 ADR 状态与受控范围 |
| `docs/changelogs/INDEX.md` | 修改 | 加入本次增量链接 |
| `docs/INDEX.md` | 修改 | 同步本项需求、架构、计划和变更链接 |
| `docs/requirements.md` | 修改 | 仅更新 FR7.13.6 实施状态 |
| `plans/assistant-agent-delegation/plan.md` | 修改 | 更新受控联验进度与测试说明，保留原验收条件 |
| `plans/INDEX.md` | 修改 | 同步实施计划草稿进展 |
| `src/transbridge/application/assistant_agents/__init__.py` | 新增 | 建立无 Qt 的调查领域包 |
| `src/transbridge/application/assistant_agents/budget.py` | 新增 | 按轮次、查询、时间与 Token 限制单次运行 |
| `src/transbridge/application/assistant_agents/capabilities.py` | 新增 | 定义内部工具名与授权交集 |
| `src/transbridge/application/assistant_agents/models.py` | 新增 | 定义请求提案、冻结运行和结果 |
| `src/transbridge/application/assistant_agents/ports.py` | 新增 | 约束只读查询及授权端口 |
| `src/transbridge/application/assistant_agents/proposal.py` | 新增 | 共享封闭的批次参数定义及解析 |
| `src/transbridge/application/assistant_agents/read_evidence.py` | 新增 | 按实际交付的原文、译文区间累计覆盖 |
| `src/transbridge/application/assistant_agents/scope.py` | 新增 | 限定来源、版本、选区和完整条目身份 |
| `src/transbridge/application/assistant_context/compaction.py` | 修改 | 压缩时保存受保护调查页的来源，供重投影时检查 |
| `src/transbridge/application/assistant_context/projection.py` | 修改 | 从原始背景识别受保护页，避免摘要洗掉来源 |
| `src/transbridge/application/assistant_context/state_projection.py` | 修改 | 仅在存在委派时向主轮提供调查索引 |
| `src/transbridge/application/assistant_context/state_queries.py` | 修改 | 添加受当前权限约束的调查状态查询 |
| `src/transbridge/application/assistant_requests/agent_access.py` | 新增 | 检查原页、派生页、回执和归档材料归属 |
| `src/transbridge/application/assistant_requests/agent_cancellation.py` | 新增 | 核对用户最近一条指令与唯一运行标识 |
| `src/transbridge/application/assistant_requests/agent_delegation.py` | 新增 | 暂存父调用，整批准入或拒绝，提交后启动 |
| `src/transbridge/application/assistant_requests/agent_report.py` | 新增 | 按事项校验报告引用与实际覆盖 |
| `src/transbridge/application/assistant_requests/agent_results.py` | 新增 | 核验发现、写入原件、保存终态及分页读取 |
| `src/transbridge/application/assistant_requests/agent_usage.py` | 新增 | 通过会话事务预留、结算及校正迟到用量 |
| `src/transbridge/application/assistant_requests/control_operations.py` | 修改 | 分流委派、取消、分页和最终答复，重开时结清未完成调用 |
| `src/transbridge/application/assistant_requests/control_results.py` | 修改 | 按已存父消息核对参数和回执，派生页绑定原件，取消重放不重复执行 |
| `src/transbridge/application/assistant_requests/history.py` | 修改 | 筛出可发布的消息，受理前不把委派父调用写入普通历史 |
| `src/transbridge/application/assistant_requests/management.py` | 修改 | 恢复请求时先保留已登记用量，失联预留保守结算 |
| `src/transbridge/application/assistant_requests/models.py` | 修改 | ExecutionDispatch 可携带 Delegation，读取时校验工具、范围与身份 |
| `src/transbridge/application/assistant_requests/recovery.py` | 修改 | 失联调查标记中断并等待用户继续，存活授权不因重载而作废 |
| `src/transbridge/application/assistant_requests/service.py` | 修改 | 保存已发布消息归属，通用结果分页也检查材料访问权 |
| `src/transbridge/application/assistant_requests/task_controls.py` | 修改 | 按任务元数据匹配原运行，分开记录父暂停、独立暂停及取消 |
| `src/transbridge/application/sessions/gui_facade.py` | 修改 | GUI 保存会话时共用历史发布规则 |
| `src/transbridge/application/sessions/models.py` | 修改 | 生成 SessionDto 时按内容保留或升级会话版本 |
| `src/transbridge/bootstrap/composition.py` | 修改 | 仅在装配方提供 assistant_agent_resources 时注入 AgentRuntime |
| `src/transbridge/infra/anthropic_client.py` | 修改 | 透传逐次发送许可到 Anthropic 工具调用 |
| `src/transbridge/infra/anthropic_tool_calling.py` | 修改 | 限制 SDK 自行重发，降级重试独立申请许可 |
| `src/transbridge/infra/limited_llm_client.py` | 修改 | LimitedLLMClient 按实际尝试取得并释放共享出站槽 |
| `src/transbridge/infra/llm_tool_calling.py` | 修改 | 统一工具轮次中的尝试、降级和用量回调 |
| `src/transbridge/infra/llm_transport.py` | 修改 | 传递发送许可并暴露适配器支持能力 |
| `src/transbridge/infra/llm_usage.py` | 修改 | 定义发送许可、能力检测和单尝试客户端配置 |
| `src/transbridge/infra/openai_client.py` | 修改 | 透传逐次发送许可到 OpenAI 工具调用 |
| `src/transbridge/infra/openai_tool_calling.py` | 修改 | 参数降级重试重新授权，保留正数输出限制 |
| `src/transbridge/persistence/assistant_attachment_cleanup.py` | 修改 | 清理前扫描两种会话版本、请求归档和调查材料 |
| `src/transbridge/persistence/v2/migration.py` | 修改 | 迁移识别受保护版本 |
| `src/transbridge/persistence/v2/repository/json_repository.py` | 修改 | 写入或删除前核验目标版本，禁止降级覆盖 |
| `src/transbridge/persistence/v2/repository/session_repository.py` | 修改 | 会话仓储发布和加载时核验关联附件 |
| `src/transbridge/persistence/v2/schema_versions.py` | 新增 | 选择 v5 或 v6 并校验委派标志 |
| `src/transbridge/persistence/v2/schema.py` | 修改 | 依会话版本和委派标志验证有效格式 |
| `src/transbridge/persistence/v2/session_archives.py` | 新增 | 核验归档和原件引用，拒绝悬空关联 |
| `src/transbridge/smart_assistant/agents/agent_context.py` | 新增 | 按完整协议组裁减历史并计算正数输出上限 |
| `src/transbridge/smart_assistant/agents/agent_loop.py` | 新增 | 私有推理循环逐次复验权限、预算和观察交付 |
| `src/transbridge/smart_assistant/agents/agent_prompt.py` | 新增 | 按冻结目标与技能生成子提示 |
| `src/transbridge/smart_assistant/agents/agent_protocol.py` | 新增 | 限定子完成结构、报告引用及回查分页 |
| `src/transbridge/smart_assistant/agents/agent_registry.py` | 修改 | 移除无效分派依赖，保留旧角色公共入口 |
| `src/transbridge/smart_assistant/agents/agent_runtime.py` | 新增 | 组装范围、权限、客户端、账本及终态保存重试 |
| `src/transbridge/smart_assistant/agents/agent_task_runtime.py` | 新增 | 预约原生任务并将暂停、取消和终态限制在单次运行 |
| `src/transbridge/smart_assistant/agents/agent_tool_executor.py` | 新增 | 通过受限视图验证并调用查询 |
| `src/transbridge/smart_assistant/agents/agent_tool_view.py` | 新增 | 按实例提供最小工具集 |
| `src/transbridge/smart_assistant/agents/skill_resolver.py` | 新增 | 在受理时解析技能并冻结授权与版本 |
| `src/transbridge/smart_assistant/chat_worker.py` | 修改 | ChatWorker 改用共享模型单轮调用，保留 Qt 交付 |
| `src/transbridge/smart_assistant/context_runtime.py` | 修改 | 在上下文组装及发出前复核调查、页和摘要授权 |
| `src/transbridge/smart_assistant/conversation_manager.py` | 修改 | 待处理委派从可发布的消息和标识中成对排除 |
| `src/transbridge/smart_assistant/graph_executor.py` | 修改 | 移除图执行对私有代理实例的依赖 |
| `src/transbridge/smart_assistant/graph_tasks.py` | 修改 | 图任务识别并隔离调查任务 |
| `src/transbridge/smart_assistant/guardrails/input_validator.py` | 修改 | 允许使用本次运行的工具定义进行参数检查 |
| `src/transbridge/smart_assistant/guardrails/permission.py` | 修改 | 允许按本次运行的工具定义核验权限 |
| `src/transbridge/smart_assistant/llm_turn_runner.py` | 新增 | 抽取不依赖 Qt 的模型单轮调用 |
| `src/transbridge/smart_assistant/mcp/adapter.py` | 修改 | 拒绝通过 MCP 猜测内部控制或查询名 |
| `src/transbridge/smart_assistant/native_tools.py` | 修改 | 按功能开关构建原生定义并隔离子工具 |
| `src/transbridge/smart_assistant/prompts.py` | 修改 | 移除默认提示中无法兑现的固定专家调度说明 |
| `src/transbridge/smart_assistant/request_execution.py` | 修改 | 执行入口共用控制工具集合，阻断普通执行路径 |
| `src/transbridge/smart_assistant/request_protocol.py` | 修改 | 加入委派、取消和回查控制名 |
| `src/transbridge/smart_assistant/request_scope.py` | 修改 | 冻结内存或工程选区、来源及术语快照 |
| `src/transbridge/smart_assistant/skills/skill_executor.py` | 修改 | 手动执行拒绝调查专用技能 |
| `src/transbridge/smart_assistant/skills/skill_loader.py` | 修改 | 读取调查标识和显式授权声明 |
| `src/transbridge/smart_assistant/skills/skill_registry.py` | 修改 | 分离手动可见列表与调查技能目录 |
| `src/transbridge/smart_assistant/state_query_protocol.py` | 修改 | 按需公开调查状态分区 |
| `src/transbridge/smart_assistant/tools/dialogue_queries.py` | 新增 | 只返回范围内可定位的对白材料 |
| `src/transbridge/smart_assistant/tools/entry_queries.py` | 新增 | 列表与正文查询共用来源检查及证据台账 |
| `src/transbridge/smart_assistant/tools/request_task_control.py` | 修改 | 父请求控制经请求服务精确定位子任务 |
| `src/transbridge/smart_assistant/tools/task_control.py` | 修改 | 普通任务控制排除受保护调查 |
| `src/transbridge/smart_assistant/tools/task_manager.py` | 修改 | 普通任务查询不暴露子运行 |
| `src/transbridge/smart_assistant/tools/terminology_queries.py` | 新增 | 读取冻结术语来源并说明缺口 |
| `src/transbridge/ui/app.py` | 修改 | 移除桌面启动时无效的预设注册 |
| `src/transbridge/ui/project_rows.py` | 修改 | freeze_agent_reader 提供可校验版本的工程选区批读 |
| `src/transbridge/ui/tools/smart_assistant/agent_binding.py` | 新增 | 按运行订阅、异步读取材料、核对视图代次 |
| `src/transbridge/ui/tools/smart_assistant/agent_progress_view.py` | 新增 | 展示调查状态、证据和控制，窄窗支持换行 |
| `src/transbridge/ui/tools/smart_assistant/request_binding.py` | 修改 | 按本轮许可提供技能目录和调查控制 |
| `src/transbridge/ui/tools/smart_assistant/request_control_binding.py` | 修改 | 委派回执交付后释放前台并触发重新调度 |
| `src/transbridge/ui/tools/smart_assistant/request_list_view.py` | 修改 | 提供按请求查看调查的入口 |
| `src/transbridge/ui/tools/smart_assistant/request_progress_view.py` | 修改 | 接入调查进度、按运行控制及关闭清理 |
| `src/transbridge/ui/tools/smart_assistant/request_timeline_view.py` | 修改 | 时间线显示调查信息 |
| `src/transbridge/ui/tools/smart_assistant/request_turn_selection.py` | 修改 | 选择前台轮次时重试待保存终态，关闭后保留已有调查的回查与控制 |
| `tests/application/assistant_agents/test_agent_budget.py` | 新增 | 验证父子争用、重启、估算及迟到实报 |
| `tests/application/assistant_agents/test_agent_scope.py` | 新增 | 验证版本变化、完整身份和选区批读 |
| `tests/application/assistant_agents/test_read_evidence.py` | 新增 | 测试千条命中只交付二十条、重叠区间和冒用证据 |
| `tests/application/assistant_context/test_compaction.py` | 修改 | 覆盖压缩摘要的调查来源 |
| `tests/application/assistant_requests/test_agent_access.py` | 新增 | 验证撤权、跨请求、归档及派生页保护 |
| `tests/application/assistant_requests/test_agent_delegation.py` | 新增 | 测试整批回滚、暂存中断、重放和存活任务恢复 |
| `tests/infra/test_anthropic_tool_calling.py` | 修改 | 验证 Anthropic 重试边界 |
| `tests/infra/test_limited_llm_client.py` | 修改 | 验证每次发送重新排队及取消 |
| `tests/infra/test_llm_usage.py` | 修改 | 验证用量和发送尝试标识 |
| `tests/infra/test_openai_tool_calling.py` | 修改 | 验证 OpenAI 降级、参数及发送边界 |
| `tests/persistence/legacy_session.py` | 新增 | 从固定提交导出旧实现并独立执行 |
| `tests/persistence/test_assistant_attachment_cleanup.py` | 修改 | 覆盖混合版本和归档材料清理 |
| `tests/persistence/test_session_compatibility.py` | 新增 | 检验新旧双向读写、受理前中断与受理后保护 |
| `tests/persistence/test_session_request_storage.py` | 修改 | 验证保护版本和材料引用 |
| `tests/persistence/v2/test_session_catalog_recovery.py` | 修改 | 检查目录恢复不误隔离 |
| `tests/smart_assistant/agents/__init__.py` | 新增 | 组织调查测试及同包样本 |
| `tests/smart_assistant/agents/test_agent_cancellation.py` | 新增 | 验证精确取消、含糊指令、参数篡改和回执重放 |
| `tests/smart_assistant/agents/test_agent_context_isolation.py` | 新增 | 验证私有历史及上下文裁减 |
| `tests/smart_assistant/agents/test_agent_loop.py` | 新增 | 验证分支查询、无效证据、撤权和预算耗尽 |
| `tests/smart_assistant/agents/test_agent_parallelism.py` | 新增 | 以四项调查和事件屏障检查并发一与三及排队 |
| `tests/smart_assistant/agents/test_agent_runtime.py` | 新增 | 验证双任务落盘、瞬时写入故障、缩小选区和关闭入口 |
| `tests/smart_assistant/agents/test_agent_skill_loading.py` | 新增 | 覆盖缺省、显式空和指定工具的技能限制 |
| `tests/smart_assistant/agents/test_agent_task_runtime.py` | 新增 | 验证原生任务预约、启动失败、暂停和单项取消 |
| `tests/smart_assistant/agents/test_agent_tool_isolation.py` | 新增 | 验证重复注册保留七个预设，子工具不出现在预设或 MCP，查询前重新检查授权 |
| `tests/smart_assistant/agents/test_scoped_queries.py` | 新增 | 验证真实选区、对白和术语查询 |
| `tests/smart_assistant/test_chat_worker.py` | 修改 | 回归模型单轮调用与 Qt 交付 |
| `tests/smart_assistant/test_graph_checkpoint_runtime.py` | 修改 | 检查旧图角色及检查点 |
| `tests/smart_assistant/test_task_control_scope.py` | 修改 | 覆盖普通任务按 ID、默认及批量隔离 |
| `tests/smart_assistant/test_tool_prompt_layering.py` | 修改 | 固定工具提示的兼容边界 |
| `tests/ui/tools/smart_assistant/test_agent_binding.py` | 新增 | 验证事件更新、切换、关闭与销毁 |
| `tests/ui/tools/smart_assistant/test_agent_journey.py` | 新增 | 真实面板配合脚本模型，经历委派、双查询、分页和答复 |
| `tests/ui/tools/smart_assistant/test_agent_progress.py` | 新增 | 检查窄窗与控制展示 |

## 验证命令与过程

在 Windows、Python 3.12.12 和仓库已有 uv 环境运行。旧版测试须能从本地 Git 导出上述基线。先使用短临时路径解决 Windows 文件名过长问题。沙箱阻止工程测试数据库重命名时，在沙箱外复跑相同离线用例。

```powershell
uv run --offline --no-sync --no-cache pytest tests/smart_assistant/test_agent_tool_integration.py tests/smart_assistant/test_graph_checkpoint_runtime.py tests/smart_assistant/test_tool_prompt_layering.py tests/contracts/security/test_tool_schema_security.py tests/application/assistant_requests/test_archival.py tests/application/assistant_requests/test_request_repository.py tests/ui/tools/smart_assistant/test_skill_launch_design.py tests/smart_assistant/test_task_control_scope.py tests/smart_assistant/test_chat_worker.py tests/smart_assistant/test_conversation_orchestrator_lifecycle.py tests/infra/test_limited_llm_client.py tests/infra/test_openai_tool_calling.py tests/infra/test_anthropic_tool_calling.py tests/infra/test_llm_usage.py --basetemp=.tmp-ad57 -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/smart_assistant/agents/test_agent_runtime.py tests/ui/tools/smart_assistant/test_agent_journey.py tests/application/assistant_requests/test_agent_delegation.py tests/contracts/test_codebase_modularity_audit.py tests/contracts/ui/test_ui_modularity_audit.py tests/bootstrap --basetemp=.tmp-ad57-e2e -m "not integration and not llm" -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_agent_journey.py --basetemp=.tmp-ad57-e2e -q -s --tb=short
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_context tests/application/assistant_agents tests/smart_assistant tests/ui/tools/smart_assistant tests/infra tests/contracts/security/test_tool_schema_security.py tests/application/translation/test_ai_request_budget.py tests/persistence/test_session_request_storage.py tests/persistence/test_session_compatibility.py tests/persistence/v2/test_session_catalog_recovery.py tests/persistence/test_assistant_attachment_cleanup.py tests/bootstrap tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" --basetemp=.tmp-ad57 -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/smart_assistant/agents tests/smart_assistant/test_agent_tool_integration.py tests/ui/tools/smart_assistant/test_agent_journey.py tests/ui/tools/smart_assistant/test_request_session_isolation.py --basetemp=.tmp-ad57-e2e -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant -m "not llm and not integration" --basetemp=.tmp-ad57-e2e -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_context tests/application/assistant_agents tests/smart_assistant tests/infra tests/contracts/security/test_tool_schema_security.py tests/application/translation/test_ai_request_budget.py tests/persistence/test_session_request_storage.py tests/persistence/test_session_compatibility.py tests/persistence/v2/test_session_catalog_recovery.py tests/persistence/test_assistant_attachment_cleanup.py tests/bootstrap tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" --basetemp=.tmp-ad57 -q -rs --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check -- src tests data docs/INDEX.md docs/requirements.md docs/changelogs/INDEX.md plans/INDEX.md
```

- 改造前短路径基线 320 通过、2 跳过。启动装配、模块职责和首批联验 51 通过。单项与双项调查对照 2 通过。
- 一次扩大回归有 2,877 通过、1 失败，失败项为 `test_stop_belongs_to_its_original_session`。单文件复跑 10 通过。该测试也有[历史偶发记录](../../maintenance/project-lifecycle/2026-11-30-002-project-and-connection-state.md)。再扩大到装配与职责检查后有 2,920 通过、1 失败，失败项为 `test_backend_change_during_context_assembly_prevents_old_model_dispatch[resource]`。两次均在会话恢复的 `save_history` 收到 `SESSION_COMMAND_FAILED`，尚未确定底层原因。
- 将旧注册检查迁至独立隔离测试时，首次遗漏恢复注册表冻结标志，影响另外五项测试。修正后，子运行、旧角色、面板联验和会话隔离小组 158 通过。
- 最终按目录拆分复跑，助手 UI 546 通过、12 未选中，非 UI 2,375 通过、1 跳过。合计 2,921 通过、0 失败。Windows 无创建符号链接权限（WinError 1314），跳过一项安全测试。未选中项由 `not llm and not integration` 筛除。
- 全仓 Ruff 检查、格式检查（3,260 个文件）和上述 Git 空白检查通过。对超过 500 行的已有生产文件复核职责，图和请求执行入口减少分派逻辑，任务查询和格式校验仅接入独立策略。将新增的注册回归放入独立测试模块，避免扩展千行集成测试。

## 未验收事项

- 未执行真实模型及外部系统测试，没有向外部服务发送数据。缺少指定模型、付费测试授权、真实延迟与语义质量样本。试验额度和并发值尚未定版。
- 尚需完整复测适配器与暂停、撤权、恢复的组合，以及跨进程在材料写入后、终态提交前强制退出的场景。当前进程可重试保存，进程丢失后按中断处理。尚未证明所有中断点都能复用已有材料。
- Qt 使用离屏测试，未验收真实多屏切换。会话恢复的间歇失败需要在可复现环境定位。全仓仅执行静态和格式检查，pytest 覆盖相关模块。
- 依据 [S12 发布条件](../../../../plans/assistant-agent-delegation/plan.md#s12-release) 保持入口关闭。S13～S18 尚未启动。后续集中修改、模板、继续调查和多项目授权仍须依计划单独交付。
