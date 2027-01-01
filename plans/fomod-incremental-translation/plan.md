# FOMOD 增量汉化与成品审校

**状态**　草稿。S01～S11 已接入并完成离线回归，S12 已完成大包基准，真实安装联验待执行。功能标识 `fomod-incremental-translation`。[实施与验证记录](../../docs/changelogs/fomod-incremental-translation/story-01-to-12/2027-01-01-001-incremental-translation.md)。

**依据**　[FR4.1、FR15、FR23、FR26.9、FR28.1、FR32](../../docs/requirements.md) · [FR35 桌面交互](../../docs/requirements/desktop-interaction-and-logging.md) · [ADR-014 当前决策](../../docs/adr/014-fomod-translation-memory.md) · [ADR-015 归档](../../docs/adr/015-generic-file-entry-tools.md) · [ADR-017 写回](../../docs/adr/017-translation-io-kernel-v2.md) · [ADR-019 任务](../../docs/adr/019-unified-task-runtime.md) · [ADR-054 独立任务存储](../../docs/adr/054-project-storage-and-independent-tasks.md)。

沿用[安装包翻译](../fomod-translation/plan.md)和[流水线 V2](../fomod-pipeline-v2/plan.md)的交付基础。新 Epic 解决跨版本译文判断、集中审校和成品可信度。词典以 [S18](../translation-memory/stories/story-18-fomod-sqlite-dictionary-alignment.md) 和 ADR-014 的 2026-12-07 修订为准。

## 目标与边界

- 只提供新版原包即可使用。支持追加旧版汉化包、同版本旧原包或已有的本地双语成果。用户只处理变化、歧义和失败项。无须创建工程。
- 一般更新选择文件后一次启动。可选仅分析、打包前审校、仅插件或仅安装界面。保留目标语言、AI 开关、过滤规则、ZIP/7z 输出和覆盖授权。
- 输出始终以新版为模板。原始安装包、本地插件和当前工作台均不被修改。不向用户开放匹配权重、并发度等内部参数。
- 桌面智能助手和 Codex 可调用同一流水线进行三包分析、分页审校、指定译文、定向补翻、失败重试与构建。会话内审校、归档及 Nexus 成品交接见 [FR36 S13～S16](../workbench-python-api/plan.md)。
- 本期不做完整安装器模拟、脚本反编译翻译、新工程格式、跨包任务队列、任意断点恢复或新的 CLI/MCP 接口。保留既有归档安全预算及读写格式矩阵。

## 实施前基线

下文生产路径相对 `src/transbridge/`，测试路径相对 `tests/`。以下五项描述改造前的行为，用于对照回归。

1. 桌面 `ui/tools/fomod/fomod_panel.py` 经 `begin_fomod`、`ui/operations/production.py` 和 `application/fomod/runtime.py` 进入 TaskRuntime。兼容入口 `fomod/pipeline.py::FomodPipeline.run` 和正式入口都装配 `fomod/stages/assembly.py` 的九阶段及插件、XML 适配器。只改备用面板或早期 `fomod/fomod_xml.py` 无法修复正式路径。
2. `stages/migration_plan.py` 仅按相对路径列出配对。翻译端再次扫描，旧中文插件的正文被解析为 original，通用 `migrator/key_migrator.py` 要求有效 translation，且整文件指纹不同会标记 stale。插件内有冲突时提前返回，AI 有失败计数时抛错。
3. `fomod/xml_fidelity.py::build_candidates` 以标签和子节点下标寻找旧文，只要文本不同就采用。回写校验能验证新版结构，无法证明跨版本选项对应。该文件与 `fomod/pipeline.py` 均已超过 500 行，保留原入口，新增匹配、批译、配对职责独立成模块。
4. `stages/translation.py` 已有未解决数，XML 阶段只汇总改动数。正式 `ui/operations/fomod_result.py` 主要投影归档数，备用面板也遗漏未译数。发布后的清单失败有独立 PARTIAL 语义。
5. 已用合成 ZIP 复现两例。空词典、关闭 AI，两个同键旧中文插件均未继承，成品读回仍为 Iron Sword。红蓝选项重排后“红色”关联 Blue.esp。既有短路径 178 项通过时仍可复现，以下验收需重新解包读回。

## 决策规则

### 翻译证据

