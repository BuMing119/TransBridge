# 调查审查、确认修改与多工程隔离

2026-12-24 · assistant-agent-delegation / extensions · [实施计划 S12～S18](../../../../plans/assistant-agent-delegation/plan.md) · [ADR-057](../../../adr/057-assistant-agent-delegation.md)

承接[只读调查](../read-only/2026-12-24-001-controlled-delegation.md)。本次在同一未提交工作区继续开发，以本轮开始时的 Git 状态和各模块实际改动界定范围。表中操作相对于本次开始时的文件，包含对上轮新增文件的继续修改。

## 交付与边界

- S12 在结果材料落盘后先登记暂存引用，再核对终态。进程退出后能复用已登记的材料。登记前中断会暂停，清理无引用的附件时保护有效结果。离线适配器检查使用 OpenAI、Anthropic SDK 和模拟传输。
- S13～S14 可在请求上查看依据、未覆盖范围和实际提交。分歧选择不授予写权限。正式修改沿用确认卡、执行许可、工程命令和本轮撤销。一次确认的同组修改共用一个批量命令和一份操作凭据，逐条关联调查依据，避免前一项提交改变版本后阻断下一项。
- S15～S17 使用[本地模板与可信服务配置](../../../dev/assistant-agent-templates.md)。指定调查可以接收当前请求的原文片段。所有执行事项都在等待时，路由回执也能原子登记用户定向补充的材料。显式继续会重新核验材料与预算。工程授权按请求和版本隔离，跨工程汇总逐项勾选，只在当前页面查看。
- S18 普通会话保留原格式。已受理委派的会话使用受保护格式，禁止写回旧版。保留七个预设和旧导出，`smart_assistant/tools/__init__.py` 仍在初始化角色，`smart_assistant/__init__.py` 仍公开导出。仅在这些消费者迁移、旧会话与工具计划及图检查点复测通过、公开 API 废弃期结束后考虑移除。
- 复核已有大文件的职责。超过 500 行的 `request_execution.py` 和 `tool_execution_handler.py` 仅接入当前许可与确认流程，调查专属校验集中在独立模块。未新增调度器、外部依赖或全局工具。桌面默认关闭，调试装配按能力分别开启。

## 文件

