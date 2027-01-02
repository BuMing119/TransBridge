# 方案索引 (Plans Index)

[当前待办与验收清单](../docs/MEMO.md) · [需求正文](../docs/requirements.md) · [交付记录](../docs/changelogs/INDEX.md)

## [外部 Agent 逐批翻译接入](external-agent-integration/plan.md)（2027-01-03，草稿）

面板保留 14 项。当前只有 Codex 已接通。桌面任务使用 API，工作台 SDK 支持按次指定本机 Codex。见[官方入口与验收](../docs/dev/external-agent-integration.md)和 [ADR-062](../docs/adr/062-codex-app-server.md)。

## [内置智能助手退役](retire-smart-assistant/plan.md)（2027-01-02）

工作台 SDK 通过桌面业务动作执行请求，独立模型推理与 MCP 查询保留。[第四阶段](retire-smart-assistant/plan.md)提供 14 项外部 Agent 图标选择器，保留 Codex 一键启动。下列原助手计划及实施记录均为历史资料，未验项随功能退役。见 [ADR-063](../docs/adr/063-retire-smart-assistant.md) 和[前三阶段交付记录](../docs/changelogs/retire-smart-assistant/2027-01-02-001-desktop-and-sdk.md)。

## 智能助手历史计划（2026-12-25）

