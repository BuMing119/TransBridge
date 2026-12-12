# TransBridge 全库审查 · 过度防御、重复确认与免责声明

2026-12-12 · 审查起点 `32e947db` · 只记录问题，未改动产品代码、交互、需求或测试。

**共 117 条审查记录，建议先看其中 16 条。** [白话版按使用场景列出现在会遇到什么、怎样改更顺手](defensive-behavior-plain-2026-12-12.md)。

最需要先处理的是用户作决定时看到的提示与实际操作不一致。拖入工程包时，同一窗口既说要导入，又说只会打开预览。助手可能在用户确认重新处理另一条请求之前，就打断当前对话。

每组按同一原因或同一项交互决定归并。重复出现的文案、相同分支及对应测试不重复计数。编号可单独引用，勾选框留给后续复核。可按[模块](#areas)、[现象](#symptoms)或[离线复核结果](#probes)定位，末尾列出[范围和验证命令](#evidence)。

## 建议先处理的 16 组

| 顺序 | 先核实什么 | 对应问题 |
| --- | --- | --- |
| 1 | 用户取消或只查看时，是否已经发生了操作 | [S01](#s01) 中断会话、[S02](#s02) 查询补写、[N06](#n06) 工程包导入 |
| 2 | 是否由无关条件拦住了正常输入 | [B01](#b01) 上传选择、[A01](#a01) 空术语库、[A02](#a02) 未选来源、[S22](#s22) 普通 JSON |
| 3 | 用户是否会因错误提示而修改错误对象、误判数据状态或付出额外成本 | [T01](#t01) 首次建索引、[T02](#t02) 术语发布、[B02](#b02) 导出阶段、[A03](#a03) 撇号触发修复 |
| 4 | 界面线程和文件处理是否承担可避免的工作 | [N10](#n10) 批量拖放、[B05](#b05) 确认 FOMOD、[S23](#s23) 初始化重试、[B09](#b09) 反复读取、[B10](#b10) 重复解析 |

**Major** 表示在列明的触发条件下，可能改变操作结果、误导关键决策、阻断正常流程，或引入明显的界面响应和资源风险。其余 **101 组为 Minor**，主要涉及操作打断、信息噪声和维护负担。严重度表示处理优先级，实测范围另列。

<a id="areas"></a>

## 按模块查找

| 模块 | 合计 | 其中 Major | 现行 | 需求 | 留存 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [N · 入口、拖放与工程](#area-n) | 20 | 2 | 16 | 2 | 2 |
| [W · 工作台、设置和任务中心](#area-w) | 11 | 0 | 10 | 1 | 0 |
| [P · ParaTranz 与同步](#area-p) | 10 | 0 | 9 | 1 | 0 |
| [A · AI 翻译、校对与报告](#area-a) | 15 | 3 | 13 | 0 | 2 |
| [T · 术语、译名方案、词典和历史](#area-t) | 14 | 2 | 14 | 0 | 0 |
| [S · 智能助手](#area-s) | 26 | 4 | 23 | 1 | 2 |
| [B · 文件识别、预检、存储和后台任务](#area-b) | 21 | 5 | 16 | 0 | 5 |
| **全库** | 117 | 16 | 101 | 5 | 11 |

- **现行** 表示从当前实现可以追到相关路径，其中一部分只在特定配置或失败条件下触发。标有“离线复核”的条目注明了实际走到哪一步。
- **需求** 表示现有要求约束了其中的名称、确认方式、反馈或权限。评估简化时要区分明确要求与实现额外增加的步骤。
- **留存** 指旧入口、模板、兼容代码、不可达分支或维护者注释。它们会增加维护成本，未计作已在当前桌面复现的弹窗。

<a id="symptoms"></a>

## 按现象查找

每组只归入一个主要现象。处理重复提示时，先确认用户是否还要作新决定。处理重复校验时，先确认两次检查之间的数据、权限或文件是否可能变化。

- **多余确认（14）**　[N01](#n01)、[N02](#n02)、[N03](#n03)、[N04](#n04)、[N05](#n05)、[N12](#n12)、[W01](#w01)、[P07](#p07)、[P08](#p08)、[T04](#t04)、[T05](#t05)、[S03](#s03)、[S06](#s06)、[S08](#s08)
- **通知打断（14）**　[N13](#n13)、[W09](#w09)、[P02](#p02)、[P03](#p03)、[P04](#p04)、[P05](#p05)、[P06](#p06)、[A09](#a09)、[A10](#a10)、[A11](#a11)、[T09](#t09)、[T12](#t12)、[S09](#s09)、[S10](#s10)
- **重复解释（28）**　[N14](#n14)、[N15](#n15)、[N17](#n17)、[N18](#n18)、[W04](#w04)、[W05](#w05)、[W08](#w08)、[P01](#p01)、[P09](#p09)、[P10](#p10)、[A12](#a12)、[A13](#a13)、[A14](#a14)、[A15](#a15)、[T07](#t07)、[T08](#t08)、[T11](#t11)、[T13](#t13)、[T14](#t14)、[S07](#s07)、[S12](#s12)、[S13](#s13)、[S15](#s15)、[S16](#s16)、[S17](#s17)、[S26](#s26)、[B07](#b07)、[B21](#b21)
- **误导提示（28）**　[N06](#n06)、[N08](#n08)、[N09](#n09)、[N11](#n11)、[N16](#n16)、[N19](#n19)、[N20](#n20)、[W02](#w02)、[W03](#w03)、[W06](#w06)、[W07](#w07)、[W10](#w10)、[W11](#w11)、[T01](#t01)、[T02](#t02)、[T03](#t03)、[T06](#t06)、[T10](#t10)、[S04](#s04)、[S05](#s05)、[S11](#s11)、[S14](#s14)、[S18](#s18)、[S25](#s25)、[B02](#b02)、[B03](#b03)、[B04](#b04)、[B20](#b20)
- **误拦或误操作（10）**　[A01](#a01)、[A02](#a02)、[A03](#a03)、[A04](#a04)、[A05](#a05)、[S01](#s01)、[S02](#s02)、[S19](#s19)、[S22](#s22)、[B01](#b01)
- **重复计算（13）**　[N10](#n10)、[A06](#a06)、[S20](#s20)、[S21](#s21)、[B05](#b05)、[B06](#b06)、[B09](#b09)、[B10](#b10)、[B11](#b11)、[B12](#b12)、[B13](#b13)、[B18](#b18)、[B19](#b19)
- **兼容与回退（10）**　[N07](#n07)、[A07](#a07)、[A08](#a08)、[S23](#s23)、[S24](#s24)、[B08](#b08)、[B14](#b14)、[B15](#b15)、[B16](#b16)、[B17](#b17)

**应保留的保护** 包括删除或覆盖的实际影响、未保存草稿、真实外发和模型费用、成员权限、档案解压与路径限制、文件完整性，以及跨等待、跨线程或提交前对可变数据的复核。确认对话框应让用户看见具体对象、后果与选择。结果未知时明确说明仍需核实。

<a id="area-n"></a>

## N · 入口、拖放与工程（20 组）

- [ ] <a id="n01"></a>**N01　切换已有翻译内容也要确认影响范围**　Minor · 现行 · 多余确认 · [离线复核](#probes)

  Ctrl+K 选“打开 demo”走“管理当前翻译内容”，先问是否检查影响范围。给出 `content_id` 时只切换已有内容，没给时打开菜单。

  **建议**　让导航直接执行。保留目标仍存在的检查，移除内容时再确认。

  定位　[shell/intent_composition.py:454](../../src/transbridge/ui/shell/intent_composition.py#L454) [L472](../../src/transbridge/ui/shell/intent_composition.py#L472) [L378](../../src/transbridge/ui/shell/intent_composition.py#L378) · [shell/action_catalog.py:281](../../src/transbridge/ui/shell/action_catalog.py#L281) · [shell/command_palette.py:265](../../src/transbridge/ui/shell/command_palette.py#L265) · [ui/context.py:307](../../src/transbridge/ui/context.py#L307)

  相关测试　[ui/test_command_palette_help.py:135](../../tests/ui/test_command_palette_help.py#L135)

- [ ] <a id="n02"></a>**N02　打开工具窗口前先问是否继续**　Minor · 现行 · 多余确认 · [离线复核](#probes)

  同一规则把 FOMOD、上传、下载、单个及批量导出窗口都当成提交。菜单分派默认已确认，搜索入口多一次泛问，连目标都未选。

  **建议**　按本步副作用定级，打开配置直接进入。保留远端覆盖、目标文件冲突和最终写入选择。

  定位　[shell/action_catalog.py:306](../../src/transbridge/ui/shell/action_catalog.py#L306) [L313](../../src/transbridge/ui/shell/action_catalog.py#L313) [L321](../../src/transbridge/ui/shell/action_catalog.py#L321) [L330](../../src/transbridge/ui/shell/action_catalog.py#L330) [L337](../../src/transbridge/ui/shell/action_catalog.py#L337) · [shell/intent_composition.py:152](../../src/transbridge/ui/shell/intent_composition.py#L152) [L290](../../src/transbridge/ui/shell/intent_composition.py#L290) [L366](../../src/transbridge/ui/shell/intent_composition.py#L366) [L468](../../src/transbridge/ui/shell/intent_composition.py#L468) · [operations/facade.py:165](../../src/transbridge/ui/operations/facade.py#L165) [L184](../../src/transbridge/ui/operations/facade.py#L184) [L192](../../src/transbridge/ui/operations/facade.py#L192)

  相关测试　[ui/test_command_palette_help.py:107](../../tests/ui/test_command_palette_help.py#L107)

- [ ] <a id="n03"></a>**N03　对象还没定就确认删除或恢复**　Minor · 现行 · 多余确认

  命令搜索对删除工程、删除或恢复还原点提前问一次，后面仍有具体对象的确认。无还原点时还会得到单按钮“无历史还原点”。

  **建议**　只在对象和后果明确时确认。列表为空直接显示空状态。

  定位　[shell/action_catalog.py:184](../../src/transbridge/ui/shell/action_catalog.py#L184) [L204](../../src/transbridge/ui/shell/action_catalog.py#L204) [L210](../../src/transbridge/ui/shell/action_catalog.py#L210) · [shell/intent_composition.py:226](../../src/transbridge/ui/shell/intent_composition.py#L226) [L250](../../src/transbridge/ui/shell/intent_composition.py#L250) [L468](../../src/transbridge/ui/shell/intent_composition.py#L468) · [coordinators/project_transfer_coordinator.py:17](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L17) [L123](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L123) [L140](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L140) · [coordinators/project_management_coordinator.py:46](../../src/transbridge/ui/coordinators/project_management_coordinator.py#L46)

- [ ] <a id="n04"></a>**N04　“重试”只打开任务中心**　Minor · 现行 · 多余确认

  任务重试描述为谨慎操作，命令搜索按此等级询问，但处理函数和查看任务完全相同，尚未选重试对象。

  **建议**　入口明确为前往任务中心。只对实际重试可能重复的写入或费用说明后果。

  定位　[shell/action_catalog.py:419](../../src/transbridge/ui/shell/action_catalog.py#L419) [L423](../../src/transbridge/ui/shell/action_catalog.py#L423) · [shell/intent_composition.py:320](../../src/transbridge/ui/shell/intent_composition.py#L320) [L468](../../src/transbridge/ui/shell/intent_composition.py#L468) · [shell/command_palette.py:265](../../src/transbridge/ui/shell/command_palette.py#L265)

- [ ] <a id="n05"></a>**N05　拖入文件只预填也弹确认**　Minor · 需求 · 多余确认

  标准路径拖入可识别的 FOMOD 或已有译文时，先要求“打开候选计划”。后续只是把路径交给面板或导入草稿，仍须在里面操作。

  **建议**　若调整非插件确认约定，直接打开预填草稿。保留归档检查、导入目标选择和提交保护。

  定位　[ui/drop_review.py:46](../../src/transbridge/ui/drop_review.py#L46) [L73](../../src/transbridge/ui/drop_review.py#L73) · [shell/drop_controller.py:56](../../src/transbridge/ui/shell/drop_controller.py#L56) · [shell/tool_windows.py:322](../../src/transbridge/ui/shell/tool_windows.py#L322) · [fomod/fomod_panel.py:219](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L219) · [coordinators/parse_coordinator.py:43](../../src/transbridge/ui/coordinators/parse_coordinator.py#L43) [L57](../../src/transbridge/ui/coordinators/parse_coordinator.py#L57)

  需求　[docs/requirements.md:1653](../../docs/requirements.md#L1653) [L1687](../../docs/requirements.md#L1687)

  相关测试　[ui/test_accessibility_contracts.py:214](../../tests/ui/test_accessibility_contracts.py#L214)

- [ ] <a id="n06"></a>**N06　拖入工程包时，同一窗口既说要导入又说只看**　Major · 现行 · 误导提示 · [离线复核](#probes)

  标题写“检查并导入此工程包”，说明写“下一步仅打开编辑或预检页面”，按钮叫“打开候选计划”。点下去后，如果工程名称和标识都没有冲突，检查通过就会直接导入。

  **建议**　工程包显示“导入工程包”和文件名，明确会创建本地工程。保留真实导入确认和冲突处理。

  定位　[ui/drop_review.py:46](../../src/transbridge/ui/drop_review.py#L46) [L72](../../src/transbridge/ui/drop_review.py#L72) [L73](../../src/transbridge/ui/drop_review.py#L73) · [ui/drop_router.py:412](../../src/transbridge/ui/drop_router.py#L412) · [shell/intent_composition.py:360](../../src/transbridge/ui/shell/intent_composition.py#L360) · [coordinators/project_transfer_coordinator.py:224](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L224) [L234](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L234) [L261](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L261) · [project_store/archive.py:127](../../src/transbridge/persistence/project_store/archive.py#L127) [L172](../../src/transbridge/persistence/project_store/archive.py#L172)

  相关测试　[ui/test_accessibility_contracts.py:214](../../tests/ui/test_accessibility_contracts.py#L214)

- [ ] <a id="n07"></a>**N07　确认标记与实际路由脱节**　Minor · 现行 · 兼容与回退

  所有候选默认 `requires_confirmation=True`，实际由壳层另判插件、文件桌面和普通拖入，确认函数不读该标记。测试还断言标记为真。

  **建议**　只保留一个决定是否询问的来源。测试按具体入口验证跳转、选择或提交，保留公开 API 兼容。

  定位　[ui/drop_router.py:109](../../src/transbridge/ui/drop_router.py#L109) [L405](../../src/transbridge/ui/drop_router.py#L405) · [ui/drop_binding.py:85](../../src/transbridge/ui/drop_binding.py#L85) · [shell/drop_controller.py:35](../../src/transbridge/ui/shell/drop_controller.py#L35) [L46](../../src/transbridge/ui/shell/drop_controller.py#L46) [L52](../../src/transbridge/ui/shell/drop_controller.py#L52) [L61](../../src/transbridge/ui/shell/drop_controller.py#L61)

  相关测试　[ui/test_safe_drop_router.py:50](../../tests/ui/test_safe_drop_router.py#L50)

- [ ] <a id="n08"></a>**N08　要求选择却只允许关闭**　Minor · 现行 · 误导提示

  多文件混合或格式有歧义时返回 `NEEDS_CHOICE`。弹窗只提供禁用的确认和关闭，帮助却说能在确认窗口选择主来源，还重复保证取消安全。

  **建议**　区分可以选择与须重新拖入。给出实际可用的下一步，保持拒绝自动猜配。

  定位　[ui/drop_router.py:216](../../src/transbridge/ui/drop_router.py#L216) [L357](../../src/transbridge/ui/drop_router.py#L357) · [ui/drop_review.py:80](../../src/transbridge/ui/drop_review.py#L80) [L86](../../src/transbridge/ui/drop_review.py#L86) · [shell/context_help_topics.py:84](../../src/transbridge/ui/shell/context_help_topics.py#L84) [L88](../../src/transbridge/ui/shell/context_help_topics.py#L88)

- [ ] <a id="n09"></a>**N09　拒绝拖放时拿内部诊断当标题**　Minor · 现行 · 误导提示 · [离线复核](#probes)

  路径、数量、归档问题统一显示“无法提出安全的候选计划”，再显示代码、预算、恢复方式和“未解压也未执行”。无效拖放后复用窗口，有效候选的取消按钮仍为“关闭”。

  **建议**　标题直接写原因和限制值，详情放代码。按当前状态设置按钮和无障碍名称。

  定位　[ui/drop_router.py:192](../../src/transbridge/ui/drop_router.py#L192) [L242](../../src/transbridge/ui/drop_router.py#L242) [L331](../../src/transbridge/ui/drop_router.py#L331) [L431](../../src/transbridge/ui/drop_router.py#L431) · [ui/drop_review.py:68](../../src/transbridge/ui/drop_review.py#L68) [L80](../../src/transbridge/ui/drop_review.py#L80) [L89](../../src/transbridge/ui/drop_review.py#L89) · [shell/drop_controller.py:61](../../src/transbridge/ui/shell/drop_controller.py#L61)

- [ ] <a id="n10"></a>**N10　多文件拖放先在界面线程逐个检查，最后才要求单选**　Major · 现行 · 重复计算

  默认限额下，一次拖入 2 至 16 个有效文件时，软件先在界面线程逐个检查，最后才要求重新选择。普通文件的识别上限为 8 MiB，超过时可能只读开头或直接拒绝。

  **建议**　先按数量分流。若需识别混合类型或归档，后台做必要检查，保留大小、链接及归档限制。

  定位　[ui/drop_binding.py:55](../../src/transbridge/ui/drop_binding.py#L55) [L57](../../src/transbridge/ui/drop_binding.py#L57) · [ui/drop_router.py:60](../../src/transbridge/ui/drop_router.py#L60) [L61](../../src/transbridge/ui/drop_router.py#L61) [L192](../../src/transbridge/ui/drop_router.py#L192) [L201](../../src/transbridge/ui/drop_router.py#L201) [L216](../../src/transbridge/ui/drop_router.py#L216) [L326](../../src/transbridge/ui/drop_router.py#L326) [L330](../../src/transbridge/ui/drop_router.py#L330) [L342](../../src/transbridge/ui/drop_router.py#L342) [L389](../../src/transbridge/ui/drop_router.py#L389)

- [ ] <a id="n11"></a>**N11　把格式限制称为“不安全”**　Minor · 需求 · 误导提示

  非插件主来源的按钮、文件选择标题、选错入口的提示和每次添加的警告都强调“不安全”。实际差异是缺少插件结构、对话树和直接写回能力。

  **建议**　按格式命名，选择时一次说清缺失能力和已有译文入口。FR26.3 明定原名及确认，变更需同步约定。

  定位　[shell/project_creation_form.py:151](../../src/transbridge/ui/shell/project_creation_form.py#L151) · [shell/start_center_controller.py:233](../../src/transbridge/ui/shell/start_center_controller.py#L233) [L267](../../src/transbridge/ui/shell/start_center_controller.py#L267) [L272](../../src/transbridge/ui/shell/start_center_controller.py#L272) [L289](../../src/transbridge/ui/shell/start_center_controller.py#L289)

  需求　[docs/requirements.md:1622](../../docs/requirements.md#L1622)

  相关测试　[ui/test_project_creation_form.py:159](../../tests/ui/test_project_creation_form.py#L159) [L167](../../tests/ui/test_project_creation_form.py#L167) [L243](../../tests/ui/test_project_creation_form.py#L243) [L266](../../tests/ui/test_project_creation_form.py#L266) · [ui/test_project_creation_file_workflow.py:74](../../tests/ui/test_project_creation_file_workflow.py#L74)

- [ ] <a id="n12"></a>**N12　冲突副本先问再命名**　Minor · 现行 · 多余确认

  工程标识冲突时，先解释新工程和版本标识并问是否继续，答是才进入必需的副本命名。

  **建议**　用“作为副本导入”命名窗口承接选择，保留可取消和重名检查。

  定位　[coordinators/project_transfer_coordinator.py:239](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L239) [L251](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L251)

- [ ] <a id="n13"></a>**N13　导出成功必须点确定**　Minor · 现行 · 通知打断

  选好工程包路径、保存并导出后，再弹一个只有路径的“导出完成”。

  **建议**　用可复制路径或打开目录的非模态回执，失败仍反馈。

  定位　[coordinators/project_transfer_coordinator.py:202](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L202) [L214](../../src/transbridge/ui/coordinators/project_transfer_coordinator.py#L214)

- [ ] <a id="n14"></a>**N14　移除翻译内容时反复解释无法恢复的情况**　Minor · 现行 · 重复解释

  确认框列出来源及翻译状态后，又分别讲重开、重导都无法保证恢复。真正可能丢失的工程内编辑埋在末尾。

  **建议**　明确会移除哪份内容、丢失哪些编辑和磁盘文件是否保留。保留默认取消和确认后的版本复核。

  定位　[workbench/widget.py:473](../../src/transbridge/ui/workbench/widget.py#L473) [L485](../../src/transbridge/ui/workbench/widget.py#L485)

- [ ] <a id="n15"></a>**N15　旧版打开文件流程反复说明点“否”的效果**　Minor · 留存 · 重复解释

  旧流程遇到同一份来源时，询问覆盖前先说选择“否”会保留原集合，取消后又报保留。判断依据是来源标识或路径。当前打开文件入口已改用 OpenFileCoordinator，未发现它调用这段逻辑。

  **建议**　如果仍要维护旧入口，用“覆盖 / 取消”表达选择。保留覆盖前询问及窗口关闭后的目标核对。

  定位　[coordinators/parse_coordinator.py:29](../../src/transbridge/ui/coordinators/parse_coordinator.py#L29) [L35](../../src/transbridge/ui/coordinators/parse_coordinator.py#L35) [L183](../../src/transbridge/ui/coordinators/parse_coordinator.py#L183) [L406](../../src/transbridge/ui/coordinators/parse_coordinator.py#L406) [L415](../../src/transbridge/ui/coordinators/parse_coordinator.py#L415) · [ui/source_hydration.py:118](../../src/transbridge/ui/source_hydration.py#L118) · [workbench/step1.py:216](../../src/transbridge/ui/workbench/step1.py#L216) [L440](../../src/transbridge/ui/workbench/step1.py#L440)

  需求　[docs/requirements.md:1588](../../docs/requirements.md#L1588)

- [ ] <a id="n16"></a>**N16　工程恢复页插入无关的完整工程保证**　Minor · 现行 · 误导提示

  缺失或损坏时介绍可复制、可补充来源，结尾又说明完整工程不受原路径影响，混淆当前受损的对象。

  **建议**　只交代当前还能做什么、需要补哪份来源。

  定位　[ui/project_recovery.py:90](../../src/transbridge/ui/project_recovery.py#L90)

- [ ] <a id="n17"></a>**N17　项目编码保存前后重复说明**　Minor · 现行 · 重复解释

  对话框已说保存不更改原文，成功通知又完整重复一次。

  **建议**　保留一次“通过更新来源重新读取”的入口，成功后只报告结果。

  定位　[ui/project_text_encoding_dialog.py:24](../../src/transbridge/ui/project_text_encoding_dialog.py#L24) · [coordinators/project_text_encoding_coordinator.py:100](../../src/transbridge/ui/coordinators/project_text_encoding_coordinator.py#L100)

- [ ] <a id="n18"></a>**N18　补充输入重复解释保留译文**　Minor · 现行 · 重复解释

  跳过、取消单项、没有同名候选和未对应预览各说一次保留。未对应预览一句同时说“仍保留”和“不会删除”。

  **建议**　一次显示未对应数及本次排除范围，后续只给实际进度和可选操作。

  定位　[ui/source_supplement_dialog.py:98](../../src/transbridge/ui/source_supplement_dialog.py#L98) · [ui/source_input_batch_dialog.py:234](../../src/transbridge/ui/source_input_batch_dialog.py#L234) · [coordinators/source_input_batch.py:169](../../src/transbridge/ui/coordinators/source_input_batch.py#L169) [L207](../../src/transbridge/ui/coordinators/source_input_batch.py#L207)

- [ ] <a id="n19"></a>**N19　保存和导入信息暴露内部控制流程**　Minor · 现行 · 误导提示

  保存失败称“已拒绝显示为保存成功”。迁移和建项把大写代码或“适配器”直接交给用户。另有“界面读取模型”只在旧解析流程中找到。

  **建议**　主行写未保存或不能导入的原因与下一步，技术代码和原异常进详情。

  定位　[ui/main_window.py:492](../../src/transbridge/ui/main_window.py#L492) · [coordinators/parse_coordinator.py:58](../../src/transbridge/ui/coordinators/parse_coordinator.py#L58) [L67](../../src/transbridge/ui/coordinators/parse_coordinator.py#L67) [L85](../../src/transbridge/ui/coordinators/parse_coordinator.py#L85) [L480](../../src/transbridge/ui/coordinators/parse_coordinator.py#L480) · [shell/start_center_controller.py:181](../../src/transbridge/ui/shell/start_center_controller.py#L181) [L222](../../src/transbridge/ui/shell/start_center_controller.py#L222) [L307](../../src/transbridge/ui/shell/start_center_controller.py#L307)

- [ ] <a id="n20"></a>**N20　失败模板还在解释为什么不展示重试按钮**　Minor · 留存 · 误导提示

  失败模板已切到查看详情，还解释“重试工厂”、新 Run ID。缺配置模板重复列出缺项并保证无关能力不被阻塞。当前 Qt 刷新只生成工程和内容态。

  **建议**　清理模板描述，测试检查能做什么、不可重试时无重试按钮。保留任务身份和幂等控制。

  定位　[guidance/state_machine.py:70](../../src/transbridge/ui/guidance/state_machine.py#L70) [L77](../../src/transbridge/ui/guidance/state_machine.py#L77) [L84](../../src/transbridge/ui/guidance/state_machine.py#L84) [L98](../../src/transbridge/ui/guidance/state_machine.py#L98) [L105](../../src/transbridge/ui/guidance/state_machine.py#L105) · [guidance/qt.py:195](../../src/transbridge/ui/guidance/qt.py#L195) [L222](../../src/transbridge/ui/guidance/qt.py#L222)

  相关测试　[guidance/test_state_matrix.py:94](../../tests/ui/guidance/test_state_matrix.py#L94)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-w"></a>

## W · 工作台、设置和任务中心（11 组）

- [ ] <a id="w01"></a>**W01　先确认移除，再提示无法“换源”**　Minor · 现行 · 多余确认

  多版本工程移除涉及基线的来源，读完警告点确认才得知“换源前需要先完成全部版本迁移，已拒绝产生无法打开的版本”。用户正在移除，界面也没有这个迁移动作。

  **建议**　能预判时在移除前提示多版本限制，提交仍核验基线。

  定位　[workbench/widget.py:478](../../src/transbridge/ui/workbench/widget.py#L478) [L497](../../src/transbridge/ui/workbench/widget.py#L497) [L507](../../src/transbridge/ui/workbench/widget.py#L507) · [projects/source_commands.py:308](../../src/transbridge/application/projects/source_commands.py#L308)

  相关测试　[projects/test_source_commands.py:349](../../tests/application/projects/test_source_commands.py#L349)

- [ ] <a id="w02"></a>**W02　写入失败统一要求刷新或重开**　Minor · 现行 · 误导提示

  译文清空和状态修改的失败处理各自拼接“未改变，请刷新后重试”。已有领域原因与万能恢复指令可能不符。

  **建议**　共享按错误分类的提示，版本过期才让用户刷新。保留各自的写入判断和实际提交前校验。

  定位　[workbench/translation_reset.py:70](../../src/transbridge/ui/workbench/translation_reset.py#L70) [L75](../../src/transbridge/ui/workbench/translation_reset.py#L75) [L85](../../src/transbridge/ui/workbench/translation_reset.py#L85) · [workbench/translation_stage_action.py:67](../../src/transbridge/ui/workbench/translation_stage_action.py#L67) [L72](../../src/transbridge/ui/workbench/translation_stage_action.py#L72) [L84](../../src/transbridge/ui/workbench/translation_stage_action.py#L84)

- [ ] <a id="w03"></a>**W03　下载入口缺失却解释执行架构**　Minor · 现行 · 误导提示

  卡片无法分派时先说必须通过同步计划，再说入口不可用，最后保证没有修改本地内容。写回卡片也将服务装配问题交给用户重开。

  **建议**　不可用时在控件说明原因，给出实际可用入口。保留无法分派时禁止写入。

  定位　[cards/download_card.py:32](../../src/transbridge/ui/workbench/cards/download_card.py#L32) · [cards/write_card.py:69](../../src/transbridge/ui/workbench/cards/write_card.py#L69) [L78](../../src/transbridge/ui/workbench/cards/write_card.py#L78)

  相关测试　[ui/test_download_plan_routing.py:64](../../tests/ui/test_download_plan_routing.py#L64)

- [ ] <a id="w04"></a>**W04　任务“重新准备”预告整个流程**　Minor · 现行 · 重复解释

  可用动作已有“重新准备…”按钮，说明区却以重审范围、预检、确认和“不自动重放”替代任务名与状态。无可用动作时还可能显示“输入标识”“已注册”等实现细节。

  **建议**　保留当前任务状态和真正不可用的原因，按钮提示只说明会打开配置。

  定位　[actions/task_center.py:104](../../src/transbridge/application/tasks/actions/task_center.py#L104) [L111](../../src/transbridge/application/tasks/actions/task_center.py#L111) [L118](../../src/transbridge/application/tasks/actions/task_center.py#L118) [L120](../../src/transbridge/application/tasks/actions/task_center.py#L120) · [task_center/panel.py:223](../../src/transbridge/ui/shell/task_center/panel.py#L223) [L249](../../src/transbridge/ui/shell/task_center/panel.py#L249) [L265](../../src/transbridge/ui/shell/task_center/panel.py#L265)

  相关测试　[ui/test_desktop_task_navigation.py:192](../../tests/ui/test_desktop_task_navigation.py#L192)

- [ ] <a id="w05"></a>**W05　自动判断按钮解释内部复用规则**　Minor · 现行 · 重复解释

  工作台同一提示讲自动判断、复用、取消、重试，用户需要先推断此刻按钮干什么。译名方案帮助又解释“术语映射投影”和基础存储。

  **建议**　按运行状态只说眼前动作，帮助用预览与工程译文的关系解释作用范围。

  定位　[workbench/terminology_profile_bar.py:86](../../src/transbridge/ui/workbench/terminology_profile_bar.py#L86) · [shell/context_help_topics.py:472](../../src/transbridge/ui/shell/context_help_topics.py#L472)

- [ ] <a id="w06"></a>**W06　设置页的笼统警告**　Minor · 现行 · 误导提示

  高级设置先强调“MCP 暴露面”和“仅在了解其影响时修改”。没有说明哪一项会扩大可写范围。

  **建议**　在管理白名单、传输和写入策略旁说明具体后果，保留权限默认值与验证。

  定位　[settings/advanced_page.py:19](../../src/transbridge/ui/settings/advanced_page.py#L19) [L32](../../src/transbridge/ui/settings/advanced_page.py#L32) [L39](../../src/transbridge/ui/settings/advanced_page.py#L39) [L54](../../src/transbridge/ui/settings/advanced_page.py#L54)

- [ ] <a id="w07"></a>**W07　连接检测过度兜底**　Minor · 现行 · 误导提示

  所有 `critical` 结果统一替换成检查地址、模型和凭据。修改输入后，即使用户只在编辑，也持续提醒重新验证。

  **建议**　区分未测试、原结果过期和失败。保留经过脱敏的可操作原因，拒绝旧结果覆盖新配置。

  定位　[settings/connection_checks.py:99](../../src/transbridge/ui/settings/connection_checks.py#L99) [L109](../../src/transbridge/ui/settings/connection_checks.py#L109) [L112](../../src/transbridge/ui/settings/connection_checks.py#L112) [L126](../../src/transbridge/ui/settings/connection_checks.py#L126)

- [ ] <a id="w08"></a>**W08　额外解释收录状态的反例**　Minor · 现行 · 重复解释

  词典页列出自动收录状态后又反向列举“有疑问”，主库删除框再保证个人库不受影响。

  **建议**　保留收录范围、降级后的行为及删除对象和条数。

  定位　[settings/dictionary_page.py:112](../../src/transbridge/ui/settings/dictionary_page.py#L112) [L481](../../src/transbridge/ui/settings/dictionary_page.py#L481)

- [ ] <a id="w09"></a>**W09　手动存入或套用词典每次需关闭结果框**　Minor · 需求 · 通知打断

  无变化、零命中也必须点确定。成功的分类数量有用，零结果没有后续选择。

  **建议**　如果调整既定交互，用非阻塞摘要保留命中数、状态和未命中数。保留失败处理和自动保存静默行为。

  定位　[shell/dictionary_commands.py:86](../../src/transbridge/ui/shell/dictionary_commands.py#L86) [L99](../../src/transbridge/ui/shell/dictionary_commands.py#L99) [L109](../../src/transbridge/ui/shell/dictionary_commands.py#L109)

  需求　[requirements/dictionary-ux-overhaul.md:83](../../docs/requirements/dictionary-ux-overhaul.md#L83) · [docs/requirements.md:1199](../../docs/requirements.md#L1199)

- [ ] <a id="w10"></a>**W10　正常等待预告失败**　Minor · 现行 · 误导提示

  选择同步目标，账号还在验证就要求用户设想失败并重验。成功路径也要读这条假设。

  **建议**　等待时仅显示进度，失败时再给重试或设置入口。

  定位　[workbench/remote_target_dialog.py:90](../../src/transbridge/ui/workbench/remote_target_dialog.py#L90) [L163](../../src/transbridge/ui/workbench/remote_target_dialog.py#L163)

- [ ] <a id="w11"></a>**W11　操作未开始就暴露实现术语**　Minor · 现行 · 误导提示

  对话编辑和工作台无法取工程数据时提示“工程权威快照不可用”。与用户真正能处理的未加载、草稿、版本变化混在一起。

  **建议**　分别说清当前是否可编辑及草稿去向，技术状态放日志。

  定位　[dialogue/editing.py:91](../../src/transbridge/ui/dialogue/editing.py#L91) [L94](../../src/transbridge/ui/dialogue/editing.py#L94) · [ui/entry_projection.py:22](../../src/transbridge/ui/entry_projection.py#L22)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-p"></a>

## P · ParaTranz 与同步（10 组）

- [ ] <a id="p01"></a>**P01　浏览项目时重复强调绑定不变**　Minor · 现行 · 重复解释

  云端项目空白页和“设为同步目标”按钮提示都保证浏览不会改变绑定。绑定完成另弹成功框。

  **建议**　在选择区清楚标记当前目标，完成后就地更新。保留明确绑定动作、成员身份和连接变化检查。

  定位　[paratranz/widget.py:184](../../src/transbridge/ui/paratranz/widget.py#L184) · [paratranz/project_panel.py:117](../../src/transbridge/ui/paratranz/project_panel.py#L117) [L337](../../src/transbridge/ui/paratranz/project_panel.py#L337) [L356](../../src/transbridge/ui/paratranz/project_panel.py#L356)

- [ ] <a id="p02"></a>**P02　单条保存成功反复打断编辑**　Minor · 现行 · 通知打断

  未进入同步、无匹配、未勾选、取消批量同步这四种情况，任一种都会弹一次“保存成功”。实际同步成功则弹出带同步条数的结果框。

  **建议**　就地显示已保存和同步数量。保留是否批量同步的选择及部分失败的两段结果。

  定位　[paratranz/string_detail_dialog.py:361](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L361) [L385](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L385) [L395](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L395) [L398](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L398) [L425](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L425) [L432](../../src/transbridge/ui/paratranz/string_detail_dialog.py#L432)

- [ ] <a id="p03"></a>**P03　常规云端操作成功都要关闭弹窗**　Minor · 现行 · 通知打断

  创建、改名等项目更新、删除完成、文件操作及用户资料保存均用单按钮成功框。部分操作刚做过真实确认。

  **建议**　在列表或详情反馈对象及结果，删除前的确认、失败和结果未知状态各自保留。

  定位　[paratranz/project_panel.py:392](../../src/transbridge/ui/paratranz/project_panel.py#L392) · [paratranz/overview_tab.py:402](../../src/transbridge/ui/paratranz/overview_tab.py#L402) [L438](../../src/transbridge/ui/paratranz/overview_tab.py#L438) · [paratranz/files_tab.py:334](../../src/transbridge/ui/paratranz/files_tab.py#L334) · [paratranz/user_dialog.py:191](../../src/transbridge/ui/paratranz/user_dialog.py#L191)

- [ ] <a id="p04"></a>**P04　必填和格式错误再开一层窗口**　Minor · 现行 · 通知打断

  项目名、讨论标题、词条键和原文、术语原译文、成员及收件人 ID 都在弹窗内提交后再用警告框拦截。

  **建议**　输入框旁标明缺项或整数格式，焦点回到错误字段。保留提交及服务端校验。

  定位　[project_dialogs/new_project.py:84](../../src/transbridge/ui/paratranz/project_dialogs/new_project.py#L84) · [project_dialogs/edit_project.py:88](../../src/transbridge/ui/paratranz/project_dialogs/edit_project.py#L88) · [paratranz/issues_tab.py:72](../../src/transbridge/ui/paratranz/issues_tab.py#L72) · [string_dialogs/create_string.py:76](../../src/transbridge/ui/paratranz/string_dialogs/create_string.py#L76) · [term_dialogs/form.py:73](../../src/transbridge/ui/paratranz/term_dialogs/form.py#L73)

  续　[paratranz/members_tab.py:205](../../src/transbridge/ui/paratranz/members_tab.py#L205) · [paratranz/mails_dialog.py:451](../../src/transbridge/ui/paratranz/mails_dialog.py#L451)

- [ ] <a id="p05"></a>**P05　只读列表加载失败抢焦点**　Minor · 现行 · 通知打断

  文件、成员、术语列表读取失败，弹窗要求点确定后回页面点刷新。贡献、私信等读取错误也占模态窗口。

  **建议**　在对应表格显示失败和就地重试，保留项目切换后的迟到结果过滤。

  定位　[paratranz/files_tab.py:242](../../src/transbridge/ui/paratranz/files_tab.py#L242) · [paratranz/members_tab.py:135](../../src/transbridge/ui/paratranz/members_tab.py#L135) · [paratranz/terms_tab.py:222](../../src/transbridge/ui/paratranz/terms_tab.py#L222) [L395](../../src/transbridge/ui/paratranz/terms_tab.py#L395) · [paratranz/contribution_tab.py:201](../../src/transbridge/ui/paratranz/contribution_tab.py#L201) · [paratranz/mails_dialog.py:213](../../src/transbridge/ui/paratranz/mails_dialog.py#L213)

- [ ] <a id="p06"></a>**P06　可选文件筛选失败阻塞全部词条查询**　Minor · 现行 · 通知打断

  文件列表失败仍可查全部词条，却要求先选重试或取消，还要解释取消后可以继续。

  **建议**　让全量查询可用，在筛选框提供重试。避免将空筛选结果误作文件为空。

  定位　[paratranz/strings_tab.py:248](../../src/transbridge/ui/paratranz/strings_tab.py#L248)

- [ ] <a id="p07"></a>**P07　按钮开头写着“否”，点击后却会保存默认规则到云端**　Minor · 需求 · 多余确认

  项目所有者首次上传且云端还没有规则时，点“否，使用默认权限并继续”会将默认规则保存到该云端项目。保存成功后还要再点一次“继续”才能选择上传方式。此时尚未上传译文。

  **建议**　按钮写明“把默认规则保存到云端并继续”，成功后在下一页显示已选规则。保留取消和保存失败时的重试。

  定位　[operations/upload_policy_flow.py:84](../../src/transbridge/ui/operations/upload_policy_flow.py#L84) [L88](../../src/transbridge/ui/operations/upload_policy_flow.py#L88) [L96](../../src/transbridge/ui/operations/upload_policy_flow.py#L96) [L99](../../src/transbridge/ui/operations/upload_policy_flow.py#L99) · [operations/categorized_upload_bridge.py:43](../../src/transbridge/ui/operations/categorized_upload_bridge.py#L43)

  需求　[requirements/paratranz-upload-policy.md:20](../../docs/requirements/paratranz-upload-policy.md#L20) [L28](../../docs/requirements/paratranz-upload-policy.md#L28)

  相关测试　[operations/test_upload_policy_flow.py:53](../../tests/ui/operations/test_upload_policy_flow.py#L53)

- [ ] <a id="p08"></a>**P08　仅一种上传方式可用也必须选**　Minor · 现行 · 多余确认

  项目限制普通或分类上传时，单选框已禁掉另一项并代选，仍单开一个“下一步”对话框。

  **建议**　非所有者且只能选一种时直接进入该方式。所有者保留规则编辑入口和后端权限复核。

  定位　[operations/categorized_upload_bridge.py:46](../../src/transbridge/ui/operations/categorized_upload_bridge.py#L46) · [operations/upload_mode_dialog.py:71](../../src/transbridge/ui/operations/upload_mode_dialog.py#L71) [L78](../../src/transbridge/ui/operations/upload_mode_dialog.py#L78) [L86](../../src/transbridge/ui/operations/upload_mode_dialog.py#L86)

- [ ] <a id="p09"></a>**P09　同步审阅同屏多次说还没执行**　Minor · 现行 · 重复解释

  顶部说未决定可跳过，逐行又说“暂时不会同步”“不影响其他翻译”，选择后重复“尚未执行”。底部和按钮再解释保存时机。

  **建议**　整窗只说明一次未决项处理和实际提交时机。逐行保留候选、已选项、不可用原因及查看与改选的区别。

  定位　[operations/sync_review_direction.py:26](../../src/transbridge/ui/operations/sync_review_direction.py#L26) [L31](../../src/transbridge/ui/operations/sync_review_direction.py#L31) · [operations/sync_review_dialog.py:63](../../src/transbridge/ui/operations/sync_review_dialog.py#L63) [L133](../../src/transbridge/ui/operations/sync_review_dialog.py#L133) [L149](../../src/transbridge/ui/operations/sync_review_dialog.py#L149) · [operations/sync_review_detail.py:228](../../src/transbridge/ui/operations/sync_review_detail.py#L228) [L237](../../src/transbridge/ui/operations/sync_review_detail.py#L237) [L246](../../src/transbridge/ui/operations/sync_review_detail.py#L246)

  相关测试　[operations/test_sync_review_dialog.py:122](../../tests/ui/operations/test_sync_review_dialog.py#L122) [L392](../../tests/ui/operations/test_sync_review_dialog.py#L392) · [operations/test_batch_download_dialog.py:515](../../tests/ui/operations/test_batch_download_dialog.py#L515)

- [ ] <a id="p10"></a>**P10　强制上传确认夹带后台算法**　Minor · 现行 · 重复解释

  真正的风险是覆盖云端人工译文，附文又讲逐文件比对及“非空”“空或纯空白”两遍条件。

  **建议**　保留目标、覆盖范围、跳过空白、明确授权及默认取消，把算法细节收起。

  定位　[operations/upload_mode_dialog.py:32](../../src/transbridge/ui/operations/upload_mode_dialog.py#L32) [L38](../../src/transbridge/ui/operations/upload_mode_dialog.py#L38) [L40](../../src/transbridge/ui/operations/upload_mode_dialog.py#L40) [L46](../../src/transbridge/ui/operations/upload_mode_dialog.py#L46)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-a"></a>

## A · AI 翻译、校对与报告（15 组）

- [ ] <a id="a01"></a>**A01　术语库判空与实际检索脱节**　Major · 现行 · 误拦或误操作

  有待翻译条目、无远端或恢复绑定，且检查器判定各来源的本地动态库和文件都为空时，启动窗口询问质量风险，默认选“否”。判空早于冻结工程术语，未考虑检索开关或优先级。已有项目术语、主动关闭检索、外部文件读取失败都可能被当作空库。

  **建议**　按本次实际加载结果区分关闭、为空和失败。正常空库用状态提示，保留用户选择降级及真实故障。

  定位　[ai_translator/task_launch.py:62](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L62) [L70](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L70) [L268](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L268) [L275](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L275) · [ai_translator/term_source_inspector.py:14](../../src/transbridge/ui/tools/ai_translator/term_source_inspector.py#L14) [L37](../../src/transbridge/ui/tools/ai_translator/term_source_inspector.py#L37) · [ai_translator/run_request_preparation.py:98](../../src/transbridge/ui/tools/ai_translator/run_request_preparation.py#L98) · [ai_translator/project_terminology_runtime.py:86](../../src/transbridge/ai_translator/project_terminology_runtime.py#L86) · [ai_translator/term_database.py:153](../../src/transbridge/ai_translator/term_database.py#L153) [L169](../../src/transbridge/ai_translator/term_database.py#L169) [L218](../../src/transbridge/ai_translator/term_database.py#L218)

  相关测试　[tools/test_unified_task_runtime.py:269](../../tests/ui/tools/test_unified_task_runtime.py#L269)

- [ ] <a id="a02"></a>**A02　准备翻译时改动未选的文件，也可能让任务无法开始**　Major · 现行 · 误拦或误操作

  只选 A 时仍复制全部来源的每条元数据，并在界面线程逐项比较类型及 `vars`。准备期间未选的 B 发生修改或被移除，也可能导致 A 无法开始。有时提示“不能覆盖”，此时还没开始翻译。

  **建议**　限制完整快照和最终比较到真实依赖。保留全局身份唯一性、选中来源上下文、版本归属和相关并发校验。

  定位　[ai_translator/task_source_selection.py:85](../../src/transbridge/ui/tools/ai_translator/task_source_selection.py#L85) [L97](../../src/transbridge/ui/tools/ai_translator/task_source_selection.py#L97) · [ai_translator/task_session_preparation.py:61](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L61) [L67](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L67) [L97](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L97) [L105](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L105) [L145](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L145) [L153](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L153) [L243](../../src/transbridge/ui/tools/ai_translator/task_session_preparation.py#L243)

  相关测试　[tools/test_ai_session_preparation.py:82](../../tests/ui/tools/test_ai_session_preparation.py#L82) · [tools/test_ai_task_session.py:285](../../tests/ui/tools/test_ai_task_session.py#L285)

- [ ] <a id="a03"></a>**A03　普通英文撇号可能触发额外模型修复**　Major · 现行 · 误拦或误操作 · [离线复核](#probes)

  格式检查器按译文中单引号总数的奇偶判断是否闭合，`don't`、`O'Brien` 均被误报。启用修复后，离线替身确实收到了一条含 `don't` 的正常译文。实际启用模型时可能产生多余调用。

  **建议**　区分词内撇号与成对引号。保留真正未闭合引号的检测，补正常文本不进修复的用例。

  定位　[post_processor/format_validator.py:180](../../src/transbridge/ai_translator/post_processor/format_validator.py#L180) [L193](../../src/transbridge/ai_translator/post_processor/format_validator.py#L193) · [post_processor/post_processor.py:310](../../src/transbridge/ai_translator/post_processor/post_processor.py#L310) [L320](../../src/transbridge/ai_translator/post_processor/post_processor.py#L320) [L335](../../src/transbridge/ai_translator/post_processor/post_processor.py#L335)

  相关测试　[post_processor/test_format_validator.py:27](../../tests/ai_translator/post_processor/test_format_validator.py#L27) [L32](../../tests/ai_translator/post_processor/test_format_validator.py#L32) [L39](../../tests/ai_translator/post_processor/test_format_validator.py#L39)

- [ ] <a id="a04"></a>**A04　同一未闭合括号报两次**　Minor · 现行 · 误拦或误操作 · [离线复核](#probes)

  单个左括号先按左右数量报错，再按栈报位置。实测 `test (` 产生两条同因告警。

  **建议**　合并同一位置同一原因，保留交叉嵌套和位置证据。

  定位　[post_processor/format_validator.py:208](../../src/transbridge/ai_translator/post_processor/format_validator.py#L208) [L221](../../src/transbridge/ai_translator/post_processor/format_validator.py#L221)

- [ ] <a id="a05"></a>**A05　重复列出同一个零宽字符，建议移除正常连接符**　Minor · 现行 · 误拦或误操作 · [离线复核](#probes)

  枚举中重复写入 `U+FEFF`，出现一次就在同一条诊断里列出两遍。含 `U+200D` 的组合表情也被建议移除连接符，可能拆开字符。

  **建议**　按字符及语境判定，区分异常标记与正常连接，列表去重。

  定位　[post_processor/format_validator.py:315](../../src/transbridge/ai_translator/post_processor/format_validator.py#L315) [L327](../../src/transbridge/ai_translator/post_processor/format_validator.py#L327)

- [ ] <a id="a06"></a>**A06　同配置逐插件重复预检**　Minor · 现行 · 重复计算

  刷新候选和启动检查都按来源调用预检，路径已不参与公共配置判断。空术语文件也可能为每个插件重读。

  **建议**　在同一次检查内复用配置、目录和共享文件结果。保留逐来源分组判断、动态库以及真正启动时的复核。

  定位　[ai_translator/_window_actions.py:104](../../src/transbridge/ui/tools/ai_translator/_window_actions.py#L104) · [ai_translator/task_launch.py:53](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L53) [L62](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L62) · [ai_translator/run_spec.py:118](../../src/transbridge/ui/tools/ai_translator/run_spec.py#L118) · [preflight/ai.py:83](../../src/transbridge/application/preflight/ai.py#L83) · [ai_translator/term_source_inspector.py:24](../../src/transbridge/ui/tools/ai_translator/term_source_inspector.py#L24)

- [ ] <a id="a07"></a>**A07　旧预检分支仍由测试维护**　Minor · 留存 · 兼容与回退

  `preflight_candidates` 未查到生产调用，`require_ready` 留有修改配置和警告的旧路径，当前启动另走异步检查与降级选择。

  **建议**　先验证外部兼容性，测试覆盖实际启动路径，逐步收起重复分支。

  定位　[ai_translator/_window_actions.py:18](../../src/transbridge/ui/tools/ai_translator/_window_actions.py#L18) [L30](../../src/transbridge/ui/tools/ai_translator/_window_actions.py#L30) · [ai_translator/task_launch.py:254](../../src/transbridge/ui/tools/ai_translator/task_launch.py#L254)

  相关测试　[tools/test_mixed_preflight.py:178](../../tests/ui/tools/test_mixed_preflight.py#L178)

- [ ] <a id="a08"></a>**A08　恢复任务时再次检查已被前置返回排除的版本**　Minor · 留存 · 兼容与回退

  非重启且 `recovery_contract` 为 2 已直接返回冻结来源，下游 `strict` 再测试同一条件永远不成立。

  **建议**　只保留下游仍可能命中的旧任务条件，继续验证冻结来源及任务身份。

  定位　[ai_translator/task_source_selection.py:161](../../src/transbridge/ui/tools/ai_translator/task_source_selection.py#L161) [L173](../../src/transbridge/ui/tools/ai_translator/task_source_selection.py#L173)

- [ ] <a id="a09"></a>**A09　模型下载完成抢回窗口**　Minor · 现行 · 通知打断

  下载结束同时更新状态与弹消息。最小化后应用重新激活还会还原窗口再弹，失败时也有两处反馈。

  **建议**　在原处显示结果和重试，尊重最小化。保留删除当前模型的二次确认。

  定位　[ai_translator/embedding_model_dialog.py:348](../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py#L348) [L354](../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py#L354) [L372](../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py#L372) [L397](../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py#L397)

  需求　[docs/requirements.md:199](../../docs/requirements.md#L199)

  相关测试　[tools/test_embedding_model_dialog.py:179](../../tests/ui/tools/test_embedding_model_dialog.py#L179) [L214](../../tests/ui/tools/test_embedding_model_dialog.py#L214)

- [ ] <a id="a10"></a>**A10　保存预设和导出工作流强制回执**　Minor · 现行 · 通知打断

  成功时单独弹“已保存”或“已导出”，用户没有需要选择的操作。

  **建议**　就地显示预设名或输出路径，保留写入失败信息。

  定位　[ai_translator/ai_translator_window.py:430](../../src/transbridge/ui/tools/ai_translator/ai_translator_window.py#L430) · [ai_translator/custom_profile_controller.py:124](../../src/transbridge/ui/tools/ai_translator/custom_profile_controller.py#L124) [L141](../../src/transbridge/ui/tools/ai_translator/custom_profile_controller.py#L141)

- [ ] <a id="a11"></a>**A11　日志未就绪靠用户反复尝试**　Minor · 现行 · 通知打断

  展开日志时打开目录入口可点，路径尚不可用再弹窗请稍后重试。没有路径也不足以判断为权限故障。

  **建议**　按来源的实际路径启用，等待、缺失和打开失败分别提示。

  定位　[ai_translator/task_progress.py:104](../../src/transbridge/ui/tools/ai_translator/task_progress.py#L104) [L344](../../src/transbridge/ui/tools/ai_translator/task_progress.py#L344)

  相关测试　[tools/test_task_completion_flow.py:74](../../tests/ui/tools/test_task_completion_flow.py#L74)

- [ ] <a id="a12"></a>**A12　没有配置的说明出现两次**　Minor · 现行 · 重复解释

  自定义流程空配置时，选项区和底部预检都要求新建或导入。

  **建议**　留一个就近入口及启动按钮禁用原因，保留无障碍说明。

  定位　[ai_translator/custom_profile_view.py:82](../../src/transbridge/ui/tools/ai_translator/custom_profile_view.py#L82) · [ai_translator/custom_profile_controller.py:58](../../src/transbridge/ui/tools/ai_translator/custom_profile_controller.py#L58)

- [ ] <a id="a13"></a>**A13　恢复窗口摘要和正文重复保证**　Minor · 现行 · 重复解释

  未完成任务的摘要和正文都说继续时核验进度，旧任务还重复解释按当前配置重新校对。

  **建议**　摘要保留范围、进度及候选数。正文只说继续和重启的实质差别、配置变化及成本。

  定位　[ai_translator/task_recovery_prompt.py:35](../../src/transbridge/ui/tools/ai_translator/task_recovery_prompt.py#L35) [L105](../../src/transbridge/ui/tools/ai_translator/task_recovery_prompt.py#L105) [L113](../../src/transbridge/ui/tools/ai_translator/task_recovery_prompt.py#L113)

  相关测试　[tools/test_task_recovery_discovery.py:87](../../tests/ui/tools/test_task_recovery_discovery.py#L87) [L148](../../tests/ui/tools/test_task_recovery_discovery.py#L148)

- [ ] <a id="a14"></a>**A14　每条校对疑点都附免责声明**　Minor · 现行 · 重复解释

  同原文异译和参考术语差异逐条附“不代表错误”，工作簿摘要又列出不等于失败、不代表人工确认。密集阅读时遮住真正差异。

  **建议**　报告级解释一次“待复核”含义，逐条显示实际差异及语境。保持疑点、失败和人工确认统计独立。

  定位　[translation/proofread_advisory.py:43](../../src/transbridge/application/translation/proofread_advisory.py#L43) [L110](../../src/transbridge/application/translation/proofread_advisory.py#L110) · [translation/review_report.py:95](../../src/transbridge/application/translation/review_report.py#L95)

- [ ] <a id="a15"></a>**A15　重复说明统计次数不等于正确性**　Minor · 现行 · 重复解释

  每行冲突记录的统计口径、工作簿表头批注和异译审阅窗口都强调次数不能证明正确。读者需要的是计数单位、并列和译名差异。

  **建议**　保留一次统计规则和复核含义，明细专注于来源证据。

  定位　[infra/terminology_workbook.py:88](../../src/transbridge/infra/terminology_workbook.py#L88) · [infra/terminology_export.py:158](../../src/transbridge/infra/terminology_export.py#L158) · [terminology/conflict_review_dialog.py:143](../../src/transbridge/ui/tools/terminology/conflict_review_dialog.py#L143)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-t"></a>

## T · 术语、译名方案、词典和历史（14 组）

- [ ] <a id="t01"></a>**T01　首次建索引失败却保证有旧索引**　Major · 现行 · 误导提示

  无索引时自动刷新，取消或失败都显示“仍保留上一次完整索引”。第一次构建可能没有可用旧索引。

  **建议**　核实已有可用版本再提示保留。首次失败给出重试。

  定位　[history_search/history_view.py:228](../../src/transbridge/ui/tools/history_search/history_view.py#L228) [L378](../../src/transbridge/ui/tools/history_search/history_view.py#L378) [L387](../../src/transbridge/ui/tools/history_search/history_view.py#L387)

- [ ] <a id="t02"></a>**T02　术语失败后无依据承诺未覆盖**　Major · 现行 · 误导提示

  未知失败统一说已有术语库、草稿和历史不会被覆盖。更新日志失败又先转为无错误码的异常，通用区报操作失败，报告区单独报新版已生效。

  **建议**　保留真实失败代码和发布状态，只在确认提交结果时说明影响。日志失败只提供重建日志。

  定位　[terminology/view_models.py:158](../../src/transbridge/ui/tools/terminology/view_models.py#L158) [L183](../../src/transbridge/ui/tools/terminology/view_models.py#L183) · [terminology/workbench_window.py:453](../../src/transbridge/ui/tools/terminology/workbench_window.py#L453) [L518](../../src/transbridge/ui/tools/terminology/workbench_window.py#L518) · [terminology/operation_notice.py:70](../../src/transbridge/ui/tools/terminology/operation_notice.py#L70)

  相关测试　[terminology/test_operation_feedback.py:25](../../tests/ui/tools/terminology/test_operation_feedback.py#L25) · [terminology/test_presenter.py:196](../../tests/ui/tools/terminology/test_presenter.py#L196)

- [ ] <a id="t03"></a>**T03　每种诊断都被要求填写影响和恢复**　Minor · 现行 · 误导提示

  未开工程、无来源等简单前提也要解释“尚未开始任何构建”“不会生成空术语库”。列表更新模板还承诺旧页面不会混入。通用展示拼接多个字段。

  **建议**　简单状态只给原因和可执行入口。数据部分发布、版本陈旧等有实际影响时才展开说明。

  定位　[terminology/view_models.py:84](../../src/transbridge/ui/tools/terminology/view_models.py#L84) [L113](../../src/transbridge/ui/tools/terminology/view_models.py#L113) [L127](../../src/transbridge/ui/tools/terminology/view_models.py#L127) [L137](../../src/transbridge/ui/tools/terminology/view_models.py#L137) [L177](../../src/transbridge/ui/tools/terminology/view_models.py#L177) · [terminology/preflight_presentation.py:59](../../src/transbridge/ui/tools/terminology/preflight_presentation.py#L59) [L71](../../src/transbridge/ui/tools/terminology/preflight_presentation.py#L71) · [terminology/operation_notice.py:72](../../src/transbridge/ui/tools/terminology/operation_notice.py#L72) · [terminology/reports_view.py:110](../../src/transbridge/ui/tools/terminology/reports_view.py#L110)

- [ ] <a id="t04"></a>**T04　单条草稿“确认”后再确认**　Minor · 现行 · 多余确认

  一条确认、停用或启用也走批量问答，后两者同框两次说发布后生效，完成又提示。

  **建议**　可恢复的单条草稿操作直接完成，批量显示实际影响。保留异译审核、版本校验和独立发布。

  定位　[terminology/draft_view.py:40](../../src/transbridge/ui/tools/terminology/draft_view.py#L40) [L104](../../src/transbridge/ui/tools/terminology/draft_view.py#L104) · [terminology/draft_interactions.py:112](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L112) [L147](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L147) [L159](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L159) · [terminology/workbench_window.py:420](../../src/transbridge/ui/tools/terminology/workbench_window.py#L420)

  相关测试　[terminology/test_term_editing.py:265](../../tests/ui/tools/terminology/test_term_editing.py#L265)

- [ ] <a id="t05"></a>**T05　编辑前弹框只为转到下一页**　Minor · 现行 · 多余确认

  没有草稿及发布版本时先提示生成草稿，点确定才进提取。未决异译也允许点编辑再弹“先审核异译”。

  **建议**　直接带到能处理问题的页面或在按钮旁展示原因，保留未决项禁止自动确认。

  定位　[terminology/draft_interactions.py:49](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L49) [L70](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L70) [L143](../../src/transbridge/ui/tools/terminology/draft_interactions.py#L143) · [terminology/workflow_controller.py:70](../../src/transbridge/ui/tools/terminology/workflow_controller.py#L70) [L101](../../src/transbridge/ui/tools/terminology/workflow_controller.py#L101) · [terminology/draft_view.py:83](../../src/transbridge/ui/tools/terminology/draft_view.py#L83)

  相关测试　[terminology/test_term_editing.py:123](../../tests/ui/tools/terminology/test_term_editing.py#L123)

- [ ] <a id="t06"></a>**T06　普通保存失败也提示复制再重开**　Minor · 现行 · 误导提示

  仍在原工程编辑时，普通保存失败也附带草稿并发修改的假设和手工复制、取消、重开步骤。

  **建议**　保留输入，仅在确认存在版本冲突时显示对应处理。

  定位　[terminology/term_edit_dialog.py:186](../../src/transbridge/ui/tools/terminology/term_edit_dialog.py#L186) [L193](../../src/transbridge/ui/tools/terminology/term_edit_dialog.py#L193)

- [ ] <a id="t07"></a>**T07　清理缓存反复保证保留内容**　Minor · 现行 · 重复解释

  工具提示、说明、清理成功或零项回执重复强调保留草稿和已发布术语。

  **建议**　清理前说清项目内共享范围及再调用模型的成本，之后报告数量。

  定位　[terminology/extraction_cache_actions.py:24](../../src/transbridge/ui/tools/terminology/extraction_cache_actions.py#L24) [L61](../../src/transbridge/ui/tools/terminology/extraction_cache_actions.py#L61)

- [ ] <a id="t08"></a>**T08　提取术语时反复保证当前版本不受影响**　Minor · 现行 · 重复解释

  等待区默认写“完成前不会影响当前已生效术语，可随时安全停止”，无详细进度时再回填近似保证。

  **建议**　显示当前阶段和停止按钮，影响范围在发布时说明。

  定位　[terminology/empty_onboarding.py:130](../../src/transbridge/ui/tools/terminology/empty_onboarding.py#L130) [L151](../../src/transbridge/ui/tools/terminology/empty_onboarding.py#L151)

- [ ] <a id="t09"></a>**T09　导入译名方案前后重复统计**　Minor · 现行 · 通知打断

  预览已显示新增、覆盖、保留三组数，确定后再弹同样的汇总。

  **建议**　完成时只显示目标方案、是否启用和实际变化，异常数量有偏差再展开。

  定位　[terminology_profiles/import_dialog.py:165](../../src/transbridge/ui/tools/terminology_profiles/import_dialog.py#L165) · [terminology_profiles/source_import_controller.py:145](../../src/transbridge/ui/tools/terminology_profiles/source_import_controller.py#L145) [L153](../../src/transbridge/ui/tools/terminology_profiles/source_import_controller.py#L153)

  相关测试　[tools/test_terminology_source_import_controller.py:154](../../tests/ui/tools/test_terminology_source_import_controller.py#L154)

- [ ] <a id="t10"></a>**T10　行级说明套错目标**　Minor · 现行 · 误导提示

  合并到已有方案也会提及复制到新方案，保留现值的行可能无差异却按已处理差异解释。方案独有术语逐条列举不加入哪些库。

  **建议**　依据实际目标、差异和处理结果生成短说明。共享范围在表头说一次。

  定位　[terminology_profiles/import_preview_model.py:39](../../src/transbridge/ui/tools/terminology_profiles/import_preview_model.py#L39) [L44](../../src/transbridge/ui/tools/terminology_profiles/import_preview_model.py#L44) [L48](../../src/transbridge/ui/tools/terminology_profiles/import_preview_model.py#L48) [L78](../../src/transbridge/ui/tools/terminology_profiles/import_preview_model.py#L78) · [terminology_profiles/existing_import.py:10](../../src/transbridge/application/terminology_profiles/existing_import.py#L10) [L29](../../src/transbridge/application/terminology_profiles/existing_import.py#L29)

- [ ] <a id="t11"></a>**T11　软删除和普通保存都告知历史修订不变**　Minor · 现行 · 重复解释

  “可恢复”在按钮、确认、完成及删除态反复出现。重命名和存草稿也附带历史关联不变的保证。

  **建议**　删除时说明受影响方案并提供恢复入口。普通回执只报操作结果，保留未保存编辑保护。

  定位　[terminology_profiles/manager_layout.py:43](../../src/transbridge/ui/tools/terminology_profiles/manager_layout.py#L43) · [terminology_profiles/edit_prompts.py:30](../../src/transbridge/ui/tools/terminology_profiles/edit_prompts.py#L30) · [terminology_profiles/manager_dialog.py:102](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L102) [L173](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L173) [L240](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L240) [L259](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L259) [L287](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L287)

- [ ] <a id="t12"></a>**T12　一次词典读取失败提示三次**　Minor · 现行 · 通知打断

  同一错误写空白页、状态栏并弹警告，还专设字段防止重复警告。

  **建议**　空白页保留原因和重试，日志保留原始错误，去掉双重通知的去重状态。

  定位　[tools/dictionary_lookup.py:257](../../src/transbridge/ui/tools/dictionary_lookup.py#L257) [L273](../../src/transbridge/ui/tools/dictionary_lookup.py#L273)

- [ ] <a id="t13"></a>**T13　待发布状态在每个同步步骤重述**　Minor · 现行 · 重复解释

  “提交到待发布草稿”按钮、提交前预览、默认说明、写入后回执和助手工具都在解释未生效。重试失败项的按钮与摘要也重复描述范围。

  **建议**　将“仅入草稿，发布后生效”留在选择提交时，成功后给直接复核入口。重试显示数量及需要核对的项，保留防重机制。

  定位　[terminology/sync_inbound_view.py:76](../../src/transbridge/ui/tools/terminology/sync_inbound_view.py#L76) [L204](../../src/transbridge/ui/tools/terminology/sync_inbound_view.py#L204) [L217](../../src/transbridge/ui/tools/terminology/sync_inbound_view.py#L217) [L222](../../src/transbridge/ui/tools/terminology/sync_inbound_view.py#L222) · [terminology/sync_presenter.py:67](../../src/transbridge/ui/tools/terminology/sync_presenter.py#L67) · [terminology/sync_view.py:45](../../src/transbridge/ui/tools/terminology/sync_view.py#L45) [L97](../../src/transbridge/ui/tools/terminology/sync_view.py#L97) [L330](../../src/transbridge/ui/tools/terminology/sync_view.py#L330) · [tools/tool_terminology_sync.py:249](../../src/transbridge/smart_assistant/tools/tool_terminology_sync.py#L249)

  相关测试　[terminology/test_sync_view.py:27](../../tests/ui/tools/terminology/test_sync_view.py#L27) · [terminology/test_sync_review_details.py:106](../../tests/ui/tools/terminology/test_sync_review_details.py#L106)

- [ ] <a id="t14"></a>**T14　分页恢复强调没有丢筛选**　Minor · 现行 · 重复解释

  列表自动返回首页时解释“原页位置已失效”“筛选条件保持不变”，测试锁定后一段。

  **建议**　保留用户实际感知的变化“列表已更新，已回到首页”。测试验证筛选值和当前页。

  定位　[terminology/paged_models.py:286](../../src/transbridge/ui/tools/terminology/paged_models.py#L286)

  相关测试　[terminology/test_manual_pagination.py:131](../../tests/ui/tools/terminology/test_manual_pagination.py#L131)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-s"></a>

## S · 智能助手（26 组）

- [ ] <a id="s01"></a>**S01　还没确认要重新处理另一条请求，当前对话就可能被打断**　Major · 现行 · 误拦或误操作 · [离线复核](#probes)

  对列表中另一个请求点“重新处理”或“移动未执行事项”，通用控制函数在用户确认、找到目标前就调用 `interrupt`。此时已取消准备、释放当前回合、使待确认卡失效并发出停止本轮对话的指令。即使随后取消选择，也无法避免这次中断。后台任务可继续运行。

  **建议**　先选目标及确认。确需中断时只中断相关对话，提交前保留作用范围和版本复查。

  定位　[smart_assistant/request_list_view.py:164](../../src/transbridge/ui/tools/smart_assistant/request_list_view.py#L164) [L187](../../src/transbridge/ui/tools/smart_assistant/request_list_view.py#L187) [L206](../../src/transbridge/ui/tools/smart_assistant/request_list_view.py#L206) · [smart_assistant/request_binding.py:306](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L306) [L319](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L319) [L338](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L338) [L413](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L413) · [smart_assistant/request_management_binding.py:154](../../src/transbridge/ui/tools/smart_assistant/request_management_binding.py#L154) [L244](../../src/transbridge/ui/tools/smart_assistant/request_management_binding.py#L244) · [smart_assistant/session_controller.py:320](../../src/transbridge/smart_assistant/session_controller.py#L320)

- [ ] <a id="s02"></a>**S02　上次保存失败后，查看单个成果可能顺带重试保存**　Major · 现行 · 误拦或误操作 · [离线复核](#probes)

  `get_task_result` 标为 `read`。在成果或合入记录保存失败后，查询单个成果可能重试保存本地记录。这里没有重新合入译文。其中一段捕获 `OSError` 或 `ValueError` 后静默继续。若故障持续，反复查询可反复触发写入。

  **建议**　查询只展示当前保存状态及内存成果。将补写交给明确的重试命令或原写入流程，保留会话授权，禁止重复合入。

  定位　[tools/translator_tool_specs.py:198](../../src/transbridge/smart_assistant/tools/translator_tool_specs.py#L198) · [tools/translation_task_results.py:79](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L79) [L84](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L84) [L92](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L92) [L99](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L99) [L146](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L146)

  相关测试　[tools/test_translation_task_lifecycle.py:120](../../tests/smart_assistant/tools/test_translation_task_lifecycle.py#L120) [L354](../../tests/smart_assistant/tools/test_translation_task_lifecycle.py#L354)

- [ ] <a id="s03"></a>**S03　确认卡同意后还可能逐步询问写入权限**　Minor · 需求 · 多余确认

  启动翻译等标有 `require_confirmation` 的写工具先展示确认卡，执行阶段若无有效权限凭证再弹“工具 … 需要写入级权限确认”。计划模式可能每步都问，第二问没有新的对象和差异。

  **建议**　合并重复的同范围同参数写入决定，卡片承接明确授权。保留管理员确认、用户配置、参数绑定、时效、跨会话失效和新发现的覆盖风险。

  定位　[smart_assistant/session_controller.py:176](../../src/transbridge/smart_assistant/session_controller.py#L176) [L186](../../src/transbridge/smart_assistant/session_controller.py#L186) · [smart_assistant/tool_execution_handler.py:139](../../src/transbridge/smart_assistant/tool_execution_handler.py#L139) [L235](../../src/transbridge/smart_assistant/tool_execution_handler.py#L235) [L439](../../src/transbridge/smart_assistant/tool_execution_handler.py#L439) · [guardrails/permission.py:38](../../src/transbridge/smart_assistant/guardrails/permission.py#L38) [L59](../../src/transbridge/smart_assistant/guardrails/permission.py#L59) · [tools/translator_tool_specs.py:148](../../src/transbridge/smart_assistant/tools/translator_tool_specs.py#L148) · [smart_assistant/graph_executor.py:182](../../src/transbridge/smart_assistant/graph_executor.py#L182)

  续　[smart_assistant/confirmation_view.py:295](../../src/transbridge/ui/tools/smart_assistant/confirmation_view.py#L295) [L315](../../src/transbridge/ui/tools/smart_assistant/confirmation_view.py#L315)

  需求　[docs/requirements.md:495](../../docs/requirements.md#L495) [L566](../../docs/requirements.md#L566)

- [ ] <a id="s04"></a>**S04　临时选择也被宣告无法撤销**　Minor · 现行 · 误导提示

  按 `write` 加默认撤销告警，选择行、切换集合、设置默认范围也先看到“尚无可安全自动执行的逆操作”。选择行的工具说明明确不持久化。

  **建议**　按实际改变区分临时界面、后续任务设置和持久化写入。保留真正不可恢复的变更提示。

  定位　[smart_assistant/session_controller.py:165](../../src/transbridge/smart_assistant/session_controller.py#L165) · [smart_assistant/undo_notices.py:9](../../src/transbridge/smart_assistant/undo_notices.py#L9) · [assistant_requests/undo_capabilities.py:30](../../src/transbridge/application/assistant_requests/undo_capabilities.py#L30) · [tools/tool_editor.py:350](../../src/transbridge/smart_assistant/tools/tool_editor.py#L350) · [tools/tool_default.py:265](../../src/transbridge/smart_assistant/tools/tool_default.py#L265)

  续　[tools/translator_tool_specs.py:240](../../src/transbridge/smart_assistant/tools/translator_tool_specs.py#L240)

- [ ] <a id="s05"></a>**S05　暂停和继续也提醒“取消不能撤回”**　Minor · 现行 · 误导提示

  只按工具名判断，`stop_task` 的 `pause`、`resume` 也得到取消告警。`export_artifact` 的触发和下载两种操作同时背负远端提交和本地文件两项提醒。

  **建议**　根据 `action` 说明当次后果。保留批量控制和实际文件覆盖确认。

  定位　[assistant_requests/undo_capabilities.py:24](../../src/transbridge/application/assistant_requests/undo_capabilities.py#L24) [L26](../../src/transbridge/application/assistant_requests/undo_capabilities.py#L26) · [tools/translator_tool_specs.py:170](../../src/transbridge/smart_assistant/tools/translator_tool_specs.py#L170) · [tools/_export_artifact.py:72](../../src/transbridge/smart_assistant/tools/_export_artifact.py#L72) [L115](../../src/transbridge/smart_assistant/tools/_export_artifact.py#L115)

  相关测试　[postprocess/test_task_manager.py:122](../../tests/smart_assistant/postprocess/test_task_manager.py#L122)

- [ ] <a id="s06"></a>**S06　只读工具也等待词条变更预览**　Minor · 现行 · 多余确认

  需要用户确认时统一禁用执行按钮并异步准备词条预览。只读工具返回“不修改词条译文”，无关写工具也可能提示原文未知或没有可预览修改。

  **建议**　无词条目标时直接展示工具实际范围，真正编辑仍检查原值、预览及归属。

  定位　[smart_assistant/confirmation_preview_binding.py:24](../../src/transbridge/ui/tools/smart_assistant/confirmation_preview_binding.py#L24) [L31](../../src/transbridge/ui/tools/smart_assistant/confirmation_preview_binding.py#L31) [L40](../../src/transbridge/ui/tools/smart_assistant/confirmation_preview_binding.py#L40) · [smart_assistant/operation_preview.py:91](../../src/transbridge/smart_assistant/operation_preview.py#L91) [L97](../../src/transbridge/smart_assistant/operation_preview.py#L97) [L141](../../src/transbridge/smart_assistant/operation_preview.py#L141) · [smart_assistant/operation_preview.py:84](../../src/transbridge/ui/tools/smart_assistant/operation_preview.py#L84)

- [ ] <a id="s07"></a>**S07　预览反复解释内部核对规则**　Minor · 现行 · 重复解释

  编辑和标签预览重复保证执行前再查。AI 待生成值在表格和详情重复。失败又强调“未知值不会用当前界面内容代替”。

  **建议**　表格只标一次未知或待生成，失败给出缺失的目标、原因和是否可继续。

  定位　[smart_assistant/operation_preview.py:119](../../src/transbridge/smart_assistant/operation_preview.py#L119) [L137](../../src/transbridge/smart_assistant/operation_preview.py#L137) [L154](../../src/transbridge/smart_assistant/operation_preview.py#L154) [L165](../../src/transbridge/smart_assistant/operation_preview.py#L165) · [smart_assistant/operation_preview.py:138](../../src/transbridge/ui/tools/smart_assistant/operation_preview.py#L138) [L145](../../src/transbridge/ui/tools/smart_assistant/operation_preview.py#L145)

- [ ] <a id="s08"></a>**S08　要求澄清可连开三个对话框**　Minor · 现行 · 多余确认

  只有一条也先“选择要求”，再读“要求尚未接纳”并选动作，再选目标任务。无目标要走到最后才知道。

  **建议**　单条自动定位，合并可用动作和目标列表，保留明确放弃和上下文变化复查。

  定位　[smart_assistant/routing_recovery_binding.py:49](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L49) [L57](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L57) [L65](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L65) [L76](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L76) [L99](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L99) [L111](../../src/transbridge/ui/tools/smart_assistant/routing_recovery_binding.py#L111)

- [ ] <a id="s09"></a>**S09　一次网络失败出现两套恢复指令**　Minor · 现行 · 通知打断

  认证或网络错误先发分类提示，绑定请求后 fail 再发暂停消息和错误。前两次网络错误还可同时出现重试入口和“请从请求清单继续”。

  **建议**　合并成一条带操作的错误，保留脱敏、暂停及持久化失败处理。

  定位　[smart_assistant/conversation_orchestrator.py:455](../../src/transbridge/smart_assistant/conversation_orchestrator.py#L455) [L464](../../src/transbridge/smart_assistant/conversation_orchestrator.py#L464) [L472](../../src/transbridge/smart_assistant/conversation_orchestrator.py#L472) · [smart_assistant/chat_composition.py:276](../../src/transbridge/ui/tools/smart_assistant/chat_composition.py#L276) [L292](../../src/transbridge/ui/tools/smart_assistant/chat_composition.py#L292) · [smart_assistant/request_binding.py:422](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L422) [L439](../../src/transbridge/ui/tools/smart_assistant/request_binding.py#L439)

  相关测试　[smart_assistant/test_network_retry_recovery.py:18](../../tests/ui/tools/smart_assistant/test_network_retry_recovery.py#L18)

- [ ] <a id="s10"></a>**S10　同一工具结果显示两次**　Minor · 现行 · 通知打断

  已确认卡片更新结果后又发带内部工具名的 OK 或 FAIL 横条。取消、未知若映射为 `success=False` 也会被笼统标错。

  **建议**　有卡片只更新卡片，无卡片补一次用户态结果。保留结构化记录并区分取消和待核实。

  定位　[smart_assistant/tool_observation_publisher.py:31](../../src/transbridge/smart_assistant/tool_observation_publisher.py#L31) [L38](../../src/transbridge/smart_assistant/tool_observation_publisher.py#L38) · [smart_assistant/chat_composition.py:309](../../src/transbridge/ui/tools/smart_assistant/chat_composition.py#L309) · [smart_assistant/confirmation_view.py:161](../../src/transbridge/ui/tools/smart_assistant/confirmation_view.py#L161) · [tool_card/single.py:84](../../src/transbridge/ui/tools/smart_assistant/tool_card/single.py#L84) · [smart_assistant/message_list_view.py:19](../../src/transbridge/ui/tools/smart_assistant/message_list_view.py#L19) [L136](../../src/transbridge/ui/tools/smart_assistant/message_list_view.py#L136)

- [ ] <a id="s11"></a>**S11　拒绝与超时混为一谈**　Minor · 现行 · 误导提示

  普通执行已有拒绝及过期错误码却同文提示。计划等待超时默认“跳过”，随后记为“用户拒绝”。

  **建议**　按实际原因显示超时、主动拒绝或取消，超时仍不执行。

  定位　[smart_assistant/tool_confirmation.py:25](../../src/transbridge/smart_assistant/tool_confirmation.py#L25) · [smart_assistant/graph_executor.py:154](../../src/transbridge/smart_assistant/graph_executor.py#L154) [L191](../../src/transbridge/smart_assistant/graph_executor.py#L191) [L204](../../src/transbridge/smart_assistant/graph_executor.py#L204)

  相关测试　[smart_assistant/test_tool_confirmation.py:12](../../tests/smart_assistant/test_tool_confirmation.py#L12)

- [ ] <a id="s12"></a>**S12　选区快照连解释三遍**　Minor · 现行 · 重复解释

  空会话、悬浮提示和提交详情都说工作台后续选择不会改写已提交范围。

  **建议**　用“当前选中”和“提交时选中”加对象数量区分，详细范围按需展开。

  定位　[smart_assistant/onboarding_view.py:111](../../src/transbridge/ui/tools/smart_assistant/onboarding_view.py#L111) · [smart_assistant/conversation_presentation.py:141](../../src/transbridge/ui/tools/smart_assistant/conversation_presentation.py#L141) · [smart_assistant/submission_scope.py:68](../../src/transbridge/ui/tools/smart_assistant/submission_scope.py#L68)

- [ ] <a id="s13"></a>**S13　附件移除反复解释历史不变**　Minor · 现行 · 重复解释

  窗口说明和清空按钮提示都解释移除对已发送材料的影响。

  **建议**　只保留未发送附件退出后不恢复、清空会取消接收在途提取的实质后果。

  定位　[smart_assistant/attachment_dialog.py:28](../../src/transbridge/ui/tools/smart_assistant/attachment_dialog.py#L28) [L46](../../src/transbridge/ui/tools/smart_assistant/attachment_dialog.py#L46)

- [ ] <a id="s14"></a>**S14　结果为空被解释为证据不足**　Minor · 现行 · 误导提示

  仅导出文件也会列 0 条修改凭据、无前后凭据和撤销范围。筛选失败无命中固定补一句“不代表所有词条均已成功”。

  **建议**　按任务展示文件或词条。区分没有匹配、未记录、历史凭据缺失和实际失败。

  定位　[smart_assistant/result_review.py:44](../../src/transbridge/ui/tools/smart_assistant/result_review.py#L44) [L77](../../src/transbridge/ui/tools/smart_assistant/result_review.py#L77) [L104](../../src/transbridge/ui/tools/smart_assistant/result_review.py#L104) [L126](../../src/transbridge/ui/tools/smart_assistant/result_review.py#L126) [L134](../../src/transbridge/ui/tools/smart_assistant/result_review.py#L134) · [assistant_requests/result_review.py:137](../../src/transbridge/application/assistant_requests/result_review.py#L137) [L178](../../src/transbridge/application/assistant_requests/result_review.py#L178) [L207](../../src/transbridge/application/assistant_requests/result_review.py#L207)

  相关测试　[assistant_requests/test_result_review.py:39](../../tests/application/assistant_requests/test_result_review.py#L39)

- [ ] <a id="s15"></a>**S15　撤销预览重复承诺不覆盖**　Minor · 现行 · 重复解释

  细目缺失先说执行前核验，统一结尾又说会再次核验且不强行覆盖。撤销失败附带“不会自动重试”。

  **建议**　显示涉及任务、可撤销数量、缺失证据和实际冲突。保留部分撤销确认和写前校验。

  定位　[assistant_requests/result_review.py:260](../../src/transbridge/application/assistant_requests/result_review.py#L260) [L264](../../src/transbridge/application/assistant_requests/result_review.py#L264) · [smart_assistant/request_undo_binding.py:145](../../src/transbridge/ui/tools/smart_assistant/request_undo_binding.py#L145) [L179](../../src/transbridge/ui/tools/smart_assistant/request_undo_binding.py#L179) [L209](../../src/transbridge/ui/tools/smart_assistant/request_undo_binding.py#L209)

- [ ] <a id="s16"></a>**S16　读时间线失败也承诺状态不变**　Minor · 现行 · 重复解释

  读取历史记录失败，额外保证已保存的请求状态未改变。

  **建议**　报告读取问题和重试操作即可。

  定位　[smart_assistant/request_timeline_view.py:215](../../src/transbridge/ui/tools/smart_assistant/request_timeline_view.py#L215)

- [ ] <a id="s17"></a>**S17　上下文超限反复解释技术细节**　Minor · 现行 · 重复解释

  错误描述含错误码、估算法、协议余量及“不是服务端实际用量”。系统消息、列表及进度区还会重复暂停和缩小材料的建议。

  **建议**　保留估算量、上限和一个可行操作。按需展开明细，超限仍停止发送。

  定位　[smart_assistant/context_budget.py:44](../../src/transbridge/smart_assistant/context_budget.py#L44) [L60](../../src/transbridge/smart_assistant/context_budget.py#L60) · [smart_assistant/request_context_status.py:26](../../src/transbridge/ui/tools/smart_assistant/request_context_status.py#L26) [L41](../../src/transbridge/ui/tools/smart_assistant/request_context_status.py#L41) · [smart_assistant/request_progress_view.py:204](../../src/transbridge/ui/tools/smart_assistant/request_progress_view.py#L204) · [smart_assistant/request_list_view.py:149](../../src/transbridge/ui/tools/smart_assistant/request_list_view.py#L149)

- [ ] <a id="s18"></a>**S18　超过附件限额推断恶意行为**　Minor · 现行 · 误导提示

  ZIP 条目数、总量或单项大小越限就对用户提示“文件可能为恶意压缩炸弹”。这些条件只说明超过处理限额。

  **建议**　如实报实际值、上限及拆分建议，继续中止解析并保留所有限额。

  定位　[file_parser/paratranz_parser.py:75](../../src/transbridge/smart_assistant/file_parser/paratranz_parser.py#L75) [L82](../../src/transbridge/smart_assistant/file_parser/paratranz_parser.py#L82) [L89](../../src/transbridge/smart_assistant/file_parser/paratranz_parser.py#L89) · [smart_assistant/upload_binding.py:154](../../src/transbridge/ui/tools/smart_assistant/upload_binding.py#L154)

- [ ] <a id="s19"></a>**S19　清空选择仍强制提交 ID 列表**　Minor · 现行 · 误拦或误操作

  工具说明仅选择和取消选择需要 ID，参数表和直接索引却强制 `clear` 也传 `entry_ids`，空数组成了多余要求。

  **建议**　按动作验证必需字段，保留来源和筛选身份核验。

  定位　[tools/tool_editor.py:26](../../src/transbridge/smart_assistant/tools/tool_editor.py#L26) [L200](../../src/transbridge/smart_assistant/tools/tool_editor.py#L200) [L205](../../src/transbridge/smart_assistant/tools/tool_editor.py#L205) [L350](../../src/transbridge/smart_assistant/tools/tool_editor.py#L350) · [workbench/row_selection.py:36](../../src/transbridge/ui/workbench/row_selection.py#L36)

  相关测试　[smart_assistant/test_agent_tool_integration.py:135](../../tests/smart_assistant/test_agent_tool_integration.py#L135)

- [ ] <a id="s20"></a>**S20　相同工具参数校验两遍**　Minor · 现行 · 重复计算

  启用默认输入校验时，部分编辑工具和存入词典在 Guard 验参数，装饰器又按同一参数表验。

  **建议**　同一次调用中只复用未改变参数的校验。保留独立入口、改参、重试、大小与路径检查。

  定位　[smart_assistant/tool_execution_handler.py:119](../../src/transbridge/smart_assistant/tool_execution_handler.py#L119) · [guardrails/input_validator.py:41](../../src/transbridge/smart_assistant/guardrails/input_validator.py#L41) · [tools/base.py:136](../../src/transbridge/smart_assistant/tools/base.py#L136) [L278](../../src/transbridge/smart_assistant/tools/base.py#L278) [L294](../../src/transbridge/smart_assistant/tools/base.py#L294) · [tools/tool_editor.py:265](../../src/transbridge/smart_assistant/tools/tool_editor.py#L265) [L278](../../src/transbridge/smart_assistant/tools/tool_editor.py#L278) [L303](../../src/transbridge/smart_assistant/tools/tool_editor.py#L303) · [tools/tool_migrator.py:26](../../src/transbridge/smart_assistant/tools/tool_migrator.py#L26) [L70](../../src/transbridge/smart_assistant/tools/tool_migrator.py#L70)

- [ ] <a id="s21"></a>**S21　合入前连续取两次调用者和授权**　Minor · 现行 · 重复计算

  同一准备阶段先取调用者并检查会话和版本，紧接着 `task_ports` 再取再查。后者对已通过类型检查的上下文再判类型。

  **建议**　一次准备使用同一份身份。保留读记录时的授权和实际提交时的版本约束。

  定位　[tools/translation_task_results.py:33](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L33) [L41](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L41) [L70](../../src/transbridge/smart_assistant/tools/translation_task_results.py#L70) · [tools/translation_task_merge.py:22](../../src/transbridge/smart_assistant/tools/translation_task_merge.py#L22) [L26](../../src/transbridge/smart_assistant/tools/translation_task_merge.py#L26) [L76](../../src/transbridge/smart_assistant/tools/translation_task_merge.py#L76)

- [ ] <a id="s22"></a>**S22　助手把普通 JSON 附件当作 ParaTranz 文件拒绝**　Major · 现行 · 误拦或误操作 · [离线复核](#probes)

  解析器先返回自动发现的首个匹配项，显式注册表只能兜底。两种解析器都接受 .json，默认导入顺序让 ParaTranz 优先。实测显式注册后，普通 JSON 仍被拒绝，文本解析器能正常读取同一文件。

  **建议**　统一选择顺序并区分一般文本和明确的翻译格式。保留扩展注册、大小限制和真实格式错误。

  定位　[file_parser/base.py:52](../../src/transbridge/smart_assistant/file_parser/base.py#L52) · [file_parser/__init__.py:9](../../src/transbridge/smart_assistant/file_parser/__init__.py#L9) [L15](../../src/transbridge/smart_assistant/file_parser/__init__.py#L15) [L25](../../src/transbridge/smart_assistant/file_parser/__init__.py#L25) · [file_parser/paratranz_parser.py:27](../../src/transbridge/smart_assistant/file_parser/paratranz_parser.py#L27) [L36](../../src/transbridge/smart_assistant/file_parser/paratranz_parser.py#L36) · [file_parser/text_parser.py:13](../../src/transbridge/smart_assistant/file_parser/text_parser.py#L13) [L115](../../src/transbridge/smart_assistant/file_parser/text_parser.py#L115) · [smart_assistant/upload_binding.py:117](../../src/transbridge/ui/tools/smart_assistant/upload_binding.py#L117)

- [ ] <a id="s23"></a>**S23　聊天窗口加载失败后，可能不停尝试显示消息或确认卡**　Major · 现行 · 兼容与回退

  界面初始化有些步骤失败后只记日志并继续。若消息区或确认卡区域始终没有准备好，显示气泡、系统消息和三种确认卡的操作就会每 50 毫秒再试一次，直至关闭。此处重试的是界面显示。

  **建议**　等待明确的就绪信号，失败终止并给出恢复入口。正常分阶段加载及关闭保护保留。

  定位　[smart_assistant/chat_widget.py:130](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L130) [L134](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L134) [L370](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L370) [L380](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L380) [L388](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L388) [L397](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L397) [L405](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L405) [L413](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L413)

- [ ] <a id="s24"></a>**S24　生产代码为绕开初始化的测试兜底**　Minor · 留存 · 兼容与回退

  聊天组件为没有运行构造函数的旧替身补造主题。执行引擎为测试和内部访问代理几乎全部私有属性。

  **建议**　测试经正常构造或公开操作验证，盘点真实内部调用者后缩小兼容范围。

  定位　[smart_assistant/chat_widget.py:284](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L284) [L377](../../src/transbridge/ui/tools/smart_assistant/chat_widget.py#L377) · [smart_assistant/execution_engine.py:23](../../src/transbridge/smart_assistant/execution_engine.py#L23) [L75](../../src/transbridge/smart_assistant/execution_engine.py#L75)

  相关测试　[smart_assistant/test_chat_bindings.py:261](../../tests/ui/tools/smart_assistant/test_chat_bindings.py#L261) · [smart_assistant/test_execution_engine.py:143](../../tests/smart_assistant/test_execution_engine.py#L143) [L200](../../tests/smart_assistant/test_execution_engine.py#L200)

- [ ] <a id="s25"></a>**S25　文件解析模块注释笼统推测存在已知漏洞**　Minor · 留存 · 误导提示

  PDF 和 Word 解析模块注释说第三方库“可能包含已知安全漏洞”，没有对应版本或已确认问题。它只面向维护者。

  **建议**　改为说明接收哪些输入、现有隔离边界和实际限制。保留适用于不受信任文件的处置建议。

  定位　[file_parser/binary_parser.py:4](../../src/transbridge/smart_assistant/file_parser/binary_parser.py#L4)

- [ ] <a id="s26"></a>**S26　请求已处理和回执失败都附不重放保证**　Minor · 现行 · 重复解释

  重复的澄清请求和未能保存步骤结果都向用户解释重放策略。两类状态需要的操作不同。

  **建议**　已处理的要求直接刷新。业务可能成功但回执缺失时，保留不要重复执行的提示和核对入口。

  定位　[assistant_requests/routing_recovery.py:97](../../src/transbridge/application/assistant_requests/routing_recovery.py#L97) · [assistant_requests/step_execution.py:160](../../src/transbridge/application/assistant_requests/step_execution.py#L160)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="area-b"></a>

## B · 文件识别、预检、存储和后台任务（21 组）

- [ ] <a id="b01"></a>**B01　活动插件缺原文时，上传前无法直接选择其他来源**　Major · 现行 · 误拦或误操作 · [离线复核](#probes)

  标准上传入口传 `batch=None`，后面允许选择来源，前面却先检查当前来源的原文。非分页内容 A 缺原文时，即使只想上传完整的 B 也可能先被要求补 A。先切换到 B 可以绕过这一步。

  **建议**　先显示目录，只对已选范围补原文。保留固定范围上传、成员权限及提交目标检查。

  定位　[cards/upload_card.py:22](../../src/transbridge/ui/workbench/cards/upload_card.py#L22) · [operations/facade.py:165](../../src/transbridge/ui/operations/facade.py#L165) [L170](../../src/transbridge/ui/operations/facade.py#L170) [L177](../../src/transbridge/ui/operations/facade.py#L177) · [ui/source_input_state.py:20](../../src/transbridge/ui/source_input_state.py#L20) [L50](../../src/transbridge/ui/source_input_state.py#L50) · [coordinators/source_input_coordinator.py:85](../../src/transbridge/ui/coordinators/source_input_coordinator.py#L85) [L125](../../src/transbridge/ui/coordinators/source_input_coordinator.py#L125) · [operations/categorized_upload_bridge.py:33](../../src/transbridge/ui/operations/categorized_upload_bridge.py#L33)

  相关测试　[operations/test_file_upload_input_scope.py:48](../../tests/ui/operations/test_file_upload_input_scope.py#L48)

- [ ] <a id="b02"></a>**B02　阶段异常引导用户修改错误对象**　Major · 现行 · 误导提示 · [离线复核](#probes)

  默认策略允许隐藏条目按原文、锁定条目按规则保留。未知阶段阻止发布时，写回检查却一概报锁定或隐藏。共享层还把正常锁定或隐藏数量标成警告，当前导出界面过滤了这条计数。

  **建议**　将真正阻断的阶段、条目和原因传给用户，正常计数只作摘要。保留未知值和自定义策略的阻断。

  定位　[io/stage_policy.py:117](../../src/transbridge/application/io/stage_policy.py#L117) [L135](../../src/transbridge/application/io/stage_policy.py#L135) [L146](../../src/transbridge/application/io/stage_policy.py#L146) · [operation_write/preflight.py:178](../../src/transbridge/application/io/operation_write/preflight.py#L178) [L190](../../src/transbridge/application/io/operation_write/preflight.py#L190) · [preflight/operation.py:155](../../src/transbridge/application/preflight/operation.py#L155) · [operations/write_dialog.py:387](../../src/transbridge/ui/operations/write_dialog.py#L387)

  相关测试　[io/test_stage_policy.py:107](../../tests/contracts/io/test_stage_policy.py#L107) · [application/test_preflight_boundaries.py:70](../../tests/application/test_preflight_boundaries.py#L70)

- [ ] <a id="b03"></a>**B03　一个输出问题产生多项阻断**　Minor · 现行 · 误导提示

  缺目标同时报不可写、请选择、尚未选择。已有目标产生 `OVERWRITE` 和 `OVERWRITE_CONFIRMED`。共享与领域检查拼接，UI 仅按文案完全相同去重。FOMOD 也有共同与专项两层检查。

  **建议**　保持诊断 ID 和真实覆盖保护，按同一原因合并展示，缺前提时不用推断其他失败。

  定位　[preflight/operation.py:109](../../src/transbridge/application/preflight/operation.py#L109) [L120](../../src/transbridge/application/preflight/operation.py#L120) · [operations/write_plan.py:150](../../src/transbridge/ui/operations/write_plan.py#L150) · [operation_write/preflight.py:55](../../src/transbridge/application/io/operation_write/preflight.py#L55) [L159](../../src/transbridge/application/io/operation_write/preflight.py#L159) · [operations/write_dialog.py:382](../../src/transbridge/ui/operations/write_dialog.py#L382) · [operations/production.py:111](../../src/transbridge/ui/operations/production.py#L111) [L235](../../src/transbridge/ui/operations/production.py#L235)

  续　[fomod/runtime.py:173](../../src/transbridge/application/fomod/runtime.py#L173)

  相关测试　[io/test_hydrated_write_operation.py:22](../../tests/contracts/io/test_hydrated_write_operation.py#L22)

- [ ] <a id="b04"></a>**B04　批量导出要求点已隐藏的预检**　Minor · 现行 · 误导提示 · [离线复核](#probes)

  回执为失败和取消追加手动预检指令。导出页隐藏预检按钮，只替换单文件那句。批量仍提示“如需重新执行全部文件，请重新运行预检”。

  **建议**　由可用动作生成提示，指向再次导出并说明会处理全部文件。保留已完成文件可能重做的风险。

  定位　[operations/execution_result.py:96](../../src/transbridge/ui/operations/execution_result.py#L96) · [operations/execution_dialog.py:119](../../src/transbridge/ui/operations/execution_dialog.py#L119) [L129](../../src/transbridge/ui/operations/execution_dialog.py#L129) · [operations/write_dialog.py:399](../../src/transbridge/ui/operations/write_dialog.py#L399) [L452](../../src/transbridge/ui/operations/write_dialog.py#L452)

  需求　[docs/requirements.md:124](../../docs/requirements.md#L124)

  相关测试　[operations/test_write_execution_feedback.py:158](../../tests/ui/operations/test_write_execution_feedback.py#L158)

- [ ] <a id="b05"></a>**B05　确认 FOMOD 时在界面线程再读全部文件**　Major · 现行 · 重复计算

  确认信号同步进入 `submit`。提交后台任务前又按块读取新包、可选旧包和已有目标算摘要。预检已经读过，后台 `Discover` 还会再读输入。大包会占用事件循环。

  **建议**　把必要的变化检查移到后台，与实际使用和发布边界协调。保留输入变化拒绝、目标版本复查及归档检查。

  定位　[operations/coordinator.py:239](../../src/transbridge/ui/operations/coordinator.py#L239) [L249](../../src/transbridge/ui/operations/coordinator.py#L249) [L288](../../src/transbridge/ui/operations/coordinator.py#L288) · [operations/plan_presenter.py:144](../../src/transbridge/ui/operations/plan_presenter.py#L144) · [operations/facade.py:309](../../src/transbridge/ui/operations/facade.py#L309) · [operations/production.py:150](../../src/transbridge/ui/operations/production.py#L150) [L169](../../src/transbridge/ui/operations/production.py#L169) · [fomod/runtime.py:209](../../src/transbridge/application/fomod/runtime.py#L209) [L285](../../src/transbridge/application/fomod/runtime.py#L285) [L336](../../src/transbridge/application/fomod/runtime.py#L336)

  续　[stages/discover.py:28](../../src/transbridge/fomod/stages/discover.py#L28)

  相关测试　[fomod/test_operation_task_entrypoint.py:57](../../tests/application/fomod/test_operation_task_entrypoint.py#L57)

- [ ] <a id="b06"></a>**B06　已拒绝的包仍作全量读取**　Minor · 现行 · 重复计算

  归档清单为空或策略拒绝时已收集阻断诊断，仍继续计算完整文件摘要。

  **建议**　此分支返回失败和缺失摘要，允许提交的包保留验证。

  定位　[fomod/runtime.py:296](../../src/transbridge/application/fomod/runtime.py#L296) [L305](../../src/transbridge/application/fomod/runtime.py#L305) [L311](../../src/transbridge/application/fomod/runtime.py#L311)

- [ ] <a id="b07"></a>**B07　FOMOD 三处等待同一次确认**　Minor · 现行 · 重复解释

  按钮、就绪说明和状态结果同时显示等待。退出确认后又有两处解释“尚未开始构建”。

  **建议**　只显示一处等待或取消状态，明确区分未启动和运行后取消。保留实际构建和覆盖确认。

  定位　[fomod/fomod_panel.py:201](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L201) [L204](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L204) [L216](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L216) [L317](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L317) [L386](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L386)

  相关测试　[operations/test_fomod_execution_feedback.py:67](../../tests/ui/operations/test_fomod_execution_feedback.py#L67)

- [ ] <a id="b08"></a>**B08　兼容返回值掩盖 XML 阶段的真实结果**　Minor · 留存 · 兼容与回退

  端口要求返回摘要，执行层仍探测签名并把所有非摘要返回换成空摘要。旧接口返回 `True` 时可同时记为已翻译和找不到 XML，返回 `None` 也不会按违反约定报错。

  **建议**　正式实现遵守协议。只在确有旧调用者的适配层转换约定值，其他异常返回明确诊断。

  定位　[stages/xml.py:18](../../src/transbridge/fomod/stages/xml.py#L18) [L50](../../src/transbridge/fomod/stages/xml.py#L50) [L59](../../src/transbridge/fomod/stages/xml.py#L59) [L70](../../src/transbridge/fomod/stages/xml.py#L70) · [fomod/pipeline.py:429](../../src/transbridge/fomod/pipeline.py#L429)

  相关测试　[tests/test_fomod_typed_pipeline.py:125](../../tests/test_fomod_typed_pipeline.py#L125)

- [ ] <a id="b09"></a>**B09　同一文件反复读入、反复识别**　Major · 现行 · 重复计算

  常规非 XML 译文文件先按路径读取和识别，进入迁移分支又读又探测。ParaTranz JSON 已拿到字节却又按路径解析，插件也会第三次读取。文件在过程中被同格式内容替换时，识别与使用可能针对不同版本。另一个打开文件入口也会重读，但已有摘要比对来拒绝中途变化。

  **建议**　在这次操作传递同一份字节和识别结果，复用 `parse_content`。保留显式格式冲突、取消、配套文件和提交身份检查。

  定位　[io/translation_import.py:74](../../src/transbridge/application/io/translation_import.py#L74) [L79](../../src/transbridge/application/io/translation_import.py#L79) [L99](../../src/transbridge/application/io/translation_import.py#L99) · [io/migration_import.py:73](../../src/transbridge/application/io/migration_import.py#L73) [L82](../../src/transbridge/application/io/migration_import.py#L82) [L172](../../src/transbridge/application/io/migration_import.py#L172) · [io/migration_json.py:19](../../src/transbridge/application/io/migration_json.py#L19) [L29](../../src/transbridge/application/io/migration_json.py#L29) · [io/paratranz.py:72](../../src/transbridge/application/io/paratranz.py#L72) [L87](../../src/transbridge/application/io/paratranz.py#L87) [L89](../../src/transbridge/application/io/paratranz.py#L89) · [io/sse_plugin_adapter.py:74](../../src/transbridge/application/io/sse_plugin_adapter.py#L74)

  续　[io/open_translation_file.py:91](../../src/transbridge/application/io/open_translation_file.py#L91) [L95](../../src/transbridge/application/io/open_translation_file.py#L95) [L118](../../src/transbridge/application/io/open_translation_file.py#L118) [L126](../../src/transbridge/application/io/open_translation_file.py#L126)

  相关测试　[io/test_translation_import_policy.py:49](../../tests/contracts/io/test_translation_import_policy.py#L49)

- [ ] <a id="b10"></a>**B10　识别一次文件格式会重复尝试解析内容**　Major · 现行 · 重复计算 · [离线复核](#probes)

  默认格式目录先做公共探测，再遍历适配器。两个 JSON 导入器分别建空目录重跑，ParaTranz 再解码，两个 XML 适配器另建树。小样本单次 `resolve` 就尝试 4 次 JSON 解码、3 次 XML 拉式解析器构造、2 次 XML 建树。这些次数包含失败尝试和构造动作，未测大文件耗时。

  **建议**　在单次识别内共享内容证据。保留扩展适配器、空数组歧义、格式冲突和正式解析时的验证。

  定位　[io/open_translation_file.py:90](../../src/transbridge/application/io/open_translation_file.py#L90) · [io/catalog.py:143](../../src/transbridge/application/io/catalog.py#L143) [L218](../../src/transbridge/application/io/catalog.py#L218) [L282](../../src/transbridge/application/io/catalog.py#L282) [L308](../../src/transbridge/application/io/catalog.py#L308) [L320](../../src/transbridge/application/io/catalog.py#L320) · [io/import_adapters.py:46](../../src/transbridge/application/io/import_adapters.py#L46) · [io/paratranz.py:48](../../src/transbridge/application/io/paratranz.py#L48) · [xml_adapters/eet.py:28](../../src/transbridge/application/io/xml_adapters/eet.py#L28)

  续　[xml_adapters/xt.py:29](../../src/transbridge/application/io/xml_adapters/xt.py#L29) · [xml_adapters/translation_xml.py:146](../../src/transbridge/application/io/xml_adapters/translation_xml.py#L146)

  相关测试　[io/test_catalog.py:53](../../tests/contracts/io/test_catalog.py#L53)

- [ ] <a id="b11"></a>**B11　变更快照元数据也重新计算全部内容的摘要**　Minor · 现行 · 重复计算 · [离线复核](#probes)

  `from_bytes` 先生成摘要，构造时再验同一份字节。插件附加元数据三次 `replace` 又各验一遍，写回预检还复算并复核草稿已验证的格式关系。

  **建议**　固定不可变字节，合并元数据构造，共享同一对象的可信计算结果。对外部传入快照、重新读盘、持久化和回读各保留独立校验。

  定位　[io/contracts.py:151](../../src/transbridge/application/io/contracts.py#L151) [L161](../../src/transbridge/application/io/contracts.py#L161) [L173](../../src/transbridge/application/io/contracts.py#L173) [L186](../../src/transbridge/application/io/contracts.py#L186) · [io/open_translation_file.py:116](../../src/transbridge/application/io/open_translation_file.py#L116) · [io/sse_plugin_adapter.py:98](../../src/transbridge/application/io/sse_plugin_adapter.py#L98) [L131](../../src/transbridge/application/io/sse_plugin_adapter.py#L131) [L148](../../src/transbridge/application/io/sse_plugin_adapter.py#L148) [L183](../../src/transbridge/application/io/sse_plugin_adapter.py#L183) · [operation_write/plan.py:32](../../src/transbridge/application/io/operation_write/plan.py#L32) · [operation_write/preflight.py:195](../../src/transbridge/application/io/operation_write/preflight.py#L195)

- [ ] <a id="b12"></a>**B12　导出成功仍再次消费一次性凭证**　Minor · 现行 · 重复计算

  正式工程包实现在替换前核对并消耗令牌，`finally` 再调同一方法，成功路径第二次必然返回凭证失效且被忽略。

  **建议**　只对尚未消费的令牌做退出清理。保留发布前所有者、工程和修订检查。

  定位　[bootstrap/persistence.py:139](../../src/transbridge/bootstrap/persistence.py#L139) · [project_store/archive.py:109](../../src/transbridge/persistence/project_store/archive.py#L109) [L114](../../src/transbridge/persistence/project_store/archive.py#L114) · [projects/lifecycle.py:802](../../src/transbridge/application/projects/lifecycle.py#L802) · [projects/export_leases.py:54](../../src/transbridge/application/projects/export_leases.py#L54) [L76](../../src/transbridge/application/projects/export_leases.py#L76) · [persistence/project_archive.py:173](../../src/transbridge/persistence/project_archive.py#L173)

  相关测试　[projects/test_lifecycle.py:585](../../tests/application/projects/test_lifecycle.py#L585)

- [ ] <a id="b13"></a>**B13　分类上传为备用路径计算匹配**　Minor · 现行 · 重复计算

  正式装配已有 `ProjectSourceReads`，仍先取旧基线并为每个来源生成匹配元组。仅未注入存储读取服务时使用结果。

  **建议**　只在兼容分支加载和匹配旧基线。两条路径都保留命名空间和来源修订检查。

  定位　[bootstrap/persistence.py:174](../../src/transbridge/bootstrap/persistence.py#L174) · [projects/categorized_upload.py:98](../../src/transbridge/application/projects/categorized_upload.py#L98) [L219](../../src/transbridge/application/projects/categorized_upload.py#L219) [L226](../../src/transbridge/application/projects/categorized_upload.py#L226)

  相关测试　[projects/test_categorized_upload.py:255](../../tests/application/projects/test_categorized_upload.py#L255)

- [ ] <a id="b14"></a>**B14　已成功缓存的下载又走失败判断**　Minor · 留存 · 兼容与回退

  缓存只接收无错误且有路径的冻结结果，组装时再判断无路径，补入时重复判断无错。缺路径已在接收端报告。

  **建议**　将失败与缺失处理集中在接收点。保留跨轮累计限制、来源重叠和重试。

  定位　[sync/project_download.py:229](../../src/transbridge/application/sync/project_download.py#L229) [L245](../../src/transbridge/application/sync/project_download.py#L245) [L259](../../src/transbridge/application/sync/project_download.py#L259) [L278](../../src/transbridge/application/sync/project_download.py#L278) · [paratranz/batch_download_snapshot.py:57](../../src/transbridge/paratranz/batch_download_snapshot.py#L57)

  相关测试　[operations/test_batch_download_session.py:270](../../tests/ui/operations/test_batch_download_session.py#L270)

- [ ] <a id="b15"></a>**B15　发布来源的持久化开关不起作用**　Minor · 留存 · 兼容与回退

  两个入口依照是否带初始译文等条件计算 `persist`，私有发布方法接收却不使用。看起来存在两套保存策略。

  **建议**　移除失效的内部选项，保留对最终输入的捕获、原子提交和版本保护。

  定位　[projects/source_commands.py:104](../../src/transbridge/application/projects/source_commands.py#L104) [L125](../../src/transbridge/application/projects/source_commands.py#L125) [L136](../../src/transbridge/application/projects/source_commands.py#L136) [L191](../../src/transbridge/application/projects/source_commands.py#L191) [L214](../../src/transbridge/application/projects/source_commands.py#L214)

  相关测试　[projects/test_source_commands.py:155](../../tests/application/projects/test_source_commands.py#L155)

- [ ] <a id="b16"></a>**B16　写回传入当前编码但不使用**　Minor · 留存 · 兼容与回退

  协调器传当前设置的 `input_encoding`，绑定函数采用已保存快照的读取选项。额外参数容易误导维护者恢复错误的覆盖逻辑。

  **建议**　内部停止传无效选项，公共签名按兼容要求处理。继续使用快照的编码。

  定位　[coordinators/write_input_coordinator.py:259](../../src/transbridge/ui/coordinators/write_input_coordinator.py#L259) · [projects/write_inputs.py:73](../../src/transbridge/application/projects/write_inputs.py#L73) [L80](../../src/transbridge/application/projects/write_inputs.py#L80) [L88](../../src/transbridge/application/projects/write_inputs.py#L88)

  相关测试　[project_store/test_source_extraction.py:178](../../tests/persistence/project_store/test_source_extraction.py#L178)

- [ ] <a id="b17"></a>**B17　增量构建把所有异常都当缓存损坏**　Minor · 留存 · 兼容与回退

  缓存读取还包含仓库 `get_build` 等调用。宽泛捕获会将存储故障或编程错误标成 `CACHE_CORRUPT` 并尝试全量重建。当前桌面默认使用完整构建器。

  **建议**　只对已知缓存缺失、陈旧或损坏回退，保留其余异常原因。

  定位　[incremental/builder.py:73](../../src/transbridge/application/terminology/incremental/builder.py#L73) [L118](../../src/transbridge/application/terminology/incremental/builder.py#L118) [L142](../../src/transbridge/application/terminology/incremental/builder.py#L142) [L219](../../src/transbridge/application/terminology/incremental/builder.py#L219) [L242](../../src/transbridge/application/terminology/incremental/builder.py#L242) · [bootstrap/terminology_build.py:55](../../src/transbridge/bootstrap/terminology_build.py#L55)

  相关测试　[terminology/test_incremental.py:217](../../tests/application/terminology/test_incremental.py#L217)

- [ ] <a id="b18"></a>**B18　没有回调也连续读两次术语文件**　Minor · 现行 · 重复计算

  共享术语发布写入后读回核对，`acknowledge` 为空时紧接着再读同一文件。第二次没有需要包围的回调。

  **建议**　无回调时保留一次写后验证。有确认回调时继续防止回调期间外部改写。

  定位　[ai_translator/generated_term_writer.py:88](../../src/transbridge/ai_translator/generated_term_writer.py#L88) [L93](../../src/transbridge/ai_translator/generated_term_writer.py#L93) · [ai_translator/shared_term_pool.py:262](../../src/transbridge/ai_translator/shared_term_pool.py#L262) [L266](../../src/transbridge/ai_translator/shared_term_pool.py#L266) [L270](../../src/transbridge/ai_translator/shared_term_pool.py#L270)

- [ ] <a id="b19"></a>**B19　18 个位置各自实现取消信号判断**　Minor · 现行 · 重复计算

  语法树比对找到三组相同函数体。9 份兼容属性、方法和 Event，5 份按 IO 令牌读取，4 份导入取消检查并报同一个错。部分实现仅在没有 `is_cancelled` 时回退，另一些在值为假时也检查 `is_set`。

  **建议**　按已有契约复用判断，先测试两种信号并存时的优先级。保留各阶段取消检查点和领域异常。

  定位　[fomod/candidate_planner.py:273](../../src/transbridge/application/fomod/candidate_planner.py#L273) · [fomod/pipeline.py:292](../../src/transbridge/application/fomod/pipeline.py#L292) · [fomod/publish.py:438](../../src/transbridge/application/fomod/publish.py#L438) · [fomod/translation.py:215](../../src/transbridge/application/fomod/translation.py#L215) · [archive/contract.py:45](../../src/transbridge/fileops/archive/contract.py#L45)

  续　[fomod/pipeline.py:500](../../src/transbridge/fomod/pipeline.py#L500) · [migrator/key_migrator.py:222](../../src/transbridge/migrator/key_migrator.py#L222) · [translation_memory/library_tm_adapter.py:148](../../src/transbridge/translation_memory/library_tm_adapter.py#L148) · [translation_memory/service.py:236](../../src/transbridge/translation_memory/service.py#L236) · [io/contracts.py:200](../../src/transbridge/application/io/contracts.py#L200)

  续　[io/eet_adapter.py:234](../../src/transbridge/application/io/eet_adapter.py#L234) · [io/paratranz.py:367](../../src/transbridge/application/io/paratranz.py#L367) · [io/sst_adapter.py:270](../../src/transbridge/application/io/sst_adapter.py#L270) · [io/strings_adapter.py:475](../../src/transbridge/application/io/strings_adapter.py#L475) · [io/legacy_migration.py:30](../../src/transbridge/application/io/legacy_migration.py#L30)

  续　[io/migration_entry.py:47](../../src/transbridge/application/io/migration_entry.py#L47) · [io/translation_import.py:25](../../src/transbridge/application/io/translation_import.py#L25) · [io/xml_translation_import.py:17](../../src/transbridge/application/io/xml_translation_import.py#L17)

- [ ] <a id="b20"></a>**B20　构建同步失败一律建议重建锁文件**　Minor · 现行 · 误导提示

  只检查 `uv sync` 的非零退出码，就断言环境和锁不一致并要求重建两者。下载、权限或文件占用也会进入此分支。

  **建议**　保留失败退出，提示查看原始错误，仅在已证实依赖变更时调整锁文件。

  定位　[build.bat:15](../../build.bat#L15) [L17](../../build.bat#L17)

- [ ] <a id="b21"></a>**B21　存储目标不可用时作无关保证**　Minor · 现行 · 重复解释

  迁移目标是文件或非空目录都提示“必须为空，现有内容不会被覆盖”。旧归档路径对已有工程、目录记录和同名分别重复未覆盖保证。

  **建议**　指出需要空目录、另选位置或处理重名。保留拒绝覆盖和目录重叠检查，旧工程包入口单独核对。

  定位　[config/storage_migration.py:194](../../src/transbridge/config/storage_migration.py#L194) · [persistence/project_archive.py:322](../../src/transbridge/persistence/project_archive.py#L322) [L326](../../src/transbridge/persistence/project_archive.py#L326) [L329](../../src/transbridge/persistence/project_archive.py#L329)

[返回模块索引](#areas) · [返回现象索引](#symptoms)

<a id="probes"></a>

## 离线复核结果

以下小实验在仓库现有 Python 环境中执行。Qt 使用 `offscreen`，外部服务使用本地替身。每行只描述该实验实际观察到的行为。

| 条目 | 输入与步骤 | 实际结果 |
| --- | --- | --- |
| [S01](#s01) | 令当前会话可执行，对另一个失败请求调用 `RequestBinding.control` 的 `restart`。用替身记录动作，确认框返回取消 | 依次收到取消准备、释放回合、使确认卡失效、`abort_execution`，随后才读取目标请求、询问并收到取消。未启动真实后台任务。 |
| [S02](#s02) | 用内存存储替身分别模拟初次保存失败和合入回执待补写。以同一会话身份各调用一次 `load_task_result` | 第一种先调用 `retry_save`。第二种依次调用 `retry_receipts`、`save_results`、`update_metadata`。两种情况下，这些调用都在 `load_results` 前发生。 |
| [N06](#n06) | 直接向 `import_transbridge` 传入路径，替身返回标识和名称均无冲突，并记录归档服务调用 | 先检查冲突，再调用 `import_project`，最后询问是否打开。检查与导入之间没有再次确认。未写入真实工程。 |
| [N01](#n01) [N02](#n02) | 用命令面板测试的可用状态和一个动态内容候选，分别激活“打开 demo”“FOMOD”“下载并合并” | 三项请求的 `requires_confirmation` 都是 `True`。实验停在分派前。 |
| [N09](#n09) | 复用同一个 `DropReviewDialog`，先传空输入，再传可用 FOMOD 候选 | 确认按钮恢复为“打开候选计划”，取消按钮仍是“关闭”。 |
| [A03](#a03) [A04](#a04) [A05](#a05) | 向 `FormatValidator` 分别传入 `don't`、`O'Brien`、`test (`、以 U+FEFF 开头的文本和 `👩‍💻` | 两个单词都报引号未闭合，括号报两次，U+FEFF 在一条提示中列出两遍，组合表情被建议移除 U+200D。 |
| [A03](#a03) | 在 `PostProcessor` 中启用格式校验和修复，关闭其他检查，替换修复器并处理 `don't` | 替身收到 1 条待修复译文。没有发送模型请求。 |
| [S22](#s22) | 检查 `sample.json` 的解析器，调用 `register_all()` 后重查。再用两种解析器分别读取仓库里的[普通 JSON 样本](../changelogs/project-storage-redesign/story-01-to-10/benchmark-current.json) | 注册前后都选中 `ParatranzParser`。样本报 `ParaTranz JSON root must be an array.`，同一文件交给 `TextFileParser` 得到 11,912 个字符。 |
| [B01](#b01) | 构造两个未分页来源，仅 A 的 `ORIGINAL_KNOWN` 为假。以 `batch=None` 调用 `begin_upload`，未装配补充原文协调器 | A 活动时未调用上传选择入口，切到 B 后同样两份内容可以进入选择。正式装配下还要看补充原文分支。 |
| [B02](#b02) | 用默认策略评估发布阶段 `-1`、`9`、`77` | 前两者均不阻断，`77` 返回 `STAGE_INVALID`，阻断发布。对应界面的分类依据见源码。 |
| [B04](#b04) | 生成失败的批量导出回执，应用现有单文件提示替换 | 仍保留“请重新运行预检”。按钮隐藏逻辑见导出窗口。 |
| [B10](#b10) | 分别向默认格式目录传入 `[{"key":"01","original":"A","translation":"B","stage":1}]` 和 `<SSTXMLRessources/>`。用包装真实函数的 `unittest.mock.patch` 计次 | 每次 `resolve` 都调用 `json.loads` 4 次、构造 `XMLPullParser` 3 次、调用 `ET.fromstring` 2 次。次数含失败尝试，未测大文件耗时。 |
| [B11](#b11) | 包装 `hashlib.sha256` 计次，对同一 XML 样本调用 `SourceSnapshot.from_bytes`，再用 `dataclasses.replace` 三次只改元数据 | 构造时调用 2 次，三次替换后累计 5 次。 |

<a id="evidence"></a>

## 审查范围与验证记录

### 如何筛查

- 审查起点由 `git ls-files -z` 列出 5,089 个受版本控制的文件。使用 Python 语法树扫描全部 3,247 个 Python 文件，其中 `src` 1,847 个（UI 672 个，其他 1,175 个）、`tests` 1,329 个、`scripts` 65 个、`tools` 4 个、安装器与 `.agents` 各 1 个。
- 从确认框、成功回执、错误恢复、常驻提示、权限、预检、文件读取、摘要、重复判断和兼容分支筛出候选。结合 `rg` 检索本地化资源、构建安装脚本、需求、设计决策和旧报告，沿候选调用链核对入口、状态变化、用户选择及测试约束。未逐页人工操作，也未把关键词命中数当作问题数。
- 参照[12 月 2 日常驻文案审查](ui-persistent-copy-audit-2026-12-02.md)复查旧文案，历史 81 处没有累加。例如[空工程说明](../../src/transbridge/ui/shell/start_creation_panel.py#L105)现为无障碍描述，[快捷键说明](../../src/transbridge/ui/workbench/step2.py#L197)现为悬浮提示。历史文档、外部依赖、二进制和用户数据未作为当前产品行为统计。
- 链接按审查工作树行号记录。审查期间另有导入实现、相关测试和变更日志在修改，已复核 [B09](#b09) 的迁移分支。相关测试链接用于定位已有约束，实际运行范围以命令为准。

### 检查结果

| 检查 | 结果 |
| --- | --- |
| 命令搜索、拖放、引导、工程和同步，9 个测试文件 | 134 通过，1 跳过。当前环境无法创建符号链接，见[跳过条件](../../tests/ui/test_safe_drop_router.py#L202)。 |
| AI、术语、助手、阶段策略、预检和执行反馈，13 个测试文件 | 169 通过。 |
| 两组合计 | 303 通过，1 跳过。出现 SWIG 和旧写入接口相关弃用警告。 |
| Ruff | 静态检查通过，3,176 个文件的格式检查通过。首次运行有缓存目录访问警告，禁用 Ruff 缓存后复查通过。 |

两组测试首次在沙箱内运行时，临时工程目录发布遇到 Windows 拒绝访问。取得执行权限后按下列命令重跑，表中记录重跑结果。未运行全量 pytest、真实云端同步、模型调用或桌面逐页验收。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest tests/ui/test_command_palette_help.py tests/ui/test_safe_drop_router.py tests/ui/test_safe_drop_binding.py tests/ui/test_accessibility_contracts.py tests/ui/guidance/test_state_matrix.py tests/ui/test_project_creation_form.py tests/ui/test_project_creation_file_workflow.py tests/ui/operations/test_upload_policy_flow.py tests/ui/operations/test_sync_review_dialog.py -q -rs -p no:cacheprovider
uv run --offline --no-sync --no-cache pytest tests/ai_translator/post_processor/test_format_validator.py tests/ui/tools/test_ai_session_preparation.py tests/ui/tools/test_unified_task_runtime.py tests/ui/tools/test_embedding_model_dialog.py tests/ui/tools/terminology/test_operation_feedback.py tests/ui/tools/terminology/test_term_editing.py tests/smart_assistant/test_tool_confirmation.py tests/smart_assistant/tools/test_translation_task_lifecycle.py tests/application/assistant_requests/test_result_review.py tests/contracts/io/test_stage_policy.py tests/application/test_preflight_boundaries.py tests/ui/operations/test_write_execution_feedback.py tests/ui/operations/test_fomod_execution_feedback.py -q -rs -p no:cacheprovider
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```
