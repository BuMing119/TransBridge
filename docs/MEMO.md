# TransBridge 当前待办与验收清单

核对日期为 2027-01-01，范围包括本地开发版和未提交改动。优先看[待开发](#development)和[待修复](#fixes)。[发布验收](#verification)、[待复核](#review)和[未排期](#later)分开跟踪，避免把同一项重复计入开发量。

<a id="development"></a>

## 待开发

- [FR37 Nexus Mods 原版跟踪与汉化发布](requirements/nexus-mods-integration.md)已离线验证 S01～S28。按[五阶段计划](../plans/nexus-mods-integration/plan.md)核实真实账号、团队权限、上传与恢复，完成应用注册和安装版验收。

<a id="fixes"></a>

## 待修复

下表沿用[交互审查的优先级和验收场景](test-reports/interaction-audit-2026-12-12.md#整改排期与验收标准)。本轮静态复核仍能找到以下代码路径，未重新运行故障复现。编号前缀用于区分两份原始审查。

| 优先级与编号 | 当前问题及完成条件 | 复核入口 |
| --- | --- | --- |
| P0 防御 S01 | 对请求 B 操作时先中断了 A。取消重新处理、移动事项或核对结果后，A 的回答和确认卡应继续有效。 | [助手请求控制](../src/transbridge/ui/tools/smart_assistant/request_binding.py) |
| P0 防御 B09 | 导入译文在识别和解析时重复读取路径。文件被替换后，应使用首次读取的内容或中止并提示。 | [识别](../src/transbridge/application/io/translation_import.py)与[迁移](../src/transbridge/application/io/migration_import.py) |
| P0 选择 T01 | 术语复核翻页会记录整页默认选择。只选 50 条时，浏览其他页再返回，预览仍应是原来 50 条。 | [翻页和预览](../src/transbridge/ui/tools/terminology/sync_inbound_view.py) |
| P0 选择 T02 | 已复核的术语可能再次进入预览。51 条中提交 50 条后，重开应能单独处理最后一条，同时保留防重复写入校验。 | [选择记录](../src/transbridge/ui/tools/terminology/inbound_review.py)与[提交校验](../src/transbridge/application/terminology_sync/draft_import.py) |
| P1 防御 B02 | 未知翻译阶段阻止写回时，应显示实际阶段和词条，避免误报锁定或隐藏。 | [写回检查](../src/transbridge/application/io/operation_write/preflight.py) |
| P1 防御 A03 | 严格校验会把英文撇号计入引号。正常缩写和姓名应通过，缺半边引号仍应检出。 | [格式校验](../src/transbridge/ai_translator/post_processor/format_validator.py) |
| P1 防御 S02 | 查看助手任务成果会尝试补存。只读查看应零写入，主动补存不重跑模型或合入。 | [任务结果读取](../src/transbridge/smart_assistant/tools/translation_task_results.py) |
| P1 防御 S23 | 消息区初始化失败后仍可能每 50 毫秒重试。失败或关窗后应停止调度，恢复后每条消息只显示一次。 | [聊天窗口](../src/transbridge/ui/tools/smart_assistant/chat_widget.py) |
| P1 防御 N10 | 仅接受单个来源时仍逐个识别拖入文件。多文件应在读取内容前提示用户重新选择。 | [拖放识别](../src/transbridge/ui/drop_router.py) |

<a id="verification"></a>

## 已实现，待验收

- [ ] **FR5.16 项目术语库 S12**。在当前版本和参考设备上重跑常规、压力、内存稳定性和导出测试，复核更新日志及比较、查询、历史读取指标。[历史基准未通过](../plans/project-terminology-build-versioning-reporting/plan.md)，后续局部提速没有覆盖全部验收项。
- [ ] **FR5.17 术语同步 S08**。补齐脱敏的真实 ParaTranz 接口样本，验证映射、冲突、删除和重试。正式发行还依赖 FR5.16 S12 通过。[同步计划](../plans/project-terminology-paratranz-sync/plan.md)
- [ ] **ParaTranz 文件传输**。在真实测试项目核对[上传政策](requirements/paratranz-upload-policy.md)的权限与读回、[分类上传和补传](../plans/paratranz-categorized-upload/plan.md)、[上下文排序](../plans/paratranz-context-order/plan.md)及[下载合入](../plans/paratranz-sync-operation-ux/plan.md)。
- [ ] **助手首发 S09 与动态委派 S12**。五项检查离线通过。补做路由报告中未执行的 13 项真实评估，核对选模、报告质量、并发、时延和费用，并完成实机交互检查。[联验报告](test-reports/desktop-assistant-and-local-logs-2026-12-26.md)
- [ ] **FR30 上下文压缩 S09**。用至少 12 个标注长任务、每策略至少 3 次对比语义保真、缓存和总费用，补齐固定硬件上的界面及请求持久化 P95 样本。[评估方案](../plans/assistant-context-compaction/plan.md)
- [ ] **FR35 桌面交互与日志 S11**。补做跨平台实机、读屏、跨显示器缩放、实际打开日志目录、打包更新和长期磁盘占用检查。[离线复查](test-reports/desktop-assistant-and-local-logs-2026-12-26.md)与 [Windows 可见窗口性能测试](changelogs/ui-foundation-framework/implementation/2026-12-26-003-windows-visible-10000.md)已完成。
- [ ] **FR32 大工程恢复**。补测真实用户工程冷启动。记录首屏、当前来源全部加载和交互响应，区分冷启动与已有缓存的结果。[此前的合成工程测试](changelogs/project-storage-redesign/story-04/2026-11-09-002-resident-workbench-source.md)已覆盖后台加载和驻留。
- [ ] **FR33 与文件格式**。补核用户实际 ESP 和 xTranslator 的编码往返。按 [FR1.3、FR18.8](requirements.md) 继续核对 BSA、Strings 和完整上下文覆盖范围。[编码计划](../plans/project-text-encoding/plan.md)

<a id="review"></a>

## 待复核或决定

- **P0 防御 N06**。工程包拖放已改为显示文件路径和“检查并导入此工程包”，按钮仍为“继续”。按[原验收标准](test-reports/interaction-audit-2026-12-12.md#p0-保护用户决定和导入内容)复测新建工程提示、取消、冲突及单次导入。
- **其余 13 项 P1**。按下表复查现行入口。部分提示已经改写，部分涉及修改已确认的交互规则，未直接列为现存缺陷。

| 原验收组 | 待核对内容 |
| --- | --- |
| [上传与补原文](test-reports/interaction-audit-2026-12-12.md#p1-上传补原文和写回) | 防御 P07 保存默认权限的文案与 [FR3.8](requirements/paratranz-upload-policy.md) 一致，变更需先决定交互方案。另核对防御 B01 上传来源范围、选择 C01 摘要计数、选择 F04 配对搜索和占用提示。 |
| [翻译及术语](test-reports/interaction-audit-2026-12-12.md#p1-翻译术语和历史记录) | 防御 A01 术语空库判定、A02 未选来源变动、T01 首次索引失败、T02 更新日志失败后的版本提示。 |
| [助手](test-reports/interaction-audit-2026-12-12.md#p1-助手任务和附件) | 选择 S01 移动事项的可用选项、选择 S04 定位所选失败记录、防御 S22 普通 JSON 附件识别。 |
| [窗口响应和文件识别](test-reports/interaction-audit-2026-12-12.md#p1-窗口响应和文件识别) | 防御 B05 FOMOD 提交前同步读包、B10 识别文件时重复解码。 |

原审查另有 137 项 P2。与[防御性行为审查](test-reports/defensive-behavior-audit-2026-12-12.md)和[常驻文案审查](test-reports/ui-persistent-copy-audit-2026-12-02.md)存在重叠，部分已被 FR35 覆盖。尚未逐项复验，不能将三份报告的条数相加作为剩余工作量。

<a id="later"></a>

## 未排期

| 事项 | 当前决定 |
| --- | --- |
| [ParaTranz 批量设置译文](更新日志.md) | 早期设想。[词条页](../src/transbridge/ui/paratranz/strings_tab.py)支持批量改状态和删除，批量写译文是否仍需独立入口待确定。 |
| FR26.12 内置示例工程 | 可选增强，明确延期。 |
| [助手内部兼容代码](../plans/assistant-conversation-interaction/plan.md) | 图格式迁移后再清理角色和实例字段。普通委派能原子核验重查证据、授权、执行关联和费用后，再移除内部 `resume_agent`。 |

## 已完成或已退出范围

| 原事项 | 结论与依据 |
| --- | --- |
| [FR31 自动长期记忆](requirements.md#fr31-assistant-memory) | 2027-01-01 暂时取消，未开发。保留[原方案](../plans/assistant-durable-memory/plan.md)供参考。现有会话历史与上下文压缩继续使用。 |
| FR8.6 日常自动保存设置 | 已取消检查间隔和编辑后自动保存开关。保留[现有行为](../src/transbridge/ui/shell/window_lifecycle/auto_save.py)，每 5 分钟检查一次，编辑空闲 10 秒后自动保存。 |
| FR8.11 切换版本前的保存策略 | 已取消自动保存与询问之间的配置开关。保留[切换版本时的保存确认](../src/transbridge/ui/coordinators/variant_coordinator.py)。 |
| MEMO-001 批量转换词典 | 已实现。在「翻译 → 存入词典 → 批量存入词典…」配对原文插件与译文，逐项核对个人库收录结果。见[交付记录](changelogs/translation-memory/memo-001/2027-01-01-001-batch-personal-dictionary.md)。 |
| MEMO-002 词典自动套用开关 | 已实现。在[翻译词典设置](../src/transbridge/ui/settings/dictionary_page.py)中切换“打开文件或新建工程时自动套用词典”。 |
| MEMO-003 FOMOD 翻译流水线 | [流水线及发布](../plans/fomod-pipeline-v2/plan.md)、[成品设置](../src/transbridge/ui/tools/fomod/fomod_panel.py)和[通用工具](../plans/agent-infra-tools/plan.md)已实现。 |
| 其他已交付工作 | [词典与统一搜索](../plans/translation-memory/plan.md)、[AI 任务恢复](../plans/ai-task-recovery/plan.md)、[热点模块复审](../plans/hotspot-modularity-governance/plan.md)已有交付记录。ParaTranz 已支持[术语历史](../src/transbridge/ui/paratranz/terms_tab.py)和[凭据存储](../src/transbridge/config/paratranz.py)。 |
| 助手旧方案 | [旧长期记忆及写入线程](changelogs/maintenance/legacy-assistant-memory/2026-09-13-001-remove-legacy-memory.md)和[固定 20 轮窗口](../plans/llm-chat/plan.md)已废除。[首发方案](../plans/assistant-conversation-interaction/plan.md)已移除跨工程汇总分享、模板角色、独立调查窗口、编号命令和投递面板。未发布的旧会话不迁移。 |
| 助手旧工具与工作台旧标记 | [FR9](requirements.md) 已裁剪导航、写回状态和解析配置工具，[桌面功能复用计划](../plans/assistant-shared-business-tools/plan.md)已下线旧上传关联恢复等操作。FR7.9.5 与 FR7.10 的旧选择和三态标记方案已由 FR7.11 自定义标签取代。 |
| 旧工程和旧词典 | [FR32](requirements/project-storage-redesign.md) 已实现，取消保存插件本体及旧工程自动升级。旧 `.tbdict` 和 SQLite v1～v3 [不迁移](requirements/dictionary-ux-overhaul.md)。更新源文件时迁移译文仍受支持。 |
| [SST](../plans/sst-integration/plan.md) 与[二进制 EET](../plans/eet-integration/plan.md) | 桌面读写已接入，保持实验性。正式 MCP 的 SST 读写不在本期范围。 |
