# Codex App Server　普通翻译与业务工作流

2027-01-02 · **草稿** · [FR5.4.1～2 需求与验收](../../docs/requirements/codex-app-server.md) · [ADR-062 提议](../../docs/adr/062-codex-app-server.md)

S01～S10 记录早期交付。原全局 Codex 供应商、模型列表和推理档位选择已由[外部 Agent 接入计划](../external-agent-integration/plan.md)取代。当前通过工作台 SDK 单次请求本机 Codex，设置和桌面新建任务只提供 API。

## S01　从本机登录获取可用模型

- 在 `infra/codex_app_server/{discovery,rpc,isolation,session}.py` 实现桌面版优先发现、stdio 生命周期、身份检查、模型分页和无工具临时线程验证。独立版仅在缺失、启动或协议不兼容时尝试。
- 用 `tests/infra/test_codex_discovery.py`、`test_codex_rpc.py` 和 `test_codex_provider.py` 验证 PATH 正反顺序、没有桌面包、异常退出、超时、凭据隔离和禁止付费回退。

## S02　通过现有翻译流程获取干净的回答

- 依赖 S01。在 `client.py` 和 `output.py` 实现文本客户端与事件归属。接入工厂、请求级思考意图、共用预算和任务停止信号。复用现有结构化协议和 `AutoTranslator`。
- `tests/infra/test_codex_output.py`、`test_codex_provider.py` 覆盖错序、重复、取消、并发与回调异常。`tests/ai_translator/test_codex_translation_pipeline.py` 覆盖正式术语冻结、动态术语刷新、Quest 依赖、拆批恢复和校对。

## S03　从任务窗口启动和继续

- 依赖 S01、S02。翻译窗口显示已选供应商及模型。预检只对 Codex 免除翻译 API Key，任务配置冻结时去掉翻译密钥和地址，共用并发上限为 2。恢复原任务沿用模型。
- `tests/ui/tools/test_codex_task_service.py` 检查任务摘要、预检、设置变更和恢复。使用 `tests/integration/translation/test_codex_live.py` 仅对合成句进行显式联调。回归 API 路径、智能助手和 FR36。

## 第一阶段进度与回退

- [x] 核对本机两份 CLI 协议及任务边界。
- [x] S01～S03 已接入开发版。桌面版完成合成句联调和离屏模型发现。
- [x] 扩展回归 5765 项通过，已记录[实现、联调与限制](../../docs/changelogs/codex-app-server/story-01-to-03/2027-01-02-001-translation.md)。

可切回原供应商，不改变已有设置。旧 CLI 无法确认工具隔离时拒绝调用。子进程复用与故障边界按 S10 验收。

## 第二阶段　复用原有工作流

S04 依赖 S01～S03，S05～S07 使用 S04 的配置契约并可分别验收。S08 已按 S09 撤回。

| Story | 实施与验收 |
|---|---|
| S04　统一选择 | 在 `config/workflow_service.py` 解析全局选择，`ui/settings/ai_service_page.py` 异步获取模型。测试 API 往返、无密钥、失效模型、取消和旧任务签名 |
| S05　翻译与校对 | 在 `ui/tools/ai_translator/config_presenter.py` 和 `smart_assistant/tools/translation_options.py` 按同一配置准备任务。验证全模式切换、恢复、具名预设及严格校对各阶段 |
| S06　术语 | 在 `bootstrap/terminology_model.py` 统一准备模型。验证抽取缓存、定位、冲突初判、取消和仅规则模式 |
| S07　FOMOD | 在 `fomod/pipeline.py` 冻结服务，`xml_translation.py` 适配字段协议。合成安装包验证插件与安装界面、复用和失败项重试 |
| S08　Nexus（已撤回） | 原发布流程不依赖模型，保持本地日志草稿与模板预览 |

- [x] 当时的真实联调与 13288 项离线回归见[第二阶段增量与验证记录](../../docs/changelogs/codex-app-server/story-04-to-08/2027-01-02-001-workflows.md)。

## S09　只在原有供应商入口选择模型

- [x] 合并设置页选择，Codex 时隐藏 API 凭据和地址。验证后台列模型、切换、取消、重试、空结果、保存和重新打开。
- [x] 恢复任务窗口的只读摘要和统一设置入口。验证切换供应商后草稿、在途和恢复任务的模型归属。保留旧设置格式和 API 服务。
- [x] 撤回 S08 的按钮、专用推理及测试，回归 Nexus 原有编辑和发布流程。
- [x] 核对中英文使用说明、FR5.4.2、FR37.8 和 ADR-062，记录[变更与验证](../../docs/changelogs/codex-app-server/story-09/2027-01-02-001-provider.md)。

## S10　复用进程、独立上下文与实时日志

沿用 S09 的供应商入口和配置。以下步骤不改业务调度、术语生效顺序、API 计费路径或历史任务格式。

- [x] 在 `infra/codex_app_server/` 的 `client.py`、`session.py`、`rpc.py` 与新增的 `pool.py` 实现独占连接复用。验证新线程、退出、超时、取消、异常恢复和迟到通知，不重发已开始的轮次。
- [x] 将推理能力判断独立到 `model.py`。校验直接回答、低强度与继承各自选择，更新模型提示和双语说明。
- [x] 在 `infra/codex_workflow_log.py` 接入原桌面任务日志通道。验证分片在完成前可见、凭据保护、失败标记和完成去重，保持校验及写回边界。
- [x] 完成离线回归及本机合成数据实测，核对进程数、线程身份、实际推理档位、任务日志、并发与术语时序，见[增量与验证记录](../../docs/changelogs/codex-app-server/story-10/2027-01-02-001-reuse.md)。复用出现故障时淘汰该连接，下次请求再建立新进程。