| 文件 | 操作 | 变化与原因 |
|---|---|---|
| `docs/INDEX.md` | 修改 | 关联装配说明和本次验证。 |
| `docs/changelogs/INDEX.md` | 修改 | 登记本次增量。 |
| `docs/dev/assistant-agent-templates.md` | 新增 | 给出模板格式、装配、独立开关和撤权方法，避免误启。 |
| `plans/INDEX.md` | 修改 | 同步计划进度和默认状态。 |
| `plans/assistant-agent-delegation/plan.md` | 修改 | 更新实施进度和授权决策，保留发布条件。 |
| `src/transbridge/application/assistant_agents/capabilities.py` | 修改 | 区分发起调查、消息和继续指令，隔离内部工具。 |
| `src/transbridge/application/assistant_agents/findings.py` | 新增 | 按完整词条标识、来源和原始快照聚合已交付的建议，保留分歧。 |
| `src/transbridge/application/assistant_agents/models.py` | 修改 | 任务和运行记录可选模板、服务与版本，便于核对来源。 |
| `src/transbridge/application/assistant_agents/options.py` | 新增 | 约束模板和任务的工具交集，显式空权限拒绝执行。 |
| `src/transbridge/application/assistant_agents/projects.py` | 新增 | 定义工程请求归属与授权范围，隔离同键不同工程。 |
| `src/transbridge/application/assistant_agents/proposal.py` | 修改 | 只在启用时接纳服务与模板标识，拒绝越界参数。 |
| `src/transbridge/application/assistant_agents/scope.py` | 修改 | 允许收窄现有选区读取资格，撤权后阻断访问。 |
| `src/transbridge/application/assistant_context/projection.py` | 修改 | 保留裁决所依赖的运行引用，避免窗口裁剪后丢失。 |
| `src/transbridge/application/assistant_requests/agent_delegation.py` | 修改 | 将新尝试绑定原请求，提交时重验来源及授权。 |
| `src/transbridge/application/assistant_requests/agent_findings.py` | 新增 | 读取与聚合材料，保存选择，推迟未裁决的执行事项，提交时复核。 |
| `src/transbridge/application/assistant_requests/agent_messages.py` | 新增 | 按请求原文片段有序投递，记录去重与未投递结局。 |
| `src/transbridge/application/assistant_requests/agent_projects.py` | 新增 | 逐请求绑定资源，校验跨工程引用，撤回失效授权。 |
| `src/transbridge/application/assistant_requests/agent_recovery.py` | 新增 | 暂存结果后校验归属和材料，再发布终态，避免中断后重复调用。 |
| `src/transbridge/application/assistant_requests/agent_results.py` | 修改 | 校验多词条建议的目标依据，发布结果与可选索引。 |
| `src/transbridge/application/assistant_requests/agent_resume.py` | 新增 | 核验继续指令、原件、配置和预算，只允许创建关联尝试。 |
| `src/transbridge/application/assistant_requests/agent_routing.py` | 新增 | 把明确指令关联到同范围的请求，无其他就绪事项时仍可向运行中的调查补充材料。 |
| `src/transbridge/application/assistant_requests/agent_usage.py` | 修改 | 校验配置版本并按服务计入原请求额度。 |
| `src/transbridge/application/assistant_requests/control_operations.py` | 修改 | 识别补充和继续指令，统一控制调用的错误处理。 |
| `src/transbridge/application/assistant_requests/control_results.py` | 修改 | 随回执保存补充消息或新尝试，避免重复执行。 |
| `src/transbridge/application/assistant_requests/deletion.py` | 修改 | 删除会话前处理暂存引用，避免删除和恢复竞态。 |
| `src/transbridge/application/assistant_requests/history.py` | 修改 | 将继续调查纳入调用与回执配对，排除未完成记录。 |
| `src/transbridge/application/assistant_requests/management.py` | 修改 | 重开时结清未投递消息，避免重放。 |
| `src/transbridge/application/assistant_requests/models.py` | 修改 | 在委派记录保存可选版本与继续来源，保持普通记录格式。 |
| `src/transbridge/application/assistant_requests/recovery.py` | 修改 | 保留有效运行的授权代次，中断后暂停自动调用。 |
| `src/transbridge/application/assistant_requests/routing_results.py` | 修改 | 在路由提交和回执的同一事务内登记指定投递。 |
| `src/transbridge/application/assistant_requests/service.py` | 修改 | 在恢复流程接入暂存结果核验。 |
| `src/transbridge/application/assistant_requests/task_controls.py` | 修改 | 共享运行归属查询，避免消息投递自行解释权限。 |
| `src/transbridge/bootstrap/assistant_agents.py` | 新增 | 分离普通和多工程装配，禁止两个授权入口并存。 |
| `src/transbridge/bootstrap/composition.py` | 修改 | 复用任务服务并将工程授权纳入关闭流程。 |
| `src/transbridge/persistence/v2/schema_versions.py` | 修改 | 拒绝普通会话写入暂存结果、补充消息与分歧选择。 |
| `src/transbridge/persistence/v2/session_archives.py` | 修改 | 保护恢复中的材料引用，防止清理时误删。 |
| `src/transbridge/smart_assistant/agent_edit_review.py` | 新增 | 集中复核原值、授权、选择和确认身份，限制批量参数。 |
| `src/transbridge/smart_assistant/agents/__init__.py` | 修改 | 保留旧导出并提供模板和服务目录。 |
| `src/transbridge/smart_assistant/agents/agent_context.py` | 修改 | 将补充材料和上次调查结论作为数据，限制上下文用量。 |
| `src/transbridge/smart_assistant/agents/agent_loop.py` | 修改 | 仅在安全点接收消息，关联实际发送记录。 |
| `src/transbridge/smart_assistant/agents/agent_models.py` | 新增 | 由可信服务配置生成版本化的客户端和窗口。 |
| `src/transbridge/smart_assistant/agents/agent_options.py` | 新增 | 按实际选择解析技能、模板、授权和模型，禁止静默切换。 |
| `src/transbridge/smart_assistant/agents/agent_protocol.py` | 修改 | 按开关声明控制和批量修改参数，告知主助手裁决规则。 |
| `src/transbridge/smart_assistant/agents/agent_registry.py` | 修改 | 保留旧角色初始化，隔离自定义模板。 |
| `src/transbridge/smart_assistant/agents/agent_runtime.py` | 修改 | 接入配置复核、总预算、消息队列和独立开关。 |
| `src/transbridge/smart_assistant/agents/agent_spec.py` | 修改 | 区分旧预设与任务模板，保留空工具限制。 |
| `src/transbridge/smart_assistant/agents/agent_templates.py` | 新增 | 从本地目录加载并原子重载 TOML，拒绝非法配置。 |
| `src/transbridge/smart_assistant/agents/service_budget.py` | 新增 | 共享总额度并约束单服务并发，防止切换服务绕过限制。 |
| `src/transbridge/smart_assistant/entry_edit_review.py` | 修改 | 关联调查建议与确认卡，并在提交前重验。 |
| `src/transbridge/smart_assistant/guardrails/input_validator.py` | 修改 | 只对有调查确认上下文的请求校验扩展参数。 |
| `src/transbridge/smart_assistant/native_tools.py` | 修改 | 按运行配置构造当前轮工具，保持普通目录和 MCP 不变。 |
| `src/transbridge/smart_assistant/operation_preview.py` | 修改 | 在卡片中列出建议原值、拟改内容和理由。 |
| `src/transbridge/smart_assistant/request_execution.py` | 修改 | 将批准身份绑定实际操作，阻断绕过确认和重复提交。 |
| `src/transbridge/smart_assistant/request_router.py` | 修改 | 仅在指令命中同一范围的运行时向路由提供目标请求。 |
| `src/transbridge/smart_assistant/tool_execution_handler.py` | 修改 | 把调查修改送入正式确认流程。 |
| `src/transbridge/smart_assistant/tools/_editor_edits.py` | 修改 | 复用工程批量命令，一次提交并返回逐条依据。 |
| `src/transbridge/smart_assistant/tools/tool_editor.py` | 修改 | 按确认上下文选择单条或批量校验，保持原注册契约。 |
| `src/transbridge/ui/tools/smart_assistant/agent_binding.py` | 修改 | 按开关和状态提供补充或继续指令，显示材料投递统计。 |
| `src/transbridge/ui/tools/smart_assistant/agent_progress_view.py` | 修改 | 连接审查窗口，显示可复制的继续指令及费用提醒。 |
| `src/transbridge/ui/tools/smart_assistant/agent_project_access.py` | 新增 | 核对来源与目标的请求、版本和授权，失败时撤回已授予项。 |
| `src/transbridge/ui/tools/smart_assistant/agent_project_review.py` | 新增 | 勾选并确认后只读汇总，离页撤权和清空。 |
| `src/transbridge/ui/tools/smart_assistant/agent_result_view.py` | 新增 | 呈现建议、分歧、依据和缺口，选择不写工程。 |
| `src/transbridge/ui/tools/smart_assistant/request_binding.py` | 修改 | 为本轮路由、调查和修改装配相应上下文与工具。 |
| `src/transbridge/ui/tools/smart_assistant/request_confirmation_binding.py` | 修改 | 绑定批准与执行许可，重新授权后拒用旧卡。 |
| `src/transbridge/ui/tools/smart_assistant/request_control_binding.py` | 修改 | 统一接纳新调查与显式继续后的调度。 |
| `src/transbridge/ui/tools/smart_assistant/request_progress_view.py` | 修改 | 请求卡提供调查及跨工程审查入口。 |
| `src/transbridge/ui/tools/smart_assistant/request_turn_selection.py` | 修改 | 仅暂缓有待选建议的修改，保留其他可回答事项。 |
| `src/transbridge/ui/tools/smart_assistant/result_review.py` | 修改 | 分开显示候选、实际提交凭据和跨工程汇总。 |
| `tests/application/assistant_agents/test_findings.py` | 新增 | 验证快照、证据缺口、去重与分歧。 |
| `tests/application/assistant_requests/test_agent_findings.py` | 新增 | 验证选择持久化、调度、过期、撤权和只读查询。 |
| `tests/application/assistant_requests/test_agent_recovery.py` | 新增 | 验证进程中断、结果恢复、重复回调及权限变化。 |
| `tests/bootstrap/test_assistant_agent_projects.py` | 新增 | 验证两工程术语、同键隔离、撤权、关闭和删除。 |
| `tests/infra/test_agent_provider_matrix.py` | 新增 | 经 SDK 模拟传输验证两家适配器暂停、取消、额度与迟到回报。 |
| `tests/persistence/test_assistant_attachment_cleanup.py` | 修改 | 覆盖暂存引用保护、归档及清理。 |
| `tests/persistence/test_session_request_storage.py` | 修改 | 验证普通格式拒收补充消息与分歧选择。 |
| `tests/smart_assistant/agents/test_agent_messages.py` | 新增 | 验证来源、按序投递、幂等与终态竞态。 |
| `tests/smart_assistant/agents/test_agent_models.py` | 新增 | 验证配置变更、窗口和跨服务并发。 |
| `tests/smart_assistant/agents/test_agent_resume.py` | 新增 | 验证指令路由、重复尝试、缺件、授权、额度和修改参数隔离。 |
| `tests/smart_assistant/agents/test_agent_runtime.py` | 修改 | 验证关闭委派后禁用集中修改，保留历史读取。 |
| `tests/smart_assistant/agents/test_agent_templates.py` | 新增 | 验证模板重载、收窄权限和兼容预设。 |
| `tests/ui/tools/smart_assistant/test_agent_binding.py` | 修改 | 检查开关、进行中和已完成调查的指令提示。 |
| `tests/ui/tools/smart_assistant/test_agent_project_review.py` | 新增 | 验证跨工程勾选、离页、撤销和会话切换。 |
| `tests/ui/tools/smart_assistant/test_agent_result_review.py` | 新增 | 验证审查窗口、冲突选择、实际回执与延迟回调。 |
| `tests/ui/tools/smart_assistant/test_confirmed_agent_edits.py` | 新增 | 验证批量确认、并发修改、拒绝、凭据与整组撤销。 |

