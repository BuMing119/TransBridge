# 外部 Agent 逐批翻译接入计划

2027-01-03 · **草稿** · [FR36 工作台](../../docs/requirements/workbench-python-api.md) · [FR5.4 任务入口](../../docs/requirements/codex-app-server.md) · [ADR-062](../../docs/adr/062-codex-app-server.md) · [14 项官方入口与验收](../../docs/dev/external-agent-integration.md)

## 目标与当前范围

用户在原版 Agent 中要求翻译。Agent 调工作台 SDK 启动一次业务任务，TB 每批调用本机原版程序，收到结果后负责校验、重试、候选、审阅和合入。面板 14 项，目前只开放 Codex。其余 13 项均须单独验证。保留现有 API 工作流。

- 桌面可以打开外部客户端。设置、AI 翻译窗口和预设不提供 Agent 选择、默认模型、账号管理或服务地址。启动客户端不切换服务。
- 工作台 SDK 的 `translation.preview` 和 `translation.start` 各自接受本次 `agent`。当前只接受 `"codex"`。两次调用使用相同参数，省略走已保存的 API。预览不启动模型。继续同一任务保留原执行途径，日志按实际返回记录模型。新任务不继承。
- 由 Agent 决定认证和模型。TB 可说明“这批以短句为主，适合快速模型、低推理或无推理”等偏好。包括 Flash 类模型在内的具体选择由原版程序决定。不得从偏好推导模型 ID、推理档位、付费方案或自动切换的账户。
- 本轮不增加领批、交批、通用聊天或代理接口。现有工作台调用范围、项目权限、会话隔离和合入冲突策略不变。独立术语与 FOMOD 暂不扩展 SDK 参数。

## 复用哪些接口

| 环节 | 代码位置 | 决策 |
|---|---|---|
| 启动 | [面板](../../src/transbridge/ui/shell/agent_connection_dialog.py)、[工具窗口](../../src/transbridge/ui/shell/tool_windows.py)、[工作区](../../src/transbridge/ui/coordinators/agent_setup.py) | 现在接受事件直接打开 Codex。开放第二个客户端前按稳定 ID 分派，启动、工作台、推理分别标明可用性。图标表只管显示。 |
| 业务调用 | [SDK 指南](../../src/transbridge/resources/codex/API.md)、[动作定义](../../src/transbridge/desktop_actions/translation_config.py)、[执行参数](../../src/transbridge/desktop_actions/execution/translation_options.py) | 沿用工作台动作。增加可用 Agent 时只扩展经过验证的 ID 集合。禁用或未知 ID 返回明确错误，不能接收自定义可执行文件、命令或认证材料。 |
| 任务路由 | [workflow_config](../../src/transbridge/config/workflow_service.py)、[工厂](../../src/transbridge/infra/llm_client.py) | 先应用工作流预设，再对任务副本选择客户端。API 配置不传给 Agent。第二个适配器落地后根据重复部分集中维护 ID、工厂和并发能力，运行时实例由任务持有。 |
| 逐批执行 | [LLMClient](../../src/transbridge/infra/llm_transport.py)、[批次](../../src/transbridge/ai_translator/translator/batch_runner.py)、[并发预算](../../src/transbridge/application/translation/ai_request_budget.py) | 复用 `chat`、`chat_stream`、`cancel`、`close`，沿用请求级推理意图。只有两个 CLI 确实共享启动、超时、取消逻辑时再抽取进程实现。厂商事件解析、认证判断和工具隔离留在各自适配器。 |
| 响应 | [结构化输出](../../src/transbridge/infra/llm_structured_outputs.py)、[业务约束 FR5.15](../../docs/requirements.md) | 传递原生业务 Schema，取最终回答，验证结构后交回原流程。JSON 事件流本身不能证明支持 Schema。日志可记录实际模型和用量，不能反向变成配置。 |

## 分步实施与验收

| 步骤 | 前置 | 交付与验收 |
|---|---|---|
| S01 面板和 Codex 基线（已改，离线验证） | 无 | 14 项、13 锁。移除全局选择和任务页开关。验证 API 设置往返、两次 SDK 调用互不继承、原任务继续、模型日志和隔离。 |
| S02 客户端启动和工作台 | S01 | 对首个候选用原版入口打开正确工作区，验证启动失败、取消、多窗口、会话过期、查询及预览。只开通已通过的能力。公共 SDK 指南与客户端启动说明分开维护。 |
| S03 先做一项协议验证 | S01，可与 S02 分开 | 优先验证 Antigravity 的原版 CLI。用合成词条确认身份来源、非交互适用范围、工具隔离、结构化响应和取消。若无法证实任一必要条件，保留工作台能力，继续验证 Claude Code 或 TRAE。保存版本和脱敏结论。 |
| S04 第二个逐批客户端 | S02、S03 通过的同一产品 | 增加单独的 `infra` 客户端、工厂映射、SDK 枚举与用例。正文经受支持的输入通道传递，分离诊断消息。停止或超时能结束对应子进程。两个任务并行互不串批。失败不转 API。 |
| S05 分产品放开 | S04 | 依[接入表](../../docs/dev/external-agent-integration.md)逐一复核。验证纯翻译、润色、严格校对、翻译内术语和结果合入。记录限额与未验证范围。单项失效只关闭对应能力。 |

## 验证、升级与回退

1. 用已有环境运行 `uv run --offline --no-sync --no-cache pytest tests/config/test_workflow_service.py tests/infra/test_codex_provider.py tests/desktop_actions/test_translation.py tests/ui/test_agent_connection.py tests/ui/tools/test_codex_task_service.py tests/integration/workbench_api/test_codex_workflow.py -q -m "not llm and not slow"`。每接入一项补齐对应的假进程转录、错误路径和任务级测试。
2. 正式放开前单独验证厂商版本、用量来源和授权范围。只在获得授权后进行可能产生用量的实机测试。进程或网络中断时区分未发出、明确失败和状态不明，避免对不明状态重复扣费。
3. 升级忽略旧 `llm.workflow_codex_model`，下次保存 LLM 设置时删除此键。原 API 及历史成果保留。依赖原全局选择的脚本应在预览和启动中显式传参。回退时关闭相应启动入口或拒绝该 ID，继续提供结果查询、审阅和合入，禁止将原请求静默改发 API。