| 已知事实 | 默认处理 |
|---|---|
| 本次已编辑或确认，来源仍匹配 | 保留决定，重试不覆盖 |
| 旧原包与旧译包属于同一版，记录唯一对应，新旧原文一致 | 直接继承合格旧译。其他记录变化不影响这一条 |
| 旧原文发生变化 | 旧译仅供参考。按新原文查词典、生成 AI 建议，列入原文变化复核，不把旧译计为命中 |
| 仅旧译包，同键但无旧原文 | 先查精确词典。仍缺依据的旧译列为推定候选，可批量采用、转补翻或保留原文。未决定前不静默写入，也不为这些条目先调用 AI |
| 新增、无旧包或旧译为空 | 同游戏和语言方向的个人库、激活主库依次精确匹配，再按开关补翻。跨记录纯文本只供参考 |
| 同优先级异译、记录或选项身份不唯一 | 分组展示证据，要求选择或显式放弃。不能批量猜测配对。隐藏写原文，锁定空译继续阻止发布 |

跨版本比较使用已配对的插件身份、记录定位、字段和必要的原文消歧。在同一次任务内仍须核对新版来源、修订、Strings 配套文件和输出目标。通用迁移器的默认 stale 规则不变。XML 下标只用于同一新版快照回写。

### 任务与产物

| 情形 | 行为 |
|---|---|
| 仅分析 | 检查归档、差异、可复用量及预计输出，无模型调用、词典写入或正式成品 |
| 主动检查、存在冲突或待决定候选 | 收集全包后生成审校成果，停止在发布前。明确采用、编辑、补翻或保留原文后才能继续 |
| AI 关闭、普通漏翻、可恢复的单项失败 | 允许保留新版原文出包，展示未译和失败清单。失败是未译的子集，不能重复计数 |
| 可选旧包损坏 | 指明哪个输入有问题，允许移除该输入后重新检查。旧插件局部不可读则跳过其旧译，列明降级范围 |
| 危险归档、根目录歧义、新版必要输入不可解析、写回失真、来源失配或取消 | 不发布。歧义根需选择后重查，不能自动选第一个。发布前失败保留旧目标 |
| 成品已提交但发布清单未完成 | 保留现有 PARTIAL 和真实归档位置，独立显示翻译覆盖度，不自动重发 |

## Story 顺序与验收目标

下列验收场景是计划目标。已实际执行的测试以实施记录为准。

| 批次 | Story | 交付结果 |
|---|---|---|
| A · P0 | S01、S02、S03 可独立验收，随后 S04、S05 | 消除位置错译，显示真实覆盖，得到可确认的版本配对和全包候选 |
| B · P0 | S06、S07，随后 S08 | 两包找回旧译、三包精确增量、局部失败可继续 |
| C · P1 | S09、S10、S11 | 上下文翻译、可编辑预览、成品范围及下次更新复用 |
| D · P2 | S12 | 用实测减少大包重复读取，完成真实安装联验 |

### S01　阻止安装选项错位（P0，无依赖）

- **落点**　改 `fomod/xml_fidelity.py`、`fomod/stages/xml.py`。新增 `fomod/xml_matching.py`，隔离跨版本身份判断与单文档定位。
- **实施**　从新版与历史 XML 提取步骤、分组、选项、字段及对应的安装源、目的路径、条件标志和图片信息。先按唯一安装行为配对，父级、图片和名称只作辅助。没有充分证据先保留新版并报告待核对。取消按位置自动复用，名称和描述分别决策。只改约定的显示字段，未知扩展中的同名标签、作者、版本、条件、路径不动。
- **验收与测试**　扩展 `test_fomod_xml_resource_fidelity.py`，新增 `application/fomod/test_xml_option_matching.py` 覆盖重排、插入、删除、同名、多选项共享文件、仅标志选项和无依据节点。先证明不会错套，S07 再验证采用后“红色”对应 Red.esp。把依赖同位置继承的命名空间测试改用有明确译文的输入，保留命名空间断言。无改动保持逐字节一致。

### S02　区分归档结果与翻译覆盖（P0，无依赖）