## 验证

工作树基于 `414c111cebce1d854f8f01ff1c2993603b7ac7e0`。以下命令使用已有 uv 环境，UI 采用离屏测试。不同范围的复跑包含重复用例。

```powershell
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests/test_agent_delegation.py tests/smart_assistant/agents/test_agent_runtime.py tests/smart_assistant/test_native_tools.py tests/smart_assistant/test_request_protocol.py --basetemp=.tmp-ad58 -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/persistence/test_session_request_storage.py tests/persistence/test_assistant_attachment_cleanup.py tests/persistence/test_session_compatibility.py tests/application/assistant_requests/test_agent_recovery.py tests/application/assistant_requests/test_agent_findings.py tests/smart_assistant/agents/test_agent_messages.py --basetemp=.tmp-ad58-version -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/application/assistant_requests tests/application/assistant_context tests/application/assistant_agents tests/smart_assistant tests/infra tests/contracts/security/test_tool_schema_security.py tests/application/translation/test_ai_request_budget.py tests/persistence/test_session_request_storage.py tests/persistence/test_session_compatibility.py tests/persistence/v2/test_session_catalog_recovery.py tests/persistence/test_assistant_attachment_cleanup.py tests/bootstrap tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" --basetemp=.tmp-ad58-final -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant -m "not llm and not integration" --basetemp=.tmp-ad58-ui-final -q -rs --tb=short
uv run --offline --no-sync --no-cache pytest tests/smart_assistant/agents tests/application/assistant_requests/test_routing_results.py tests/application/assistant_requests/test_user_attachments.py tests/application/assistant_requests/test_control_results.py tests/ui/tools/smart_assistant/test_agent_binding.py tests/ui/tools/smart_assistant/test_agent_progress.py tests/ui/tools/smart_assistant/test_request_control_binding.py tests/ui/tools/smart_assistant/test_agent_journey.py tests/ui/tools/smart_assistant/test_confirmed_agent_edits.py tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_codebase_modularity_audit.py -m "not llm and not integration" --basetemp=.tmp-ad58-round -q -rs --tb=short
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
git diff --check -- src tests docs plans
```

