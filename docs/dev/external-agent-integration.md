# 外部 Agent 接入与验收规范

本文用于评估新客户端及其推理运行时（Harness）。[系统架构](ARCHITECTURE.md)说明当前调用路径。TB 管理翻译业务，Agent 可以操作工作台，Harness 可以提供模型推理。三项能力分别验收，允许分阶段支持。

## 先确定要接入的能力

| 能力 | 调用方向 | 通过条件 | 当前实现参考 |
|---|---|---|---|
| 一键启动 | TB → Agent 客户端 | 点击图标后打开正确的工作区和对话，用户无需复制命令。启动失败时有可操作的提示。 | [工作区准备](../../src/transbridge/ui/coordinators/agent_setup.py)、[Codex 启动](../../src/transbridge/ui/coordinators/codex_launch.py) |
| 业务操作 | Agent → 工作台 SDK → TB | 能核对目标、查询词条、发起任务、查看结果，并在授权范围内修改或撤销。 | [工作台需求 FR36](../requirements/workbench-python-api.md)、[SDK 指南](../../src/transbridge/resources/codex/API.md) |
| 文本推理 | TB 工作流 → Harness → 模型 | TB 可以按批提交独立请求，沿用已验证的认证方式，取回符合业务约定的结果并控制任务生命周期。 | [供应商需求 FR5.4](../requirements/codex-app-server.md)、[Codex App Server](../adr/062-codex-app-server.md) |

面板保留 14 项，目前仅 Codex 已接入，其余 13 项灰显带锁。[开发计划](../../plans/external-agent-integration/plan.md)列出实施顺序和改动位置。启动客户端不改变翻译服务。桌面新建任务使用已配置的 API。工作台发起方可通过本次参数调用已接入的原版 Agent。

## 逐批入口核对表

2027-01-03 按面板顺序整理。下列命令为官方入口示意，省略业务输入及部分参数。除 Codex 的 TB 实现和离线回归外，其余均为文档候选，未经 TB 实机验证。登录和已有 API 均指对应原版运行时自己持有的配置。支持非交互命令不自动说明某种订阅适合连续翻译。