- **落点**　改 `fomod/stages/{translation,xml}.py`、`fomod/pipeline_result.py`、`ui/operations/{production,fomod_result,execution_result}.py`、`ui/tools/fomod/fomod_panel.py`。新增 `application/fomod/coverage.py` 集中计算两条入口共用的统计。
- **实施**　按插件和 XML 分开统计可翻译总数、已采用来源、明确保留原文、待处理、未译。每个字段只占一个终态，失败、原文变化和来源为附加信息。排除隐藏项，保留旧指标。把差异、原因及定位信息从阶段传到任务结果，按运行身份展示。归档成功只认实际发布引用。
- **验收与测试**　扩展 `test_fomod_typed_pipeline.py`、`ui/operations/test_fomod_execution_feedback.py`、`ui/tools/test_fomod_form_flow.py`。覆盖零词条、全部未译、相同原译、混合来源、仅 XML、已发布但清单失败。父面板、正式结果与兼容摘要数字一致，零分母不显示虚假满覆盖。

### S03　一次配对新版与历史插件（P0，无依赖）

- **落点**　改 `fomod/stages/{diff,migration_plan,translation}.py`、`fomod/pipeline.py`。新增 `fomod/plugin_pairing.py` 负责确定性配对，避免把规则放入目录差异工具。扩展翻译端口并同步正式与兼容装配。
- **实施**　根目录归一后优先同相对路径，校验记录身份。其次尝试唯一同名且记录兼容，再比较安装选项和记录定位。改名、同名多版本或记录冲突提供建议及原因。翻译直接消费已验证的配对清单，禁止自行再找同名文件。映射保留新版相对路径命名空间。
- **验收与测试**　新增 `application/fomod/test_plugin_pairing.py`，扩展 `test_fomod_typed_pipeline.py`。覆盖不同包裹层、目录移动、大小写、重名、重命名、缺旧包、新增和移除。同名分支不串译，不能用遍历顺序打破平局，配对清单缺失或过期不可沿用。

### S04　可选旧原包与三方输入（P0，依赖 S03）

- **落点**　改 `application/fomod/{runtime,models,manifest}.py`、`fomod/stages/{discover,extract,diff,migration_plan}.py`、`fomod/pipeline.py`、`ui/tools/fomod/{form_view,fomod_panel}.py`、`ui/operations/production.py`。
- **实施**　保留 `old_archive` 表示旧译包，追加可空旧原包参数，贯通预检、请求摘要、失效判断、运行规格、兼容入口及清单。三份输入分别检查、解包和选根。先建立旧原文与旧译的配对，再与新版比较。仅旧原包时只提供差异。旧版本关联不明时降为待确认，旧译语言不符不复用。新版与旧原包计算原文差异，避免把语言差异算成作者修改。
- **验收与测试**　扩展 `application/fomod/test_operation_task_entrypoint.py`、`test_fomod_archive_policy.py`、`test_fomod_staging_publish.py`、`ui/test_fomod_journey.py`。覆盖一包、两种双包、三包、旧原包被替换、旧译包版本不符、旧清单读回。旧调用无需增加参数。

### S05　全包收集与一次仲裁（P0，依赖 S01～S04）

- **落点**　改 `application/fomod/{pipeline,runtime,translation}.py`、`fomod/stages/{migration_plan,translation,xml}.py`、`fomod/pipeline.py`、`ui/operations/production.py`。新增 `application/fomod/review.py` 持有本次候选和决定，新增 `ui/tools/fomod/review_dialog.py` 负责批量选择，避免面板持有业务状态。
- **实施**　迁移阶段准备全包记录与 XML 候选，翻译和 XML 阶段分别收集结果。将现有循环内写回移至全包决定完成后、过滤前的独立应用步骤。遇到可仲裁项继续收集，硬错误仍停止。每项带来源、原因、字段身份和修订。区分配对、采用译文、转补翻、保留新版原文。批量操作只覆盖当前明确选中的同类条目。
- **任务边界**　沿用九阶段正式执行。仅分析或需要审校时结束准备工作，返回独立成果，不把缺少归档的准备结果传给发布成功映射。审校是成果状态，不占用等待用户的工作线程，不新增全局任务终态。确认后以新运行复核输入、决定和输出授权，重建必要暂存，复用有效结果。无交互调用返回可定位的未决诊断，不默认接受。无冲突直接完成。
- **交接与清理**　S05 先由本次应用会话按 Owner 和 Run ID 持有不可变候选，审校命令统一更新决定与修订。准备结果在进入过滤前返回，区分已分析、需审校与已发布。保存必要文本和引用后清理本次任务创建的暂存区。直到 S11 有持久成果前，仅承诺会话内可继续。测试取消、关闭和旧运行迟到时，不能清除其他任务或调用方提供的工作根目录。
- **验收与测试**　新增 `application/fomod/test_incremental_translation.py`、`ui/tools/test_fomod_review.py`，扩展 `test_fomod_tm_provenance.py`。首尾插件和 XML 的冲突一次列齐。取消或遗留冲突不发布，明确放弃后保留原文。旧决定不能应用到已变来源，重复确认不重复提交，清理临时区后仍能查看候选。