- 首批委派与协议基线 78 通过。格式、恢复、归档清理、消息和建议组合 91 通过。
- 大范围后台回归 2,505 通过，1 跳过。Windows 不允许创建符号链接，WinError 1314。助手界面 576 通过，12 项被 `not llm and not integration` 筛除。两组共 3,081 通过。最后增补定向投递、回执和进度展示后，对受影响的路由、运行、界面、修改及模块职责复跑 177 通过，不与前述数字累加。
- 中间两次后台回归各发生一次空会话创建时的 `PERMISSION_DENIED`，一次小组复跑也出现相同症状。早期界面回归有两项撤销断言依赖词条顺序，改按完整测试目标逐项比对，另外三项为会话恢复或输入超时。一次带文件诊断的离屏运行有 6 个数据库初始化错误，沙箱拒绝将暂存文件重命名为工程数据库（WinError 5）。上述大组在允许文件重命名的环境中复跑通过。单独在临时目录连续创建 150 个单会话环境及 650 个双会话环境也均成功，间歇性权限错误的原因仍未确定。
- Ruff 检查和格式检查通过，覆盖 3,290 个文件。Git 空白检查通过。未提交或发布。

## 待验收

仅执行相关目录的离线测试，未执行全仓 pytest、真实模型调用、联网集成或物理多屏切换。两家适配器的自动测试不提供真实语义、延迟或费用数据。仍需实测并发默认值和成本对照，继续跟踪 Windows 会话创建时的偶发失败。依照 [S12 发布条件](../../../../plans/assistant-agent-delegation/plan.md#s12-release) 保持入口默认关闭。