| Agent | 官方程序入口 | 认证依据与下一步 |
|---|---|---|
| Codex | [`codex app-server --stdio`](https://developers.openai.com/codex/app-server/) | 已接入。仅接受本机 [ChatGPT 登录](https://developers.openai.com/codex/auth/)。核验隔离临时线程，使用 `turn/start.outputSchema`。此次改动未发起实际模型请求。 |
| Claude Code | [`claude -p --json-schema … --output-format json`](https://code.claude.com/docs/en/cli-reference) | 区分原版 CLI 登录和已有 API。验证 `--tools ""`、严格 MCP、禁用会话持久化及钩子隔离。按[使用说明](https://code.claude.com/docs/en/legal-and-compliance)核对订阅适用范围。 |
| Antigravity | [`agy -p --output-format json --json-schema …`](https://antigravity.google/docs/cli/headless/) | 官方支持非交互调用、已登录 CLI 和结构化结果。先验证主进程能否完整禁用工具、插件与历史。[子 Agent 的工具选项](https://antigravity.google/docs/subagents/?tab=cli)不足以证明主进程隔离。依据 [FAQ](https://antigravity.google/docs/faq/)核对 TB 逐批调用场景，禁止做通用模型代理。 |
| DeepSeek Harness | [`dsh --profile headless --json`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) | 默认忽略 GUI 登录与保存的密钥。核实官方配置补丁能否由程序自己恢复认证，同时禁用代码执行并约束输出。 |
| OpenCode | [`opencode run --standalone --format json`](https://opencode.ai/docs/cli/commands/) | [已配置的提供方](https://opencode.ai/docs/cli/providers/)决定登录或 API。对照 [SDK 结构化输出](https://opencode.ai/changelog/v1.1.60)，验证独立运行、插件隔离及 Schema 的实际实现。 |
| WorkBuddy | [CodeBuddy CLI 的 `codebuddy -p --json-schema …`](https://www.workbuddy.cn/docs/cli/cli-reference) | [CLI 示例](https://www.workbuddy.cn/docs/cli/sdk-demos)可验证登录或 API。先确认 WorkBuddy 与 CLI 的身份、额度是否互通，再测禁用工具和 MCP。 |
| Kimi Code | [`kimi -p --output-format stream-json`](https://www.kimi.com/code/docs/en/kimi-code-cli/reference/kimi-command.html) | [订阅规范](https://www.kimi.com/code/docs/kimi-code/community-guidelines.html)明确排除脚本批量执行。保留工作台接入，逐批推理只评估已获允许的 API 路径和原生 Schema。 |
| GitHub Copilot | [`copilot -p --output-format json`](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference) | [CLI 认证](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli)按登录或自带 API 分开验证。检查组织策略、工具禁用和业务 Schema，分离 JSONL 最终消息。 |
| Cursor | [旧入口与产品变更](https://grok.com/news/cursor-is-now-grok-build)、[`grok -p --output-format json`](https://docs.grok.com/build/cli/headless-scripting) | 对照旧 `agent -p` 和新版安装，分别验证程序身份、登录与额度。不能仅凭可执行文件同名或历史订阅判断，另测工具与 Schema。 |
| TRAE | [`traecli exec --ephemeral --json --output-schema …`](https://docs.trae.cn/cli_non-interactive-execution?lang=zh) | [登录方式](https://docs.trae.cn/cli_get-started-with-trae-cli?lang=zh)区分个人账号和企业令牌，实测已登录后台运行及工具隔离。 |
| Qwen Code | [`qwen -p --output-format json --json-schema …`](https://qwenlm.github.io/qwen-code-docs/en/users/features/headless/) | [Plus、Pro 或已有 API](https://qwenlm.github.io/qwen-code-docs/zh/users/overview/)分别验收。`--safe-mode` 和工具调用上限仍需核验是否真正移除工具能力。 |
| Qoder | [`qoder -p --tools "" --strict-mcp-config --output-format json`](https://docs.qoder.com/cli/cli-reference) | 核对 Qoder 登录或[自配模型](https://docs.qoder.com/zh/cli/custom-models)在对应账户下的可用性，验证业务 Schema 和无持久会话。 |
| MiMo Code | [`mimo run --format json`](https://mimo.xiaomi.com/mimocode/cli-options) | [现有认证与按量 API](https://mimo.mi.com/docs/zh-CN/integration/mimo-code)分开验证。核实 [Token Plan](https://mimo.mi.com/docs/zh-CN/tokenplan)对目标用途的约束及工具、Schema 支持。 |
| MiniMax Code | [`mcode exec --mode lightweight`](https://github.com/MiniMax-AI/minimax-code) | 轻量模式可优先验证账户或自配 API。[SDK](https://github.com/MiniMax-AI/minimax-code/blob/main/packages/code-sdk/README.md)目前缺少 `outputSchema`，核实 CLI 原生约束和 [M Plan](https://platform.minimax.io/docs/m-plan/faq)适用范围。 |


## 评估会员和已有 API

先确定产品版本、平台、地区、账号方案和程序实际调用的入口。对同一产品的桌面端、CLI、SDK 和本地服务分别核实下列问题。

1. **谁发送请求？** 区分用户直接操作客户端、用户在终端运行脚本、TB 在后台逐批请求文本。核对厂商是否支持目标场景，包括非交互、批量任务及通过其他软件调用的限制。
2. **哪种身份生效？** 分别记录会员额度、按量积分和在 Harness 内已配置的 API。确认所用入口能否沿用本机登录或配置，是否需要另外开通服务，哪种凭据优先，以及超额时是否会自动付费。重新在 TB 填一次密钥属于单独配置 API。
3. **有什么证据？** 为每条路径附官方文档、版本和验证日期，分别标记文档支持、实机验证、受限或待确认。能登录、能输出 JSON、支持 ACP 或 MCP 都无法单独证明会员可用于 TB 的批量推理。用量来源未核实时，保留待确认结论。

复用认证时由 Harness 管理凭据。TB 不读取登录文件，不复制令牌或导入客户端的密钥。登录失效、权限不足、额度耗尽或服务不可用时，明确报告原因，禁止静默切换到另一个计费途径。

## 工作台操作验收

- **从两处启动。** 在空窗口和已有工程中分别打开客户端。核对工作区、目标窗口和用户确认步骤。取消或启动失败不影响已有连接，启动前后翻译供应商保持不变。
- **核对操作对象。** 同名工程、多窗口、切换版本和过期引用分别验证。跨会话读取、撤销、合入或取消其他会话的任务应被拒绝。
- **区分定向编辑与批量任务。** 用少量指定词条验证查询、修改、冲突拒绝和撤销。`translation.config` 只描述已存 API 与业务配置。批量翻译与校对用 `translation.preview` 预览，再用 `translation.start` 启动。若要求本机 Codex，两次都传 `agent="codex"`。预览不调用翻译模型。跟踪任务到成果保存与合入，不用脚本逐批改写词条代替正式任务。

## Harness 推理验收

从[客户端接口](../../src/transbridge/infra/llm_transport.py)和[工厂](../../src/transbridge/infra/llm_client.py)接入。服务、子进程、SDK 或非交互式 CLI 均可评估。按以下场景核实实际行为，记录与现有工作流的差异。

| 检查项 | 可复现的验收场景 |
|---|---|
| 身份和选择 | 分别测试无登录、已有登录和已有 API 的环境。Agent 自选模型、推理与认证，TB 只说明任务偏好。设置、桌面翻译页和预设不提供 Agent 选择。日志可记录实际模型，继续原任务沿用执行途径，新建任务不读历史偏好。 |
| 请求隔离 | 连续两批使用不同的合成词条。在第一批放入可识别的测试标记，核对第二批请求不继承历史、工具、项目指令或无关资料。验证纯文本推理不能执行命令、访问工程文件或调用工作台。仅在提示中要求模型禁用工具不足以证明隔离。 |
| 结构化结果 | 通过原生接口传递业务 JSON Schema，验证最终响应与条目身份、占位符和必填字段。注入缺项、错误结构、重复片段和截断结果。进度、思考过程和未完成的流式片段不能作为译文提交。 |
| 任务控制 | 核对并发上限、排队取消、在途停止、超时、断连和资源释放。两个任务同时运行时取消其一，另一个仍能完成。拒收迟到结果，已发出但状态未知的请求不自动重放。 |
| 业务一致性 | 用同一合成样本从桌面和 SDK 发起任务。对照术语生效顺序、分批、失败恢复、候选保存、审阅、合入和手改保护。已宣称支持的翻译、润色、严格校对、术语及 FOMOD 场景分别验证。 |

并发上限、协议字段和进程复用策略由具体适配器确定。例如 Codex 允许复用健康进程，每次请求新建无工具临时线程，每个任务的模型请求并发上限为用户设置与 2 的较小值。详见 [ADR-062](../adr/062-codex-app-server.md)。

## 交叉验证与交付

| 发起方式 | 任务的供应商 | 预期的批次去向 |
|---|---|---|
| 桌面新建任务 | 已配置的 API | 只使用 API，不启动 Agent |
| 在 Codex 对话里发起，省略 `agent` | 已配置的 API | 批次由该 API 处理，打开对话不会改选供应商 |
| 在 Codex 对话里传 `agent="codex"` | Codex (ChatGPT) | App Server 使用独立线程，翻译批次不进入用户对话 |

新增适配时，按已支持的组合替换表中的客户端或供应商。先用模拟响应和合成工程检查请求去向，再单独记录实机联调和实际用量证据。可参考[供应商选择测试](../../tests/config/test_workflow_service.py)、[隔离测试](../../tests/infra/test_codex_provider.py)和[工作台集成测试](../../tests/integration/workbench_api/test_codex_workflow.py)。

交付说明逐项列出启动、业务操作、文本推理的支持情况，注明实际使用的入口、已核实的额度来源、限制以及未验证的场景。调研和测试记录不得包含凭据、连接命令或用户翻译内容。