### S06　找回插件旧译并逐条判断变化（P0，依赖 S05）

- **落点**　新增 `fomod/plugin_migration.py` 区分三种插件的文本角色，改 `fomod/pipeline.py`、`application/fomod/translation.py`、`fomod/plugin_decisions.py`。复用 `fomod/plugin_publishing.py`、`translation_memory/library_tm_adapter.py` 和通用迁移结果类型，不改变其他入口的匹配策略。
- **实施**　按各来源语言、编码读取 inline 和本地化 Strings。把旧汉化插件读出的正文作为历史译文，旧原文只取配对原包或可信双语记录。按新版完整 EntryKey 建候选并保存历史定位、原文依据和采用方式。不能伪造相同指纹、捏造旧原文或把旧包所有条目直接标成已翻译。原译相同的 ESM/ESP 字段须区分未翻和明确保留。新增、变化、无依据分别按决策表分流。
- **验收与测试**　扩展 `application/fomod/test_workflow_closure_audit.py`、`application/fomod/test_plugin_publishing.py`、`test_fomod_sqlite_dictionary.py`。双包、空词典、AI 关闭，两个插件各有 Iron Sword 与旧“铁剑”，先列 2 条候选，批量采用后解包读回均为“铁剑”，未译 0。三包 5000 条合格历史译文中仅 3 条原文变化，应自动继承 4997 条，3 条进入复核。覆盖重复定位、ESL 标志、主文件变化、伴随文件缺失与编码，保留通用 stale 测试。

### S07　安装界面按字段增量复用（P0，依赖 S05）

- **落点**　改 `fomod/xml_matching.py`、`fomod/stages/xml.py`、`application/fomod/review.py`。复用 `xml_fidelity.py` 的解析、补丁与回读校验，新增 `fomod/xml_candidates.py` 承担版本对比和候选来源选择。
- **实施**　按文档角色匹配 ModuleConfig.xml 和 info.xml。先对齐选项，再分别比较显示名与描述。仅标题、步骤或组级字段需有唯一层级依据。新版无历史原文时走批量确认，歧义不继承。仅允许更新相应角色的显示名、描述和指定 name 属性。有效但无法保证改写保真的结构，在调用 AI 前提示并原样保留该文档，已提取可译项计为跳过并列明原因。解析失败和已执行补丁的校验失败仍阻断，不能吞错。
- **验收与测试**　扩展 S01 两个测试文件及 `test_fomod_pipeline.py`。重新打开实际 ZIP，验证红蓝重排后译名、描述、文件和标志一一对应，新增绿色不继承旧蓝色。单改描述不重译名称。覆盖 UTF-8/16、BOM、CDATA、换行、命名空间、图片、仅元数据和无 XML。保留底层拒绝有损补丁测试。

### S08　保留成功译文并单独重试（P0，依赖 S06、S07）

- **落点**　改 `fomod/plugin_decisions.py`、`fomod/pipeline.py`、`fomod/xml_candidates.py`、`application/fomod/review.py`、`ui/tools/fomod/review_dialog.py`。复用 `ai_translator/translator/auto_translator.py` 的插件翻译能力。由 `ReviewSession` 限制重试范围，`fomod/translation_failure.py` 区分单次失败与服务不可用。
- **实施**　按目标身份读回成功草稿，不因 failed_count 丢弃整批。区分超时、服务不可用、响应漏项等可恢复情况与取消、输入失配、程序异常。可恢复错误形成逐项诊断，整项服务失效停止继续请求该服务。仅重试仍失败且未人工修改的目标，生成新运行并关联原成果。重试修改的是候选，重新出包另走覆盖检查。关闭 AI 时两条路径均零调用。
- **验收与测试**　新增 `application/fomod/test_incremental_translation.py`、`application/fomod/test_xml_context_translation.py`，扩展 `application/fomod/test_workflow_closure_audit.py`、`test_fomod_typed_pipeline.py`。模拟第 99 个插件、XML 中间一条失败，先前成功译文保留，失败项写新版原文并可定位。重复重试、人工改写后重试不覆盖有效结果。取消不重试、不发布，程序异常不降级成漏翻。