- [对话简化与共享模型预设](assistant-conversation-interaction/plan.md)对应 [FR7.18](../docs/requirements.md#fr7-18)、[FR7.19](../docs/requirements.md#fr7-19) 和 [ADR-058](../docs/adr/058-assistant-conversation-interaction.md)。
- [动态委派](assistant-agent-delegation/plan.md)及 [S12 五项离线检查](../docs/test-reports/desktop-assistant-and-local-logs-2026-12-26.md)。
- [助手工具复用桌面功能](assistant-shared-business-tools/plan.md) S1 至 S5 已验收。任务控制与成果、配置与术语、文件登记、译文导入和正式写回均已对照桌面入口。[最终记录](../docs/changelogs/assistant-shared-business-tools/story-05/2026-11-22-005-final-registry-acceptance.md)列出 63 个工具及其参数。
- [助手自动长期记忆](assistant-durable-memory/plan.md)未实施。[FR31](../docs/requirements.md#fr31-assistant-memory)及 [ADR-042](../docs/adr/042-assistant-durable-memory.md) 只作追溯。

## 近期实施与验收

- [Codex App Server](codex-app-server/plan.md)（草稿，[S10 进程复用、请求隔离、实时日志与推理档位已完成本机验证](../docs/changelogs/codex-app-server/story-10/2027-01-02-001-reuse.md)）。[供应商需求与验收](../docs/requirements/codex-app-server.md) · [ADR-062 提议](../docs/adr/062-codex-app-server.md)。

- [Nexus Mods 原版跟踪与汉化发布](nexus-mods-integration/plan.md)（草稿，已实现并离线验证 28/28）。[FR37 需求与验收](../docs/requirements/nexus-mods-integration.md) · [ADR-061 提议](../docs/adr/061-nexus-mods-integration.md) · [桌面界面改版](../docs/changelogs/nexus-mods-integration/story-01-to-27/2027-01-01-002-desktop-ui.md)。[S28 审校与发布](../docs/changelogs/nexus-mods-integration/story-28/2027-01-01-001-fomod-review.md)已通过离线验收。真实联调和发行待验。

- [用 Python 控制运行中的翻译工作台](workbench-python-api/plan.md)（草稿，Windows 主工作台已接入）。[FR36 需求与验收](../docs/requirements/workbench-python-api.md) · [ADR-060 提议](../docs/adr/060-workbench-python-api.md)。覆盖独立 Python SDK、整份文件读取、视图控制、直接写入和保留手改的撤销。S13～S16 跟踪 Codex 调用的 FOMOD 和 Nexus 操作。S17～S23 跟踪共享工作区、批量翻译、文件、词典、ParaTranz 与[业务覆盖验收](workbench-python-api/coverage.md)。S24 跟踪窗口会话与工程、翻译版本导航。S25 跟踪从 Codex 自动启动和连接 TB。干净安装环境待验收。

- [FOMOD 增量汉化与成品审校](fomod-incremental-translation/plan.md)（草稿，S01～S11 已接入，S12 大包基准已完成，真实安装待验）。覆盖旧译继承、安装选项对齐、三方增量、集中审校与局部重试。

- [全软件交互简化与本地排障日志](desktop-interaction-and-logging/plan.md)（2026-12-25）。[FR35](../docs/requirements/desktop-interaction-and-logging.md) 独立立项，[ADR-059](../docs/adr/059-desktop-interaction-and-logging.md) 提议，S01～S10 已接入开发版，S11 离线复查完成，待跨平台实机验收。

- [热点模块职责复审](hotspot-modularity-governance/plan.md)（2026-12-11）。S01～S19 已实施并完成[联合复验](../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-11-003-full-library.md)。

- [translation-memory（词典 UX 模式重构：S14～S18）](translation-memory/plan.md#词典-ux-模式重构计划s14s18已实现)：对应已确认的[翻译词典 UX 模式重构需求](../docs/requirements/dictionary-ux-overhaul.md)，S14～S18 共 5 个 Story（5/5 已实现），覆盖套用分级阶段（路线 A）、排除有疑问入库与 SQLite Schema v4（废除旧库）、手动弹窗反馈、通用设置「术语库 / 翻译词典」拆分与主库外部导入、统一双视图只读搜索窗口及 FOMOD 对齐 Schema v4 精确匹配，见[交付记录](../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)及[主库导入与 FOMOD 词典快照修复](../docs/changelogs/translation-memory/story-14-to-18/2026-12-11-006-main-import-and-fomod-snapshot.md)。

- [paratranz-openapi-070](paratranz-openapi-070/plan.md)：ParaTranz 0.7.0 接口、导出状态、HTTP 错误与分页。实现与复验证据见[增量记录](../docs/changelogs/paratranz-openapi-070/story-01-to-03/2026-11-16-001-openapi-070.md)。

## 各功能实施记录

- [terminology-workbench-ux-overhaul](terminology-workbench-ux-overhaul/plan.md)：项目术语工作台内容优先 UX 重构与视觉/零布局偏移统一（S01～S03 已完成；`tests/ui/tools/terminology` 与视觉一致性测试 360 passed，Ruff 与格式检查通过，见[增量记录](../docs/changelogs/terminology-workbench-ux-overhaul/story-01-to-03/2026-12-07-001-content-first-terminology-workbench.md)）。[草稿筛选栏窄屏修复](../docs/changelogs/terminology-workbench-ux-overhaul/story-01-to-03/2026-12-11-003-draft-filter-wrapping.md)。

- [paratranz-panel-ui-polish](paratranz-panel-ui-polish/plan.md)：S01～S03 已实现并完成 QA（视觉统一与列宽/导出修复、导航与统一分页、列表卡片化/概览多段进度/术语搜索/文件跳转），371 项 ParaTranz 与视觉壳回归、3 项样式表测试及 Ruff 检查通过，见[增量记录](../docs/changelogs/paratranz-panel-ui-polish/story-01-to-03/2026-12-02-001-paratranz-panel-ui-polish.md)。

- [简易模式文件工作台](file-desk/plan.md) S01 至 S04 已实现。[开始页与模式切换](../docs/changelogs/file-desk/story-04/2026-12-01-001-start-page-and-mode-switch.md)记录标准开始页、共享参考选择和返回原页面的验证。

- [project-text-encoding S14](project-text-encoding/plan.md#s14对话目录重建遵循快照读取事实2026-11-20)：对话目录重建已复用 `snapshot_read_options()`，保持快照编码、语言及策略；加载专项 23 passed，索引/来源发布/后台交付组 42 passed，全仓 Ruff/格式通过。范围及证据见[增量记录](../docs/changelogs/project-text-encoding/story-14-dialogue-snapshot-reading/2026-11-20-001-dialogue-catalog-read-facts.md)（2026-11-20）。

- [project-text-encoding S13](project-text-encoding/plan.md#s13xt-windows-码页优先与旧库降级2026-11-20)：XT 原生码页优先、旧库降级和版本化来源事实已实现；解析/I-O/项目组 1503 passed、3 skipped，迁移/FOMOD 71 passed，全仓 Ruff/格式通过。实际用户 ESP / XT 可执行程序未联验，见[增量记录](../docs/changelogs/project-text-encoding/story-13-xt-native-reading/2026-11-20-001-xt-windows-reading-and-legacy-fallback.md)（2026-11-20）。

- [project-text-encoding](project-text-encoding/plan.md)：S07～S12 本地实现与相关 QA 完成；语言备用、历史读取事实、全量严格输出和复用来源更新。真实两插件及 20,075 条目项目副本通过；入口 656 passed，I/O 广域 1384 passed/1 skipped/1 failed（spy 修后该文件 11 passed），项目最终 381 passed/1 skipped/7 deselected，五项既有失败已基线复证。全仓 Ruff/格式通过，ADR 保持提议，范围限制见[本轮记录](../docs/changelogs/project-text-encoding/story-07-to-12/2026-11-14-001-language-reading-legacy-compatibility.md)（2026-11-14）。[S08 插件读取兼容性修复](../docs/changelogs/project-text-encoding/story-07-to-12/2026-11-19-002-plugin-inline-reading-compatibility.md)已完成，103 项相关回归通过，实际用户 ESP 尚未复测（2026-11-19）。

- [terminology-localization-profiles S18 按需询问修订](terminology-localization-profiles/plan.md#story-18版本隔离的持久定位缓存与编辑失效2026-11-13)：开发、QA、记录完成；启动不弹窗，仅首次实际需要模型补充缓存时询问，每次运行最多一次；150 项相关回归通过。见 [增量记录](../docs/changelogs/terminology-localization-profiles/story-18-alignment-cache/2026-11-13-002-on-demand-consent.md)（2026-11-13）。

- [terminology-localization-profiles S18](terminology-localization-profiles/plan.md#story-18版本隔离的持久定位缓存与编辑失效2026-11-13)：版本隔离的确定判断持久缓存、本地实现及独立审查修复完成；454 项联合及额外 6 项 publication 回归共 460 项不同测试通过，全仓 Ruff、2,644 个文件格式检查及五轮合成性能验证完成。实际提交的正文变化清本版本本词条全部判断，代数阻止撤销及迟到请求复活缓存；新建/复制/另存版本初始空，AI 禁用仍可后台仅缓存预热。项目库使用可选完整扩展，旧程序不能直接打开扩展原生库，交换导出/导入自动剥离缓存保持格式兼容。设计契约保持草稿，性能不是 GUI 端到端测量；见 [S18 增量](../docs/changelogs/terminology-localization-profiles/story-18-alignment-cache/2026-11-13-001-variant-cache.md)（2026-11-13）。

- [terminology-localization-profiles S17](terminology-localization-profiles/plan.md#story-17计数分流与可选双语位置判断2026-11-13)：计数与包含关系快速分流、冻结判断供预览/保存/导出复用；首版 247 项联合回归与 20,075 条只读验证完成，7,470 条旧名候选中 84 条需模型。运行内一次选择、可记住允许/拒绝并自动定位的追加修订已本地实现；267 项术语、31 项生命周期/项目创建及 35 项菜单等回归合并运行 333 项通过，全仓 Ruff 与 2,631 个文件格式检查通过。设置菜单可更改记住的选择或恢复按需询问。设计契约保持草稿，未测真实模型精度。见 [首版增量](../docs/changelogs/terminology-localization-profiles/story-17-occurrence-alignment/2026-11-13-001-counted-alignment.md)、[启动自动定位增量](../docs/changelogs/terminology-localization-profiles/story-17-occurrence-alignment/2026-11-13-002-startup-auto-alignment.md)（2026-11-13）。

- [terminology-localization-profiles S14](terminology-localization-profiles/plan.md#story-14导出方案的译文差异与-excel2026-11-13)：多方案译文差异查看、完整文本详情与 Excel 双工作表；本地实现和 68 项回归完成，见 [增量](../docs/changelogs/terminology-localization-profiles/story-14-scheme-comparison/2026-11-13-001-scheme-comparison.md)（2026-11-13）。

- [llm-provider-compatibility](llm-provider-compatibility/plan.md)：S01～S03 本地完成；Anthropic 自动预算/地址/推理/缓存、OpenAI 隐式策略；翻译 1097、助手 1174、基础设施/配置 362、UI 67 项回归及 Ruff/格式通过，真实 API 未测，见 [增量](../docs/changelogs/llm-provider-compatibility/story-01-to-03/2026-11-12-001-provider-request-compatibility.md)（2026-11-12）。

- [project-storage-redesign](project-storage-redesign/plan.md)：FR32/S01～S10 本地实现与相关回归完成；[工作台完整滚动与当前来源驻留](../docs/changelogs/project-storage-redesign/story-04/2026-11-09-002-resident-workbench-source.md)已验证，[S11 来源路径保存与按需定位](../docs/changelogs/project-storage-redesign/story-11-source-references/2026-11-13-001-persist-and-resolve-source-paths.md)完成，804 项通过、2 项基线失败排除。项目 SQLite、独立任务、不保存插件、来源路径按需引用、旧格式拒绝。100k/80 来源首屏中位 103ms、单条保存 80ms；三项既有失败、全范围成本和冷缓存限制见[实施记录](../docs/changelogs/project-storage-redesign/story-01-to-10/2026-11-09-001-translation-project-store.md)（2026-11-09）。

- [app-update](app-update/plan.md)：S01～S03 本地完成；一键下载、保存退出、自动安装与重启，70 项聚焦回归、3 项实际隔离安装通过；扩大 151 通过/1 项既有环境版本失败，Ruff/格式通过，见 [S03 增量](../docs/changelogs/app-update/story-03/2026-11-11-001-automatic-install-and-restart.md)（2026-11-11）。

- [file-io-dialogs](file-io-dialogs/plan.md)：S01～S06 本地完成；独立导入/导出、固定布局打开文件与多格式建项，建项支持多译文文件自动匹配及冲突保护。[S06 原插件写回与同名副本导出](../docs/changelogs/file-io-dialogs/story-06/2026-11-14-001-plugin-copy-export.md)完成，1465 通过/1 项系统能力跳过。[导出窗口归属与布局稳定](../docs/changelogs/file-io-dialogs/story-06/2026-11-14-002-export-window-stability.md)跟进完成，543 项回归、11 项最终布局复验及全仓 Ruff/格式通过。S05 最终联合 240 通过/7 项既有失败排除；旧存储测试差异和此前验证见计划及记录。

- [eet-integration](eet-integration/plan.md)：EET v3 Classique/BDD 正式来源、工程重开、迁移、GUI/助手原格式写回；本地实现与相关验证完成，保持实验性，最终证据见计划及 [ADR-053](../docs/adr/053-eet-binary-io-integration.md)。

- [sst-integration](sst-integration/plan.md)：完整 SSU8/SSU9 来源与写回、插件新建 SSU9、单个/批量 GUI 与助手流程；本地实现，保持实验性，验证与限制见计划。

- [project-self-contained-storage](project-self-contained-storage/plan.md)：历史方案，插件留存与旧工程升级已由 [FR32](../docs/requirements/project-storage-redesign.md) 取代。S01～S04 当时已实现并完成相关 QA；schema 5 来源捕获状态、部分保存反馈与导航、归档及换源备份依赖闭包。S01～S03 单次联合 999 通过、1 项环境跳过，见[原增量](../docs/changelogs/project-self-contained-storage/story-01-to-03/2026-11-03-001-self-contained-project-storage.md)；S04 最终聚焦 50 通过，广域 1158 通过/4 失败/1 跳过（一次权限失败复跑通过，其余既有断言/硬链接环境失败），全库 Ruff/2349 文件格式通过，见[恢复增量](../docs/changelogs/project-self-contained-storage/story-04/2026-11-03-001-automatic-source-content-repair.md)和 [ADR-051](../docs/adr/051-self-contained-project-storage.md)（2026-11-03）。

- [application-preflight](application-preflight/plan.md)：S01～S10 本地实现、相关验证与清理完成；S10 写回输入清单、批量补充、明确部分范围和验证限制见[S10 增量](../docs/changelogs/application-preflight/story-10/2026-10-29-001-batch-source-inputs.md)。助手原请求恢复见[增量 003](../docs/changelogs/application-preflight/story-09/2026-10-29-003-assistant-source-inputs.md)，无损物化、桌面范围和两项既有合同失败见[增量 002](../docs/changelogs/application-preflight/story-05-to-08/2026-10-28-002-on-demand-source-inputs.md)。历史证据与 [ADR-050](../docs/adr/050-application-preflight-and-optional-source-reference.md) 提议标签保留（2026-10-29）。

- [固定任务输入与独立成果](task-result-lifecycle/plan.md)已实现。第九轮的来源恢复与性能数据见[历史记录](../docs/changelogs/task-result-lifecycle/story-01-to-05/2026-10-26-010-durable-source-restoration.md)。[FR32](project-storage-redesign/plan.md) 已采用独立任务存储，取消旧包自动升级。

- [ai-project-concurrency / 默认 100 并发](ai-project-concurrency/concurrency-100-plan.md)：S19～S23 已实现，默认/界面统一、有界日志、增量解析/检测及五轮高并发对照完成；1,457 项通过，7 项旧失败排除。全库 lint 和极快流响应的 UI 延迟限制见交付记录（2026-10-25）。

- [AI 任务恢复](ai-task-recovery/plan.md) S1～S5 已实现并通过本地回归。翻译、混合及后处理阶段支持接续，旧任务沿用计划所列兼容范围。真实模型未调用。

- [ai-project-concurrency](ai-project-concurrency/plan.md)：S14～S16 已完成术语快照复用、增量检查点和 GUI 最新状态轮询，1901 项相关回归及五轮大样本对照通过，详见[响应性计划](ai-project-concurrency/progress-responsiveness-plan.md)和[增量记录](../docs/changelogs/ai-project-concurrency/story-14-to-16/2026-10-24-001-progress-responsiveness.md)。S11～S13 已完成术语参考化、AI 综合校对、后台报告及 Excel 标注，1849 项扩大回归和最后 339 项兼容矩阵通过（范围有重叠），详见 [实施计划](ai-project-concurrency/terminology-advisory-plan.md)及[增量记录](../docs/changelogs/ai-project-concurrency/story-11-to-13/2026-10-24-001-terminology-advisory-review.md)。S01～S06、启动卡顿及并发进度展示修复本地完成；S10 已改为剩余名称模型请求前先写任务草稿，接续后处理和项目参考差异评估。S10 专项 107 项、来源集成 108 项、后端 830 项通过，扩大 UI 回归及并发工作线检查限制见 [QA](../docs/test-reports/ai-name-immediate-reuse-qa-2026-10-24.md)；S07～S09 已完成启动、结果与辅助窗口后台化，1846 项相关回归通过，2 项既有布局失败排除，见 [生命周期记录](../docs/changelogs/ai-project-concurrency/story-07-to-09/2026-10-24-001-background-lifecycle.md)；已修复真实配置启动时复制 RLock 失败，291 项相关回归通过，见 [配置快照记录](../docs/changelogs/ai-project-concurrency/story-07-to-09/2026-10-24-002-launch-config-snapshot.md)。名称发布自身写入误判外部修改已修复，893 项回归通过，见 [原生术语往返记录](../docs/changelogs/ai-project-concurrency/story-05/2026-10-24-004-native-term-roundtrip.md)。见 [S10 增量](../docs/changelogs/ai-project-concurrency/story-10/2026-10-24-001-immediate-name-draft-reuse.md)、[响应修复记录](../docs/changelogs/ai-project-concurrency/story-06/2026-10-24-001-ui-feedback-and-term-lookup.md)与 [ADR-048](../docs/adr/048-ai-project-concurrency-and-terms.md)（2026-10-24）。

- [paratranz-categorized-upload](paratranz-categorized-upload/plan.md)：S04 统一入口先选上传方式，插件与文件支持批量勾选，回执区分已更新和无变化。300 项相关回归及 Ruff 检查通过，见 [S04 增量](../docs/changelogs/paratranz-categorized-upload/story-01-to-05/2026-11-23-003-upload-selection-and-progress.md)（2026-11-23）。S31 达到 50 文件生成新压缩包下载已完成本地验证，见 [S31 增量](../docs/changelogs/paratranz-categorized-upload/story-31/2026-11-03-001-fresh-archive-download.md)。S30 至 S26 的历史验证见对应 Story 记录。

- [plugin-drop-project-choice](plugin-drop-project-choice/plan.md)：S01～S02 本地实现与验证完成；插件拖放按当前工程选择新建/加入，重复提示、未保存内容保护及失败恢复。扩大回归 324 通过、1 跳过、1 项范围外同步断言失败；见[增量记录](../docs/changelogs/plugin-drop-project-choice/story-01-to-02/2026-10-23-001-plugin-drop-project-choice.md)（2026-10-23）。

- [工程打开性能](project-open-performance/plan.md) S01～S09 已完成。[原方案的测量](../docs/changelogs/project-open-performance/story-06-to-09/2026-11-09-001-project-restore-work.md)覆盖改造前的恢复路径。现行 FR32 已实现[首屏展示和当前来源后台完整加载](../docs/changelogs/project-storage-redesign/story-04/2026-11-09-002-resident-workbench-source.md)，真实工程冷启动仍待复测。

- [assistant-ui-remediation](assistant-ui-remediation/plan.md)：S01～S26 已在本地实现，补齐固定工程/版本绑定、跨工程只读浏览、统一执行前确认、侧栏分组及系统默认窗口外框。后端 170 项、原生窗口 15 项通过，完整 UI 组合保留 1 项超时。首发会话调整由[新计划 S01](assistant-conversation-interaction/plan.md#session-format)跟踪。见[最新增量记录](../docs/changelogs/assistant-ui-remediation/story-24-to-26/2026-10-20-001-project-bound-conversations.md)与[验证报告](../docs/test-reports/assistant-project-conversations-qa-2026-10-19.md)（2026-10-20）。

- [terminology-performance](terminology-performance/plan.md)：S01～S08 三批实现、五轮性能复测和相关回归完成；最终去重 1564 项通过、1 项真实账户测试跳过，Ruff/格式通过；冷首屏及部分 50k 事件间隔仍超预算，见[增量记录](../docs/changelogs/terminology-performance/story-01-to-08/2026-10-15-001-terminology-performance.md)（2026-10-15）。

- [terminology-ui-remediation](terminology-ui-remediation/plan.md)：S01～S16 及后续边界修复已完成。S16 本地文件直达、独立 ParaTranz 按钮通过 81 项独立回归与实际截图检查，见[本轮增量](../docs/changelogs/terminology-ui-remediation/story-16/2026-11-04-001-direct-import-entry.md)（2026-11-04）；S14～S15 的 431 项回归及 8 张截图见[工作台简化记录](../docs/changelogs/terminology-ui-remediation/story-14-to-15/2026-11-04-001-workbench-usability.md)，此前全仓验证见[历史记录](../docs/changelogs/terminology-ui-remediation/story-09-to-13/2026-10-18-002-terminology-regression-fixes.md)。

- [terminology-system-remediation](terminology-system-remediation/plan.md)：S01～S05 本地完成；九类术语问题已修复，联合回归 1275 通过，最终边界复验 29 通过，Ruff/格式通过；见[增量记录](../docs/changelogs/terminology-system-remediation/story-01-to-05/2026-10-14-001-terminology-system-fixes.md)（2026-10-14）。

- [ui-interaction-remediation](ui-interaction-remediation/plan.md)：方案草稿，S01～S04 本地完成；八项交互问题及插件解析失败反馈已修复，最终相关回归 117 通过；见[增量记录](../docs/changelogs/ui-interaction-remediation/story-01-to-04/2026-10-12-001-ui-interaction-recovery.md)（2026-10-12）。

- [target-plugin-write](target-plugin-write/plan.md)：S01～S06 本地完成；单文件显式新模板套用与普通/批量/助手/FOMOD 严格写回隔离；删除直接写回旁路，补齐整批输出冲突及失败证据；本轮去重回归 652 通过、1 跳过，见[严格入口记录](../docs/changelogs/target-plugin-write/story-04-06/2026-10-09-001-strict-write-boundaries.md)（2026-10-09）。

- [workflow-closure-remediation](workflow-closure-remediation/plan.md)：S01～S16 本地完成；追加退出取消/回滚和同步结果反馈，关联回归 502 通过、2 跳过，最终调整后 39 项复验及全库 Ruff/格式通过。历史批次证据见[本轮记录](../docs/changelogs/workflow-closure-remediation/story-10-to-14/2026-10-12-001-connect-remaining-workflows.md)（2026-10-12）。

- [purpose-aware-data-projection](purpose-aware-data-projection/plan.md)：S01～S05 本地完成；工具、重试、报告和日志业务内容保真，按来源隔离凭据；2270 项分组回归与最终 37 项复验通过，4 项平台跳过，见 ADR-046（2026-10-07）。

- [original-match-entries](original-match-entries/plan.md)：S01～S05 本地完成；保留 key/id，以原文区分冲突词条；补齐词典、DSD、助手、初始状态、旧包与写回旁路，跨模块 1140 项及最终 92 项回归通过，格式检查既有例外见记录（2026-10-06）。

- [ai-proofread-resume](ai-proofread-resume/plan.md)：S01～S06 本地完成；按任务隔离校对进度，明确继续／重新开始／稍后处理，恢复临时配置及原范围；703 项回归、105 项扩展与最终 82 项复验通过（2026-10-04）。

- [ai-proofread-tolerance](ai-proofread-tolerance/plan.md)：完成单条预算、疑问状态、逐条隔离恢复、实时日志与最终摘要；追加自动重试携带逐条校验反馈，最新 378 项相关回归通过（2026-10-03）。

- [term-candidate-validation](term-candidate-validation/plan.md)：完成无效术语入库与匹配拦截，保留现有词条强制属性；627 项综合回归及补充计数回归通过（2026-10-03）。

- [ai-partial-results](ai-partial-results/plan.md)：S01～S06 本地完成；批量异步应用、成功结果自动保存、完成提示及实时日志，保留预览和失败集合重试；834 项相关回归通过（2026-10-03）。

- [ai-task-lifecycle-history](ai-task-lifecycle-history/plan.md)：S01～S04 完成；独立 QA 的失败统计、批次原因和取消生命周期缺陷已修复，811 项相关回归及独立复验通过（2026-10-03）。

- [source-file-update](source-file-update/plan.md)：工程及恢复入口支持单个和批量配对、逐来源预览、全部翻译版本迁移与整批提交。S04 专项 121 通过、1 跳过（2026-11-15）。

- [paratranz-context-order](paratranz-context-order/plan.md)：4 个 Story 完成；八位序号、回读、远端仅序号更新与单文件上传闭环。追加 31 项回归通过，最新联合回归 266 通过、1 跳过、1 项已复现的既有失败（2026-10-01）。

- [assistant-conversation-ui](assistant-conversation-ui/plan.md)：对话式助手界面已完成；紧凑上下文、消息内进度与精简输入区，1,236 项相关测试及 Qt 截图验证通过（2026-09-25）。

- [assistant-task-context-consistency](assistant-task-context-consistency/plan.md)：综合任务状态、上下文压缩/缓存、控制结果提交与 UI 边界、取消收尾及可选本轮撤销；8 个 Story 本地完成，S08 清理旧执行旁路后 1440 项通过/1 项跳过；安全逆操作范围与未测收益详见计划；[ADR-043](../docs/adr/043-assistant-turn-results-and-undo.md) 为提议。

- [assistant-conversation-routing](assistant-conversation-routing/plan.md)：聊天与工作请求分流，方案草稿，S01/S02 已实现；1,137 项相关回归及最终 78 项复验通过，真实模型未评测（2026-09-13）。

| Epic | 状态 | Stories | 文档 |
|---|---|---:|---|
| project-schema-auto-upgrade | 历史实现，旧工程自动升级已由 [FR32](../docs/requirements/project-storage-redesign.md) 取消 | 2/2 | [plan](project-schema-auto-upgrade/plan.md) · [ADR-018](../docs/adr/018-project-session-persistence-v2.md) · [ADR-024](../docs/adr/024-rebuildable-project-catalog-index.md) · [增量记录](../docs/changelogs/project-schema-auto-upgrade/story-01-to-02-implementation/2026-09-12-001-旧模式工程发现与安全自动升级.md) |
| assistant-context-compaction | S11～S13 本地完成；S12 已在综合计划完成后台提交与 Qt 验证，S09 真实收益待验收。旧摘录导入已移除，见[首发计划 S01](assistant-conversation-interaction/plan.md#session-format) | 12/13，S09 未完整验收 | [plan](assistant-context-compaction/plan.md) · [ADR-041](../docs/adr/041-assistant-context-compaction.md) · [验证报告](../docs/test-reports/assistant-context-compaction.md) · [S11～S13 增量](../docs/changelogs/assistant-context-compaction/story-11-to-13-decision-context/2026-09-22-001-decision-context.md) |
| assistant-request-observability | 已实现并完成现有链路收尾（2026-09-12；1336 项相关回归通过，真实模型未采集） | 3/3 | [plan](assistant-request-observability/plan.md) · 语料与回放说明（原 `tests/fixtures/assistant_request_routing/README.md`） · [实现增量记录](../docs/changelogs/assistant-request-observability/story-01-to-03-implementation/2026-09-12-001-请求生命周期过程记录与对话验收.md) · [收尾修复记录](../docs/changelogs/assistant-request-observability/story-01-to-03-implementation/2026-09-12-002-请求上下文与确认生命周期收尾.md) |
| assistant-user-request-lifecycle | 摘要及长期存储已补齐，1,410 项相关回归通过；真实模型评估未执行（2026-09-12）。统一会话格式见[首发计划 S01](assistant-conversation-interaction/plan.md#session-format) | 原计划 8/8 | [plan](assistant-user-request-lifecycle/plan.md) · [ADR-040](../docs/adr/040-assistant-user-request-lifecycle.md) · [实现增量记录](../docs/changelogs/assistant-user-request-lifecycle/story-01-to-08-implementation/2026-09-12-001-用户请求生命周期与长上下文实现.md) · [摘要与存储补齐](../docs/changelogs/assistant-user-request-lifecycle/story-01-to-08-implementation/2026-09-12-002-请求摘要接线与长期存储补齐.md) · [设计增量记录](../docs/changelogs/assistant-user-request-lifecycle/design/2026-09-12-001-用户请求生命周期需求架构与实施规划.md) |
| assistant-cancellation-lifecycle | 已完成（2026-09-12，799 项相关回归及 Ruff 检查通过） | 4 + QA | [plan](assistant-cancellation-lifecycle/plan.md) · [增量记录](../docs/changelogs/assistant-cancellation-lifecycle/implementation/2026-09-12-001-助手取消与生命周期快照闭环.md) |
| ai-task-project-terminology | 已完成（2026-09-11，388 项相关回归与离屏布局验证通过） | 直接实现 | [plan](ai-task-project-terminology/plan.md) · [增量记录](../docs/changelogs/ai-task-project-terminology/implementation/2026-09-11-001-AI任务项目术语状态与查看入口.md) |
| terminology-localization-profiles | S01～16 本地实现；S14 差异工作簿、S15 指定方案导入、S16 多方案导出已补齐文档（2026-11-13） | 16/16 | [plan](terminology-localization-profiles/plan.md) · [S01-06 增量记录](../docs/changelogs/terminology-localization-profiles/story-01-to-06-implementation/2026-09-06-001-本体汉化术语配置档与非破坏性切换.md) · [S08 增量记录](../docs/changelogs/terminology-localization-profiles/story-08-source-to-naming-scheme/2026-09-06-001-从单个术语来源创建译名方案.md) · [S09 增量记录](../docs/changelogs/terminology-localization-profiles/story-09-workbench-scheme-hub/2026-09-06-001-译名方案入口归位术语工作台.md) · [S09 UI 改版增量](../docs/changelogs/terminology-localization-profiles/story-09-workbench-scheme-hub/2026-09-10-002-术语工作台紧凑布局与已选副本浏览.md) · [S10 完整导入增量](../docs/changelogs/terminology-localization-profiles/story-10-complete-source-import/2026-11-04-001-complete-source-import.md)  · [S11～13 增量记录](../docs/changelogs/terminology-localization-profiles/story-11-to-13-variant-schemes/2026-11-05-001-variant-scheme-preview-save.md) |
| history-translation-term-search | 已完成；词典来源为 SQLite 库 | 5/5 | [plan](history-translation-term-search/plan.md) · [S01-04 增量记录](../docs/changelogs/history-translation-term-search/story-01-to-04-implementation/2026-09-06-001-历史翻译与术语统一搜索.md) · [S05 增量记录](../docs/changelogs/history-translation-term-search/story-05-multi-window-source-scope/2026-09-06-001-多窗口来源筛选与独立任务栏.md) |
| unified-ai-task | 已完成（2026-09-06，离线 QA 通过；2 项扩大回归例外已隔离记录） | 4/4 | [plan](unified-ai-task/plan.md) · [QA](unified-ai-task/qa.md) · [模式切换修复记录](../docs/changelogs/unified-ai-task/story-01-mode-switch-stability/2026-09-06-001-模式切换响应与布局稳定性修复.md) |
| unified-ai-settings-and-batch-dialog | 已完成（2026-09-06，Story 01～07 共享任务视觉 QA 通过） | 7/7 | [plan](unified-ai-settings-and-batch-dialog/plan.md) · [S01-05 增量记录](../docs/changelogs/unified-ai-settings-and-batch-dialog/story-01-to-05-implementation/2026-09-05-001-统一AI设置与任务式翻译界面.md) · [S06-07 增量记录](../docs/changelogs/unified-ai-settings-and-batch-dialog/story-06-to-07-visual-unification/2026-09-06-001-单入口与AI任务视觉统一.md) |
| smart-assistant-tool-retry-recovery | 已完成（2026-09-05，S01～S04 QA 通过） | 4/4 | [plan](smart-assistant-tool-retry-recovery/plan.md) |
| v3-ui-gap-closure | 已完成（2026-09-01，综合 QA 通过） | 5/5 | [plan](v3-ui-gap-closure/plan.md) |
| dialogue-context-editor | S01–10 已完成，支持 ESP 记录字段编辑及分页任务树 | 10/10 | [plan](dialogue-context-editor/plan.md) · [S10 ESP 记录字段编辑](../docs/changelogs/dialogue-context-editor/story-10-record-fields/2026-11-20-001-esp-record-editor.md) · [S02／04 分页工程重开与场景恢复](../docs/changelogs/dialogue-context-editor/story-02-04-progressive-context/2026-11-20-002-paged-project-dialogue-catalog.md) · [S02／04 筛选后任务树渐进加载](../docs/changelogs/dialogue-context-editor/story-02-04-progressive-context/2026-10-28-001-filtered-task-context-loading.md) · [S09 减少应用开销](../docs/changelogs/dialogue-context-editor/story-09-apply-cost/2026-10-04-001-reduce-snapshot-copies.md) · [S08 应用后重开](../docs/changelogs/dialogue-context-editor/story-05-08-editing-flow/2026-10-04-003-reopen-after-apply.md) · [S05–08 应用返回、同原文同步与性能](../docs/changelogs/dialogue-context-editor/story-05-08-editing-flow/2026-10-04-001-editor-flow-and-refresh.md) · [S01–04 词条弹窗与XT式记录导航](../docs/changelogs/dialogue-context-editor/story-01-04-implementation/2026-08-31-001-词条弹窗与XT式记录导航.md) |
| authoritative-project-mutation-closure | 已完成（2026-08-30，综合 QA 通过；1 项既有工具数量断言待纠偏） | 6/6 | [plan](authoritative-project-mutation-closure/plan.md) · [S03 配对来源移除修复](../docs/changelogs/authoritative-project-mutation-closure/story-03-source-lifecycle/2026-08-31-001-配对插件来源移除与重开一致性修复.md) |
| paratranz-sync-operation-ux | 已完成：主动对照、按数据确认、重复内容分组、日志错位匹配及执行日志（2026-10-23） | 16/16 | [plan](paratranz-sync-operation-ux/plan.md) · [S13～S16 反馈修复](../docs/changelogs/paratranz-sync-operation-ux/story-13-to-16/2026-10-23-001-feedback-sync-roundtrip.md) · [S12 诊断日志](../docs/changelogs/paratranz-sync-operation-ux/story-12/2026-10-20-001-sync-diagnostic-logging.md) · [S11 逐条确认](../docs/changelogs/paratranz-sync-operation-ux/story-11/2026-10-20-001-readable-translation-review.md) · [S08～S10 上传往返](../docs/changelogs/paratranz-sync-operation-ux/story-08-to-10/2026-10-20-001-upload-roundtrip.md) · [S05～S07 下载复核](../docs/changelogs/paratranz-sync-operation-ux/story-05-to-07/2026-10-20-001-actionable-download-review.md) |
| dialogue-tree-order | 已完成（2026-08-30，相关 QA 与 Vigilant 实物验证通过） | 2/2 | [plan](dialogue-tree-order/plan.md) |
| project-terminology-paratranz-sync | S00～S08 功能实现完成、离线 QA 通过；正式发行门禁 OFF（live 合同与 FR5.16 S12 待通过） | 9/9（发行未完成） | [plan](project-terminology-paratranz-sync/plan.md) |
| project-terminology-build-versioning-reporting | S00-11、S13-18 本地完成；S17 直接排除、S18 提取缓存清理已补齐；S16 按需读取五轮复测完成，S12 正式性能收口未通过 | 18/19 | [plan](project-terminology-build-versioning-reporting/plan.md) |
| proofread-terminology-closure | 已完成（2026-08-30，相关 QA 通过） | 3/3 | [plan](proofread-terminology-closure/plan.md) |
| native-structured-outputs | 已完成 | 5/5 | [plan](native-structured-outputs/plan.md) |
| english-llm-prompts | 已完成（2026-08-28，Story 01–06 聚焦 QA 通过） | 6/6 | [plan](english-llm-prompts/plan.md) |
| embedding-model-management | 已完成（2026-08-27，相关 QA 通过） | 5/5 | [plan](embedding-model-management/plan.md) |
| embedding-retrieval-ux-reliability | 已完成（2026-08-27，相关 QA 通过） | 3/3 | [plan](embedding-retrieval-ux-reliability/plan.md) |
| ai-translation-version-snapshots | 已完成（2026-08-27，相关 QA 通过） | 2/2 | [plan](ai-translation-version-snapshots/plan.md) |
| ai-proofread-recovery-reporting | 已完成 | 3/3 | [plan](ai-proofread-recovery-reporting/plan.md) |
| ai-workflow-ui-resilience | 已完成（2026-08-27，相关 QA 通过） | 3/3 | [plan](ai-workflow-ui-resilience/plan.md) |
| llm-reasoning-control | 已完成（2026-08-27，相关 QA 通过） | 3/3 | [plan](llm-reasoning-control/plan.md) |
| ai-compact-proofread-custom-profiles | 已完成（2026-08-27） | 5/5 | [plan](ai-compact-proofread-custom-profiles/plan.md) |
| ai-token-batching-concurrency | Story 1～7 已完成；相关 QA 通过 | 7/7 | [plan](ai-token-batching-concurrency/plan.md) |
| existing-translation-terminology | 已完成（2026-08-26，相关 QA 通过） | 2/2 | [plan](existing-translation-terminology/plan.md) |
| terminology-format-compatibility | 已完成（2026-08-26，相关 QA 通过） | 3/3 | [plan](terminology-format-compatibility/plan.md) |
| ai-workflow-presets | 已完成（2026-08-26，Story 4 相关 QA 通过） | 4/4 | [plan](ai-workflow-presets/plan.md) |

## 综合整改 V2（37/37 Story 实现完成，综合 QA 通过）

> 下列 7 个 Plan 按 R-001～R-050 的去重根因组织，共 37 个 Story；已完成实现、逐 Story 证据、综合 QA 与最终索引门禁。

| 顺序 | Epic | 状态 | Stories | 主要依赖 |
|---|---|---|---|---|
| 1 | [platform-contract-foundation-v2](platform-contract-foundation-v2/plan.md) | 实现完成，综合 QA 通过 | 5 | 无 |
| 2 | [translation-io-kernel-v2](translation-io-kernel-v2/plan.md) | 实现完成，综合 QA 通过 | 6 | platform S01～S03 |
| 3 | [project-session-persistence-v2](project-session-persistence-v2/plan.md) | 实现完成，综合 QA 通过 | 5 | platform S02～S03；I/O S01～S02 |
| 4 | [unified-task-translation-runtime-v2](unified-task-translation-runtime-v2/plan.md) | 实现完成，综合 QA 通过 | 7 | platform；I/O identity/Stage；Session owner |
| 5 | [paratranz-sync-service-v2](paratranz-sync-service-v2/plan.md) | 实现完成，综合 QA 通过 | 4 | platform；ParaTranz JSON；TaskRuntime |
| 6 | [fomod-pipeline-v2](fomod-pipeline-v2/plan.md) | 实现完成，综合 QA 通过 | 5 | platform；I/O publish；Task/translation runtime |
| 横切 | [release-hardening-v2](release-hardening-v2/plan.md) | 实现完成，综合 QA 通过 | 5 | S01 先行；S05 最后 |

## 历史完成状态纠偏（2026-08-18）

> 下列状态是对历史交付记录的增量验证结论，不删除或伪造原“已实现”上下文。具体 `blocked_by` / `superseded_by` 见各 Plan 末尾状态增量。

| 历史 Plan | 本轮状态 | 主要承接 V2 Plan |
|---|---|---|
| [core-data-model](core-data-model/plan.md) | `partially-verified` | translation-io-kernel-v2 |
| [file-parsing](file-parsing/plan.md) | `partially-verified` | translation-io-kernel-v2 |
| [file-writing](file-writing/plan.md) | `partially-verified` | translation-io-kernel-v2 |
| [stage-unification](stage-unification/plan.md) | `partially-verified` | translation-io-kernel-v2 |
| [project-persistence](project-persistence/plan.md) | `partially-verified` | project-session-persistence-v2 |
| [ui-workbench](ui-workbench/plan.md) | `partially-verified` | project-session-persistence-v2 |
| [session-controller](session-controller/plan.md) | `partially-verified` | project-session-persistence-v2 / unified-task-translation-runtime-v2 |
| [session-manager](session-manager/plan.md) | `partially-verified` | project-session-persistence-v2 / unified-task-translation-runtime-v2 |
| [task-monitor](task-monitor/plan.md) | `partially-verified` | unified-task-translation-runtime-v2 |
| [ai-translation](ai-translation/plan.md) | `partially-verified` | unified-task-translation-runtime-v2 |
| [ai-post-process](ai-post-process/plan.md) | `partially-verified` | unified-task-translation-runtime-v2 |
| [fr5.12-embedding-optimization](fr5.12-embedding-optimization/plan.md) | `partially-verified` | platform-contract-foundation-v2 / unified-task-translation-runtime-v2 |
| [agent-upgrade](agent-upgrade/plan.md) | S04 已废除，S06 授权与 S07 转入动态委派。其他范围 `partially-verified` | platform-contract-foundation-v2 / unified-task-translation-runtime-v2 |
| [agent-tool-expansion](agent-tool-expansion/plan.md) | `partially-verified` | platform/I-O/task/ParaTranz V2 |
| [smart-assistant-refactor](smart-assistant-refactor/plan.md) | 部分已废除（旧记忆）；其他范围 `partially-verified` | platform-contract-foundation-v2 / persistence V2 |
| [tool-prompt-layering](tool-prompt-layering/plan.md) | `partially-verified` | platform-contract-foundation-v2 |
| [paratranz-integration](paratranz-integration/plan.md) | `partially-verified` | paratranz-sync-service-v2 |
| [translation-memory](translation-memory/plan.md) | S11–13 已实现（SQLite 主库与个人库）；S14–18 词典 UX 重构已实现（5/5） | translation-io-kernel-v2 / fomod-pipeline-v2 |
| [fomod-translation](fomod-translation/plan.md) | `partially-verified` | fomod-pipeline-v2 |
| [agent-infra-tools](agent-infra-tools/plan.md) | `partially-verified` | fomod-pipeline-v2 |

## 已实现 (✔️)

> 以下状态保留历史上下文，不代表已通过 2026-08-18 综合整改验收。

| Epic | 状态 | Stories | 文档 |
|------|------|---------|------|
| smart-assistant-workspace-redesign | 已完成（2026-08-25，综合 QA 通过） | 3/3 | [plan](smart-assistant-workspace-redesign/plan.md) |
| project-catalog-self-healing | 已完成（2026-08-25，综合 QA 通过） | 3/3 | [plan](project-catalog-self-healing/plan.md) |
| start-center-launch-hub | S01～S07 功能与相关 QA 已完成（2026-11-17） | 7/7 | [plan](start-center-launch-hub/plan.md) |
| ui-layout-stability | 已完成（2026-08-24，UI 全量回归通过） | 5/5 | [plan](ui-layout-stability/plan.md) · [下拉限高修复](../docs/changelogs/ui-layout-stability/implementation/2026-10-23-002-bounded-dropdown-popups.md) · [P0 布局偏移修复](../docs/changelogs/ui-layout-stability/implementation/2026-12-04-003-p0-layout-shift.md) · [指定布局偏移修复](../docs/changelogs/ui-layout-stability/implementation/2026-12-04-004-selected-layout-shift.md) · [离屏合跑修复](../docs/changelogs/ui-layout-stability/implementation/2026-12-04-005-offscreen-hover-theme-lifetime.md) |
| paratranz-project-binding | 已完成（2026-08-24，综合 QA 通过） | 5/5 | [plan](paratranz-project-binding/plan.md) |
| core-data-model | ✔️ | 5/5 | [plan](core-data-model/plan.md) · [s01](core-data-model/stories/story-01-translation-entry.md) [s02](core-data-model/stories/story-02-collection.md) [s03](core-data-model/stories/story-03-context-categories.md) [s04](core-data-model/stories/story-04-dsd-json.md) [s05](core-data-model/stories/story-05-categorized-export.md) |
| file-parsing | ✔️ | 11/11 | [plan](file-parsing/plan.md) · [s01](file-parsing/stories/story-01-plugin-parser.md) [s02](file-parsing/stories/story-02-strings-lookup.md) [s03](file-parsing/stories/story-03-context-extraction.md) [s04](file-parsing/stories/story-04-eet-parser.md) [s05](file-parsing/stories/story-05-xt-parser.md) [s06](file-parsing/stories/story-06-dsd-import.md) [s07](file-parsing/stories/story-07-strings-import.md) [s08](file-parsing/stories/story-08-formid-trans.md) · [s09](file-parsing/stories/story-09-sst-parser.md) · [s10](file-parsing/stories/story-10-sst-migration-source.md) · [s11](file-parsing/stories/story-11-sst-serializer.md) |
| file-writing | ✔️ | 7/7 | [plan](file-writing/plan.md) · [s01](file-writing/stories/story-01-inline-write.md) [s02](file-writing/stories/story-02-localised-write.md) [s03](file-writing/stories/story-03-eet-update.md) [s04](file-writing/stories/story-04-eet-build.md) [s05](file-writing/stories/story-05-xt-update.md) [s06](file-writing/stories/story-06-xt-build.md) [s07](file-writing/stories/story-07-strings-only.md) |
| paratranz-integration | ✔️ | 8/8 | [plan](paratranz-integration/plan.md) · [s01](paratranz-integration/stories/story-01-api-client.md) [s02](paratranz-integration/stories/story-02-config.md) [s03](paratranz-integration/stories/story-03-upload.md) [s04](paratranz-integration/stories/story-04-download.md) [s05](paratranz-integration/stories/story-05-strings-api.md) [s06](paratranz-integration/stories/story-06-terms-api.md) [s07](paratranz-integration/stories/story-07-export-artifact.md) [s08](paratranz-integration/stories/story-08-project-ui.md) |
| ai-translation | Story 1-16 已实现 | 16 | [plan](ai-translation/plan.md) · [s01](ai-translation/stories/story-01-llm-client.md) [s02](ai-translation/stories/story-02-prompt-builder.md) [s03](ai-translation/stories/story-03-term-database.md) [s04](ai-translation/stories/story-04-batch-planner.md) [s05](ai-translation/stories/story-05-translator.md) [s06](ai-translation/stories/story-06-noun-extractor.md) [s07](ai-translation/stories/story-07-vector-index.md) [s08](ai-translation/stories/story-08-embedding-client.md) · [s09](ai-translation/plan.md#story-09) · [s15](ai-translation/stories/story-15-prompt-cache-structure.md) · [s16](ai-translation/stories/story-16-entry-scoped-terminology.md) |
| ai-post-process | Story 1-14 已实现 | 14 | [plan](ai-post-process/plan.md) · [s01](ai-post-process/stories/story-01-consistency-checker.md) [s02](ai-post-process/stories/story-02-format-validation.md) [s03](ai-post-process/stories/story-03-quality-gate.md) [s04](ai-post-process/stories/story-04-llm-refiner.md) [s05](ai-post-process/stories/story-05-llm-polisher.md) [s06](ai-post-process/stories/story-06-llm-arbiter.md) [s07](ai-post-process/stories/story-07-post-processor.md) [s08](ai-post-process/stories/story-08-report.md) [s09](ai-post-process/stories/story-09-standalone-polish.md) [s10](ai-post-process/stories/story-10-report-backend.md) [s11](ai-post-process/stories/story-11-report-dialog.md) [s12](ai-post-process/stories/story-12-integration.md) [s13](ai-post-process/stories/story-13-history-viewer.md) [s14](ai-post-process/stories/story-14-prompt-contract-stage-cache.md) |
| ui-workbench | ✔️ 已实现 | 22 | [plan](ui-workbench/plan.md) · [s01](ui-workbench/stories/story-01-app-context.md) ... [s18](ui-workbench/plan.md#story-18) · [s20](ui-workbench/plan.md#story-20) · [s21](ui-workbench/plan.md#story-21) · [s22](ui-workbench/plan.md#story-22) |
| ui-presentation-modularization | 已完成（2026-08-19） | 8 | [plan](ui-presentation-modularization/plan.md) |
| ui-foundation-framework | 已完成（2026-08-24） | 9 | [plan](ui-foundation-framework/plan.md) |
| guided-ui-workflows | 已完成（2026-08-24）；S02/S04 多插件扩展已补录（2026-10-20） | 13/13 | [plan](guided-ui-workflows/plan.md) · [S10 QA](../docs/test-reports/guided-ui-workflows-s10-qa-2026-08-24.md) · [多插件建项 QA](../docs/test-reports/guided-multi-plugin-project-qa-2026-10-20.md) |
| modern-workbench-visual-shell | ✔️ 已完成（含 S07 ParaTranz 就地绑定跟进，2026-11-20） | 8/8 | [plan](modern-workbench-visual-shell/plan.md) |
| batch-operations | ✔️ | 7/7 | [plan](batch-operations/plan.md) · [s01](batch-operations/stories/story-01-batch-esp.md) [s02](batch-operations/stories/story-02-batch-upload.md) [s03](batch-operations/stories/story-03-batch-download.md) [s04](batch-operations/stories/story-04-batch-write.md) [s05](batch-operations/stories/story-05-batch-translation.md) [s06](batch-operations/stories/story-06-multi-slot.md) [s07](batch-operations/stories/story-07-strings-batch.md) |
| vector-term-retrieval | ✔️ | — | [plan](vector-term-retrieval/plan.md) |
| stage-unification | ✔️ | 3/3 | [plan](stage-unification/plan.md) · [s01](stage-unification/plan.md#story-01) · [s02](stage-unification/plan.md#story-02) · [s03](stage-unification/plan.md#story-03) |
| label-system | ✔️ | 4/4 | [plan](label-system/plan.md) · [s01](label-system/plan.md#story-01) · [s02](label-system/plan.md#story-02) · [s03](label-system/plan.md#story-03) · [s04](label-system/plan.md#story-04) |
| llm-chat | 部分已废除：S02 固定轮次窗口；其他范围保持原状态 | 10 | [plan](llm-chat/plan.md) · [s01](llm-chat/stories/story-01-panel-framework.md) [s02](llm-chat/stories/story-02-core-backend.md) [s03](llm-chat/stories/story-03-loop-control-cards.md) [s04](llm-chat/stories/story-04-tool-system.md) [s05](llm-chat/stories/story-05-experience-optimization.md) · [s06](llm-chat/stories/story-06-layering-backend.md) [s07](llm-chat/stories/story-07-layering-ui.md) · [s08](llm-chat/stories/story-08-experience-overhaul.md) · [s09](llm-chat/stories/story-09-chatwidget-refactor.md) · [s10](llm-chat/stories/story-10-toolresult-observation.md) |
| agent-upgrade | S04 已废除，S06 授权与 S07 已被 ADR-057 取代 | 12（S04 已废除） | [plan](agent-upgrade/plan.md) · [s01](agent-upgrade/stories/story-01-infra-extraction.md) [s02](agent-upgrade/stories/story-02-skill-system.md) [s03](agent-upgrade/stories/story-03-file-upload.md) [s04 已废除](agent-upgrade/stories/story-04-long-term-memory.md) [s05](agent-upgrade/stories/story-05-reflexion-retry.md) [s06 部分取代](agent-upgrade/stories/story-06-agent-infrastructure.md) [s07 历史](agent-upgrade/stories/story-07-agent-orchestration.md) [s08](agent-upgrade/stories/story-08-safety-guardrails.md) [s09](agent-upgrade/stories/story-09-graph-engine-core.md) [s10](agent-upgrade/stories/story-10-checkpoint-hitl.md) [s11](agent-upgrade/stories/story-11-observability.md) [s12](agent-upgrade/stories/story-12-mcp-server.md) |
| agent-tool-expansion | ✔️ S01-20+S23-26已实现 + ✔️ S21已实现 + ✔️ S22已实现，S13 固定角色路由已取代 | 26 | [plan](agent-tool-expansion/plan.md) · [确认书](agent-tool-expansion/modification-confirmation.md) · [s01](agent-tool-expansion/stories/story-01-infra-tools-package.md) [s02](agent-tool-expansion/stories/story-02-task-manager.md) [s03](agent-tool-expansion/stories/story-03-appcontext-viewmodel.md) [s04](agent-tool-expansion/stories/story-04-p0-filter-search-tools.md) [s05⛔](agent-tool-expansion/stories/story-05-p0-edit-select-tools.md) [s06](agent-tool-expansion/stories/story-06-p0-translation-control.md) [s07](agent-tool-expansion/stories/story-07-p0-state-query-proofread.md) [s08](agent-tool-expansion/stories/story-08-p1-label-tools.md) [s09](agent-tool-expansion/stories/story-09-p1-translation-config.md) [s10](agent-tool-expansion/stories/story-10-p1-postprocess-tools.md) [s11](agent-tool-expansion/stories/story-11-p1-paratranz-tools.md) [s12](agent-tool-expansion/stories/story-12-p2-parser-writer-project.md) [s13](agent-tool-expansion/stories/story-13-agent-integration.md) · [s14](agent-tool-expansion/stories/story-14-integration-tests.md) · [s15](agent-tool-expansion/stories/story-15-tool-completion.md) · [s16](agent-tool-expansion/stories/story-16-dead-code-registration.md) [s17](agent-tool-expansion/stories/story-17-set-filters-merge.md) [s18](agent-tool-expansion/stories/story-18-stop-task-merge.md) [s19](agent-tool-expansion/stories/story-19-write-back-merge.md) [s20](agent-tool-expansion/stories/story-20-manage-entry-labels-merge.md) [s21](agent-tool-expansion/stories/story-21-descriptions-tests.md) · [s22](agent-tool-expansion/stories/story-22-tool-description-rewrite.md) · [s23](agent-tool-expansion/stories/story-23-key-primary-index.md) · [s24](agent-tool-expansion/stories/story-24-parser-side-effects.md) · [s25](agent-tool-expansion/stories/story-25-postprocess-unification.md) · [评审纪要](../docs/council-review-fr9-tool-allocation.md) |
| project-persistence | ✔️ 已实现 | 8 | [plan](project-persistence/plan.md) |
| smart-assistant-qa-fix | S03/S05/S07 旧记忆项已废除，S05 的 M7 由动态委派 S11 取代 | 7 | [plan](smart-assistant-qa-fix/plan.md) |
| smart-assistant-refactor | 部分已废除：S04 子任务 B；其他范围保持原状态 | 4 | [plan](smart-assistant-refactor/plan.md) |
| tool-prompt-layering | ✅ 全部完成 | 5 | [plan](tool-prompt-layering/plan.md) · [s01](tool-prompt-layering/stories/story-01-token-measurement.md) · [s02](tool-prompt-layering/stories/story-02-summary-and-builders.md) · [s03](tool-prompt-layering/stories/story-03-get-tool-help-and-prompt.md) · [s04](tool-prompt-layering/stories/story-04-regression-tests.md) · [s05](tool-prompt-layering/stories/story-05-tuning.md) |
| session-controller | ✅ 全部完成 | 2 | [plan](session-controller/plan.md) |
| session-manager | ✅ 全部完成 | 3 | [plan](session-manager/plan.md) · [007-恢复轮次与连续裁剪修复](../docs/changelogs/session-manager/story-01-session-manager/2026-09-12-007-修复会话恢复轮次计数与连续裁剪.md) |
| task-monitor | ✔️ 已实现 | 2 | [plan](task-monitor/plan.md) |
| fr5.12-embedding-optimization | ✔️ 已实现 | 3 | [plan](fr5.12-embedding-optimization/plan.md) · [s01](fr5.12-embedding-optimization/stories/story-01-batch-recall-threshold.md) [s02](fr5.12-embedding-optimization/stories/story-02-incremental-index-cache.md) [s03](fr5.12-embedding-optimization/stories/story-03-bm25-hybrid.md) |
| translation-memory | S11–18 已实现，S01–10 为历史记录 | 18 | [plan](translation-memory/plan.md) · [s01](translation-memory/stories/story-01-data-model.md) [s02](translation-memory/stories/story-02-query-fallback.md) [s03](translation-memory/stories/story-03-save-from-collection.md) [s04](translation-memory/stories/story-04-query-apply.md) [s05](translation-memory/stories/story-05-gui.md) · [s06](translation-memory/stories/story-06-model-refactor.md) [s07](translation-memory/stories/story-07-locate-load-refactor.md) [s08](translation-memory/stories/story-08-multi-dict-query.md) [s09](translation-memory/stories/story-09-scope-share.md) [s10](translation-memory/stories/story-10-gui-arbitration.md) |
| agent-infra-tools | ✔️ 已实现（S01-05，12 测试通过） | 5 | [plan](agent-infra-tools/plan.md) · [s01](agent-infra-tools/stories/story-01-archive.md) [s02](agent-infra-tools/stories/story-02-differ.md) [s03](agent-infra-tools/stories/story-03-filter-rules.md) [s04](agent-infra-tools/stories/story-04-key-migrator.md) [s05](agent-infra-tools/stories/story-05-dictionary-tools.md) |
| fomod-translation | ✔️ 已实现（S01-04，4 测试通过） | 4 | [plan](fomod-translation/plan.md) · [s01](fomod-translation/stories/story-01-fomod-xml.md) [s02](fomod-translation/stories/story-02-builder.md) [s03](fomod-translation/stories/story-03-pipeline.md) [s04](fomod-translation/stories/story-04-gui.md) |

## 统计

- 历史已实现记录：195 Story（含 FR16 agent-infra-tools 5 Story + FR15 fomod-translation 4 Story）。
- 综合整改 V2 的 37 个 Story 已完成增量验证并通过综合 QA，单独统计。
- 历史状态纠偏：已按各 V2 Plan 的追溯表增量写回，不重写历史正文。
