# 热点模块职责复审与重构计划

原清单复核 · 2026-12-10。对应 [FR34](../../docs/requirements/hotspot-modularity-governance.md)、[ADR-056](../../docs/adr/056-codebase-hotspot-governance-and-modularity-ratchet.md) 与[代码组织规范](../../AGENTS.md#code-size-and-responsibility)。

## 决策与验收

沿真实业务入口追踪一次修改，记录规则在哪定义，谁能发布状态，哪些调用方需要知道对方的内部结构。优先级依次考虑已复现的行为分歧、多个入口必须同步改动的规则、妨碍局部修改或测试的隐藏依赖。仓库已有的文件与类体量提示用于发现候选。大文件中的锁或事务只覆盖具体操作，大类中方法很少时也要检查主流程。

每个切片从现有规则的归属处修改；可选择合并、就地提取函数、公开一个窄操作或新增模块。记录调用方前后的差异，同时运行相同的行为用例。若一项修复改变可观察结果，单列触发条件和回归证据。通过测试后继续检查原入口还拥有哪些职责；收尾结论只适用于已核对的边界。

## 全部 Story 及验收入口

范围沿用 12 月 8 日的 S01–S12、16 个热点、S11 点名的 UI 组件和 8 个观察项。文件与类的规模用于定位，结论按职责、实际消费者和行为用例作出。下表区分已有治理和本轮补齐的部分，可从每行的入口复查。

| Story | 入口与治理结果 | 保留边界或重审条件 |
| --- | --- | --- |
| S01 审计、任务、上下文 | `audit_modularity.py` 复用 UI 审计，扫描生产代码体量并检查应用、转换、解析、持久化、写入及助手报告的 UI 反向依赖。报告统计归入 `application/translation/report_overview.py`。任务进度校验归入任务模型，标签和 ParaTranz 成员权限分别有独立规则。 | `TaskRuntime` 单锁发布任务状态，`AppContext` 继续服务既有窗口。窗口迁完后再移除相应门面。新审计命中数见验收记录。 |
| S02 后处理和模型裁决 | `PostProcessor` 的批次调度、确定性裁决、预览与写回分别落在可直接测试的组件；提示词资源共用读取契约。暂停时单独发出停止信号即可结束后处理，故障注入用例覆盖该路径。 | `LLMArbiter` 负责模型裁决请求与解析。保留公开的遗留 `update_entry_stages` 以兼容外部调用，当前流程走正式写回；移除须做公开 API 迁移。 |
| S03 工作台 | `TranslationTable`、`Step2PreviewWidget` 的分页交付、增量刷新、选区解析、表头排序和动作栏更新通过明确的数据和操作连接。移除共享宿主状态的 `WorkflowPresentationMixin`。覆盖晚到页、跨页选择、对话排序、编辑与关闭。 | Qt 视图继续协调焦点、编辑和选择。新交互若要同时改两个组件的私有状态，从该交互重新划分边界。 |
| S04 自动翻译 | `AutoTranslator.translate` 复用同一次批次规划。流式候选归单次响应。请求线程的取消、等待和退出归 `translator/monitored_request.py`，校对装配归 `post_processor/translation_review.py`。翻译、复用和后处理的暂停等待共用可取消入口。 | 会话入口负责预算、候选提交、阶段顺序及报告。批次重试仍依赖同一会话的接纳结果。若增加新的重试策略，用重复输出、截断和已接纳结果的用例重审。 |
| S05 工程生命周期 | `ProjectLifecycleService` 统一提交许可、工程激活和独立回执；`ExportLeaseRegistry` 管理租约签发、所有者、修订校验和单次消费。许可拒绝时保持原代际和修订。 | 登记、验证和删除失效仍在生命周期锁内。全局令牌唯一性属于生命周期，租约登记表不另设锁。 |
| S06 术语模型、格式与装配 | `terminology/models.py` 保留公开导入，引用、术语事实、构建、发布、报告模型按不变量归属。XML 和 SSE 插件适配器分别拥有真实实现，`legacy_adapters.py` 保留旧路径。生产术语装配把同步输入和入站草稿所需依赖显式传给消费者。 | 组合根负责装配和生命周期；新增格式或同步策略时只改对应实现。模型名称、格式注册及旧工程输入有契约测试。 |
| S07 SQLite 术语仓储 | `repository.py` 中版本存取与两个发布入口的版本写入有专门实现，独立验证发布中断与回滚。 | 本次事务的锁与提交仍在仓储入口。新增业务逻辑放到相应存取组件。 |
| S08 术语来源与向量 | `TermDatabaseManager` 的来源读取、缓存替换、动态术语存储及字面召回分别有独立归属。`TermSemanticRetriever` 配对管理索引、作用域身份和查询锁，`TermVectorIndex` 单查与批查共用有效行筛选。 | 构建、重建与检索并发时，调用方只能读取匹配作用域的可用索引；跨插件、构建失败与共享缓存均有回归。 |
| S09 智能助手图执行 | `step_plan_compiler.py` 生成并校验图；`GraphExecutionState` 同步发布结果和检查点。用持久化故障注入验证最后一次循环与提前退出后的恢复，以及并发分支保存。 | `GraphExecutor` 负责节点执行、工具权限、人工确认与继续调度；变更确认策略时需一起验证等待、拒绝及恢复。 |
| S10 词条集合 | `TranslationEntryCollection` 通过独立匹配规则导入译文，EET 使用解析器的公开定位键；`collection_json.py` 读取原生及 DSD 条目数组。验证重复键覆盖、修订步进、空值与 DSD 往返。 | 身份索引、冲突检测和修订由集合统一提交。公开 JSON / DSD 方法和旧导入方法保留；调用方可沿原路径读写。 |
| S11 其他 UI 边界 | 主题校验与注册分开，术语工作台样式有独立入口；Step1 来源表单复用已有视图。保存队列、历史查询、开档解析、助手面板、术语方案和表格操作收回原审计中的私有跨访。开始页工程选择对话框销毁时由面板自己的 Qt 槽清理引用；替换旧窗口时解除旧连接。主题与开始页的仅类型引用单独识别。 | `ThemeService` 仍发布主题快照；`WorkbenchWidget` 持有工作台组合；`TerminologyPresenter` 将编辑及任务委托给已有组件。引入第二个会话或独立任务生命周期时复审 presenter。 |
| S12 术语消费者与联合验收 | 构建读写、草稿、版本、报告清单和产物写入有对应端口；实际消费者只依赖所需操作。验证 SQLite 和内存实现、桌面与助手入口。 | 聚合仓储协议保留给装配及已有调用方；扩充查询时从消费者所需数据出发，避免把所有新方法加到每个用例。 |

## 原计划的八个观察项（S12 验收时）

| 对象 | 决定与复审条件 |
| --- | --- |
| `persistence/terminology/schema.py` | 保留术语数据库 DDL、初始化和对应结构校验；出现独立版本迁移时按迁移序列分离。 |
| `persistence/v2/schema.py` | 保留 V2 文档结构及语义校验入口；已有独立的 schema 执行和变体校验组件，新增实体规则应落在其所属类型。 |
| `application/terminology_sync/executor.py` | 远端写入结果不明时由 reconciliation 按操作核验证据；拒绝错误项目或不稳定的快照。执行器继续统一提交结果与基线。 |
| `persistence/v2/project_save_journal.py` | 保留写前镜像、写入、恢复和补偿的一套日志协议；新日志版本或第二种介质会触发清单编码边界复审。 |
| `application/terminology/incremental/` | 分离增量缓存的版本化编解码；构建器负责复用决策和损坏缓存回退，保留原缓存字节及键。 |
| `persistence/v2/variant.py` | 保留聚合的权威修订和完整快照恢复契约；物化通过显式变更集提交，新增物化策略时再提取策略边界。 |
| `application/projects/gui_facade.py` | 保留 GUI 命令门面；来源变更、创建、分类上传已有各自服务。若新命令在门面复制这些服务的校验，优先归并到服务。 |
| `smart_assistant/conversation_orchestrator.py` | 保留单轮代际、流回调及 worker 退出的同一所有者；引入并行对话轮或独立客户端生命周期时复审。 |

另核对 `parser/eet_number_unicode.py` 和 `ui/shell/context_help_topics.py`，分别是生成的 Unicode 区间与静态帮助目录，保留原状。

## S12 后的全量复查

本轮范围为 `src/transbridge` 中全部手写 Python 生产文件和类。文件物理行数和类定义跨度分别计算，超过 600 行进入清单。对每一项检查实际写入的状态、调用入口和测试覆盖。可单独验证的规则随实现迁出，事务、锁、UI 线程及任务取消仍由原有所有者统一协调。完整的 26 项决定、治理前后规模、保留理由和回归结果见[600 行复核记录](../../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-11-001-600-line-review.md)。

## S13 同名业务包

2026-12-11 已实施。以独立修改的业务行为和实现之间的依赖为拆分依据，沿用 S04、S05 和 S12 已核对的调用入口。迁移映射、兼容入口和验收结果见 [S13 业务包记录](../../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-11-002-feature-packages.md)。

1. 将 `persistence/v2/repository.py` 迁到同名包。JSON 存储、工程、变体、会话各有一个实现模块，三个冲突类型统一导出。用现有迁移、隔离、条件写入、会话租约与校验次数用例验证。
2. 将 `persistence/v2/variant.py` 迁到同名包。聚合管理修订和提交，物化器处理来源比对和恢复。验证快照、来源变更、冲突拒绝和保存期间的编辑。
3. 将 `ai_translator/translator.py` 与翻译专属的批次、轮次、流响应和运行状态归入同名包。保留调用方使用的公开类型，验证嵌套运行、复用、重试、取消及后处理。

三个包可独立回退。联合验收核对原导入与新实现的类身份、异常类型和包内依赖方向，执行关联测试及全仓静态检查。

## S14–S19 全库职责治理

[逐项复核清单](full-library-review.md)覆盖 348 个去重入口。基线为 `49839982` 的 1,661 个生产文件。延续 FR34 和 ADR-056，按调用关系复核 111 个重点文件及 276 个多行为类候选，两份清单有交集。测试和工具作为验证入口。保留公开路径、文件格式、异常、界面行为和事务语义。各业务切片连同调用方及测试一起回退，无数据迁移。

1. **S14 状态归属**。对照 27 个入口，从 UI 工具、助手请求、术语事务和基础组件追踪写入。让拥有者接收命令或发布快照。审计不得新增豁免，验证跨项目导航、回调失效、写入拒绝和回滚。
2. **S15 提示模板**。对比 `ai_translator/post_processor` 四个消费者的三组重复函数，统一校验与回退，保留各阶段变量、诊断和默认文本。用有效、缺参、非法占位与降级用例验证。
3. **S16 业务包**。复核 23 个多实现入口。任务、翻译检查点、术语、格式与存储、桌面组件按独立变更原因分包。原路径显式导出，内部直接引用实现。验证符号身份、取消、重开、格式往返和 UI 生命周期。
4. **S17 流程提取**。从 21 个候选中的工程切换、翻译和后处理、解析、发布与工作台事件提取能独立验证的步骤。共享代际、预算、锁、事务与选区不转移；覆盖中止、部分成功、失败重试和迟到结果。
5. **S18 多类复查**。按基线逐项对照模型、协议、专用协作者和可独立替换的实现。独立行为优先分离，保留项注明共同不变量和重审条件。核对迁移后的新文件。
6. **S19 联合验收**。合并上述互不重叠的改动后，复跑生产模块审计、Ruff、测试集合与分组回归。区分已有失败和新增问题，核对实际路径与兼容入口，记录结果。

## 实施与验证记录

S14–S19 已完成实施与联合复验，详见[全库治理记录](../../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-11-003-full-library.md)。基线和当前版本均复现的七项失败单列跟踪。

本次逐项验收、原审计与扩展审计的差异见[原清单复核记录](../../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-10-002-full-checklist.md)。前次四个切片见[维护边界记录](../../docs/changelogs/hotspot-modularity-governance/maintainability/2026-12-10-001-maintenance-boundaries.md)。

前三轮的原始决策与测试结果见[首轮](../../docs/changelogs/hotspot-modularity-governance/story-01-03-and-07/2026-12-10-001-review-and-refactor.md)、[第二轮](../../docs/changelogs/hotspot-modularity-governance/round-02/2026-12-10-001-responsibility-review.md)与[第三轮](../../docs/changelogs/hotspot-modularity-governance/round-03/2026-12-10-001-translation-and-writeback.md)。