### S09　按上下文批译并减少重复请求（P1，依赖 S08）

- **落点**　新增 `fomod/xml_translation.py` 封装分组请求与响应校验，改 `fomod/xml_candidates.py`、`fomod/plugin_decisions.py`。复用现有语言配置、术语来源和模型客户端，避免向 XML 解析器加入网络职责。
- **实施**　按步骤、选项组和模型容量分批，给出组名、邻项、字段角色、关联文件名、旧译参考和适用术语。仅发送必要文本，返回字段 ID 和译文。逐项校验缺失、重复、越界 ID、占位符、标记、文件名及换行。相同游戏、语言、原文、记录类型、字段、上下文及术语作用域才可共用本轮 AI 请求，每条分别验收和追溯。跨插件词典纯文本规则不变。
- **验收与测试**　新增 `application/fomod/test_xml_context_translation.py`，用假客户端核对请求数和落点。护甲和光照组的 Light 独立请求，同上下文重复项合并。模型乱序返回时译文仍对应正确字段，部分坏结果只重试相应字段，模型不能更改 XML 结构。目标语言切换不串用，取消后不再发下一批。

### S10　仅分析、可编辑预览与输出范围（P1，依赖 S08）

- **落点**　改 `ui/tools/fomod/{form_view,fomod_panel,review_dialog}.py`、`ui/operations/{production,execution_dialog}.py`、`application/fomod/{models,runtime}.py`、`fomod/stages/{filter,build}.py`、`fileops/filter_rules.py`。新增 `ui/tools/fomod/installer_preview.py` 展示安装树，新增 `fomod/output_references.py` 校验过滤后的实际引用，区别于单文件分类。
- **实施**　提供“仅分析”“开始翻译并打包”和可选打包前检查。仅分析允许无输出路径，不创建发布任务。普通路径内部完成预检，已有目标仍需明确授权。审校按未处理优先，复用工作台表格呈现、筛选和词典查询，修改仅提交至 S05 当前成果。树中可编辑名称和描述，查看图片、文件、来源，键盘可逐项处理。长任务在后台，关闭、取消、重开不重复启动。
- **输出**　区分标准覆盖包、含脚本、仅插件、仅安装界面和自定义，保留原有预设兼容映射。仅插件带必要 Strings，明确不含安装器。仅界面跳过插件翻译，保留元数据和必要图片。预览展示文件、保留或剔除理由、未压缩大小和原 MOD 依赖。检查 file/folder 源、条件分支、空选项和预览图。覆盖包中明确依赖原包的缺项列为提示，必要文件误删、指向错误或宣称独立可装却缺源时阻止发布。不能自动补回全部游戏资源。
- **验收与测试**　扩展 `ui/test_fomod_journey.py`、`ui/tools/test_fomod_form_flow.py`、`ui/operations/test_fomod_execution_feedback.py`、`test_fomod_xml_resource_fidelity.py`。仅分析无网络、无词典写入、无成品。预览与最终归档清单一致，编辑后解包读回。验证零项、长描述、缩放、键盘焦点、后台取消、目标变化重查及无工程启动。

### S11　任务中心回看与下次更新复用（P1，依赖 S08）

- **落点**　新增 `application/fomod/history.py` 定义必要双语证据与查询范围，新增 `persistence/task_store/fomod_results.py` 适配 FOMOD 独有的 XML 字段定位和插件配对。接入 `persistence/task_store/__init__.py`、`ui/shell/task_navigation.py`、`ui/tools/fomod/{history_picker,history_view,review_dialog}.py`、`fomod/personal_dictionary.py`。复用 `translation_memory/library.py` 的个人库写入操作。
- **实施**　按 Owner 与 Run ID 保存有版本的必要成果，含游戏、语言方向、来源版本、记录或 XML 字段身份、原文、译文、确认状态和来源链。不保存整包、模型凭据或临时目录依赖。任务中心提供只读回看和打开输出目录。本次运行在审校窗口重试，重启后需在新任务中选择历史成果和新版包。用户选定历史成果后按 S06、S07 规则对齐。明确选择“存入个人词典”才写入符合阶段 1/3/5、原译非空且有可信依据的插件记录。未核实的推定旧译即使批量采用也不能自动升级为可信历史。
- **验收与测试**　新增 `persistence/task_store/test_fomod_results.py`，扩展 `ui/test_task_center.py`、`test_fomod_sqlite_dictionary.py`。无活动工程重启可读，删除旧归档后仍能用已确认双语记录判断新变化。缺新版源只能查看不能重发。错语言、同名异包、未确认条目不自动套用。保存失败保留内存成果和已发布归档，删除任务不删除用户文件或词典。

### S12　大包处理与发布联验（P2，依赖 S09～S11）

- **落点**　测量 `fomod/stages/{extract,filter,build,fingerprint}.py`、`fomod/builder.py`、`fileops/archive/{inspector,extractor}.py`、`application/fomod/publish.py`。只修改实测重复读取的环节。新增 `performance/test_fomod_large_archive.py` 隔离大包基准。
- **实施**　固定含大量剔除资源和同名补丁的合成包，记录读取字节、遍历及解析次数、峰值临时空间、耗时、AI 调用数。先复用同轮清单和配对，消除重复分类。仅当格式支持、全成员已检查且能证明不会漏掉引用时才选择性解压。否则完整解压。保留独立输入变更检测、过滤到组装间的篡改检查、重开归档和提交守卫。
- **验收与测试**　相同环境比较优化前后各三次中位数，至少一项重复 I/O 指标下降，逐文件内容、过滤决定、诊断和发布安全测试不退化。执行 `test_fomod_archive_policy.py`、`test_fomod_staging_publish.py` 及下列综合验证。实机联验不依赖性能优化合入。

## 综合验证与交付

1. 每个 Story 先执行 `uv run pytest tests/<对应文件> -q`。涉及桌面流程需同时走正式操作入口和兼容入口，假客户端只替代模型调用，保留真实插件二进制、压缩、重开、XML 和 Strings 回读。新增耗时用例标记 slow，真实外部安装器联验标记 integration，真实模型测试另标 llm。
2. PowerShell 下执行以下回归。短临时路径只用于排除已观察到的 Windows 长路径干扰，须另测默认临时目录并记录差异。使用全新目录，验证归属后清理。

   ```powershell
   $cases = rg --files tests | Where-Object { $_ -match 'fomod' -and $_ -match 'test_.*\.py$' }
   uv run pytest -q @cases tests/test_key_migrator.py tests/ui/test_task_center.py tests/persistence/task_store/test_independent_lifecycle.py
   uv run ruff check src tests
   uv run ruff format --check src tests
   ```

3. 发布前用可使用的真实样包在隔离 MO2 配置中对比原版与译版。至少覆盖同名可选 ESP、条件联动、重排、图片和本地化插件。按声明的覆盖包使用方式先准备原 MOD，记录选择、实际安装文件、目标位置和安装后文本。仅插件产物按清单验证。未取得样包、安装器或真实模型时，单列未验证项，不用离线结果代替。

## 兼容、风险与回退

- **行为变化**　FR15.5 的“同名复用”改按可验证的选项身份和字段判断。FR15.4 的原文变化继续列入复核。已知变化的 AI 新译需确认或明确保留原文。FR4.1 未解决冲突继续阻止发布。旧原包、批量采用、局部失败出包及输出预设已接入，需求与 ADR 尚未修订。
- **兼容方向**　旧参数和旧结果字段保留，新增字段给出缺省值。发布清单 v1 继续可读，三方运行需要的新字段采用明确版本并测试往返，不能将缺失历史信息当作完全匹配。独立成果优先复用任务目录和既有清理周期，不升级项目或词典库。模型调用与入库分开授权。
- **回退**　配对不可靠就降为待确认，禁止恢复按 XML 位置继承。上下文批译失败可退回单项补翻。历史存储不可用时保留本次成果和手动选包。性能优化可退回全量读取。任何回退都走新版快照、暂存、验证与原子发布。
- **假设与待定项**　假设用户提供的旧原包和旧译包属于同一版本，发现版本或结构矛盾时不自动配对。暂定无历史依据的同键旧译统一批量确认，普通未译允许出包。批量采用是否需要预设为自动、历史成果是否需要独立于任务保留期长期保存，待真实更新样包体验后再决定。本期不增加相应设置。
