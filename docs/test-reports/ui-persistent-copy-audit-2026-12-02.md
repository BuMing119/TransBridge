# TransBridge UI 常驻提示与说明文案审查报告

在当前工作树中确认 **81 处可清理的 UI 文案或说明块，高 15 处、中 39 处、低 27 处**。最典型的是启动页星芒卡、外观设置底部通知框、工作台快捷键条，以及批量下载窗口反复显示的“点击下载并保存”通知。审查基于 2026-12-02 的工作树，含当时已有的未提交改动。

这些问题主要散落在各页面自行创建的 `QLabel`、按钮副标题和状态栏默认文案里。**没有发现统一的 `HintCard` 可以一处清理全库**。工作台的 `GuidanceBanner` 占 1 处，而且正常翻译状态下，默认“自动”模式会隐藏它。

下列编号可直接用于确认修改范围。① 静态卡片或说明框，② 提前解释操作，③ 冗余副标题或说明段落，④ 常驻操作教学。计数按可独立清理的位置或同组文案，同一控件切换出的不同句子合计一处。对带按钮、计数、警告或真实状态的控件，建议只针对列出的文案。

**国际化核对**：中文目录采用源语言 `msgid` 回退。下列命中里，**C1** 通过 gettext 渲染，已列出完整 key。其余为 Python 直接赋值、拼接或从业务对象传入的文本。[中文资源声明 · i18n/locales/zh-CN/LC_MESSAGES/transbridge.po:11](../../src/transbridge/ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po#L11)

## 优先级对照索引

勾选框用于标记已核对的条目。讨论或确认修改范围时可直接引用编号。

- **高（15）**　[S1](#s1)、[S4](#s4)、[W1](#w1)、[P1](#p1)、[C1](#c1)、[O1](#o1)、[A7](#a7)、[A9](#a9)、[H7](#h7)、[T1](#t1)、[T2](#t2)、[T6](#t6)、[T8](#t8)、[T11](#t11)、[T12](#t12)
- **中（39）**　[S2](#s2)、[S6](#s6)、[S7](#s7)、[S10](#s10)、[F1](#f1)、[F3](#f3)、[F4](#f4)、[W2](#w2)、[W4](#w4)、[C2](#c2)、[C3](#c3)、[C5](#c5)、[C6](#c6)、[C7](#c7)、[O2](#o2)、[O3](#o3)、[O4](#o4)、[O5](#o5)、[O7](#o7)、[O8](#o8)、[A1](#a1)、[A4](#a4)、[A5](#a5)、[A8](#a8)、[A10](#a10)、[A11](#a11)、[A12](#a12)、[H1](#h1)、[H3](#h3)、[H5](#h5)、[T3](#t3)、[T4](#t4)、[T5](#t5)、[T7](#t7)、[T10](#t10)、[T16](#t16)、[T17](#t17)、[T18](#t18)、[T19](#t19)
- **低（27）**　[S3](#s3)、[S5](#s5)、[S8](#s8)、[S9](#s9)、[F2](#f2)、[W3](#w3)、[W5](#w5)、[C4](#c4)、[C8](#c8)、[C9](#c9)、[C10](#c10)、[O6](#o6)、[O9](#o9)、[O10](#o10)、[A2](#a2)、[A3](#a3)、[A6](#a6)、[A13](#a13)、[H2](#h2)、[H4](#h4)、[H6](#h6)、[T9](#t9)、[T13](#t13)、[T14](#t14)、[T15](#t15)、[T20](#t20)、[T21](#t21)

## 启动页、工程选择与更新窗口 · 10 处

- [ ] <a id="s1"></a>**S1 · 高 · ① · 直接删除**　“打开本地工程时，可选择当前窗口或新窗口。”启动页右栏底部单独占位的 `QFrame`，有底色、1 像素边框、12 像素圆角和 `sparkles` 图标。离屏实例确认卡内按钮数为 0。真正打开工程时已有窗口选择弹窗。[文案与挂载 · shell/start_creation_panel.py:123](../../src/transbridge/ui/shell/start_creation_panel.py#L123) · [图标 · shell/start_creation_panel.py:138](../../src/transbridge/ui/shell/start_creation_panel.py#L138) · [样式 · foundation/start_creation_style.py:40](../../src/transbridge/ui/foundation/start_creation_style.py#L40)
- [ ] <a id="s2"></a>**S2 · 中 · ③ · 直接删除**　“工作区 · Mod 本地化翻译工具”。“开始”标题下的次级 `QLabel`，给产品贴标签，没有提供本页操作或工程信息。[shell/start_center_landing.py:165](../../src/transbridge/ui/shell/start_center_landing.py#L165)
- [ ] <a id="s3"></a>**S3 · 低 · ③ · 降级为 Tooltip**　“稍后添加翻译文件”。这是“创建空工程”按钮的第二行。按钮有真实动作，可以只收掉解释行。[shell/start_creation_panel.py:103](../../src/transbridge/ui/shell/start_creation_panel.py#L103)
- [ ] <a id="s4"></a>**S4 · 高 · ③ · 直接删除**　“请选择如何打开这个本地工程。”正上方标题已经是“选择打开方式”，下方紧接两个选项。这一整行没有新增信息。[shell/project_open_choice_dialog.py:112](../../src/transbridge/ui/shell/project_open_choice_dialog.py#L112)
- [ ] <a id="s5"></a>**S5 · 低 · ③ · 降级为 Tooltip**　“关闭当前工程视图并切换到所选工程”及“保留当前窗口，同时启动一个独立窗口”。两个可点击选项各自再配一行次级标签。建议优先收掉新窗口选项的同义复述；当前窗口会发生切换的信息可保留在悬停说明里。[当前窗口 · shell/project_open_choice_dialog.py:141](../../src/transbridge/ui/shell/project_open_choice_dialog.py#L141) · [新窗口 · shell/project_open_choice_dialog.py:147](../../src/transbridge/ui/shell/project_open_choice_dialog.py#L147)
- [ ] <a id="s6"></a>**S6 · 中 · ③ · 直接删除**　“选择要打开的本地工程”。工程列表有数据时，这句话被插到顶部状态栏。窗口标题和“打开”按钮已经说明任务。只删正常分支的这句，目录诊断和真正的无工程状态仍有用途。[project_picker_dialog.py:100](../../src/transbridge/ui/project_picker_dialog.py#L100)
- [ ] <a id="s7"></a>**S7 · 中 · ③ · 直接删除**　“选择将插件加入当前项目，或用它创建一个新项目。”拖入插件后的正常态折行标签，逐一复述下方“加入当前项目”“新建项目”两个按钮。同一位置还会显示无法加入的原因，需保留该分支。[shell/plugin_drop_dialog.py:21](../../src/transbridge/ui/shell/plugin_drop_dialog.py#L21)
- [ ] <a id="s8"></a>**S8 · 低 · ② · 精简为一句话**　普通拖放候选在对象路径后固定显示“范围：只打开现有功能的编辑/预检页面。恢复方式：取消不会执行网络、覆盖、解压或发布操作。”保留“下一步仅打开预检”即可。拒绝不安全文件时的诊断是另一个分支。[drop_review.py:74](../../src/transbridge/ui/drop_review.py#L74)
- [ ] <a id="s9"></a>**S9 · 低 · ③ · 直接删除**　“TRANSBRIDGE · 软件更新”。更新窗口正文最上方的品牌眉题，与窗口标题“TransBridge 软件更新”重复；下方已有最新版本、当前版本和更新日志。[shell/update_dialog.py:64](../../src/transbridge/ui/shell/update_dialog.py#L64)
- [ ] <a id="s10"></a>**S10 · 中 · ① · 直接删除**　“有可用更新”。最新版本号旁有独立的有底色圆角贴纸，文本在创建时写死。当前版本、最新版本及下方真实下载状态已分别展示。[shell/update_dialog.py:77](../../src/transbridge/ui/shell/update_dialog.py#L77) · [贴纸样式 · foundation/task_visual_style.py:143](../../src/transbridge/ui/foundation/task_visual_style.py#L143)

## 简易模式「文件翻译」· 4 处

- [ ] <a id="f1"></a>**F1 · 中 · ③ · 直接删除**　“单文件快速翻译、沿用与导出”。页标题下的次级 `ElidedLabel`，把紧随其后的三个操作再列一次。[shell/file_desk_view.py:156](../../src/transbridge/ui/shell/file_desk_view.py#L156)
- [ ] <a id="f2"></a>**F2 · 低 · ② · 精简为一句话**　AI 操作卡第二行会显示“所有词条已翻译，可继续润色或复查”或“自动翻译当前文件的未译原文”，还可能拼上“可在右上角设置配置 AI 模型”。建议保留待翻译条数、完成状态和实际模型名，删去功能介绍与方位指路。[shell/file_desk_details.py:217](../../src/transbridge/ui/shell/file_desk_details.py#L217)
- [ ] <a id="f3"></a>**F3 · 中 · ② · 延后到具体操作弹窗中**　“从旧版插件、EET / SST / XML / JSON / Strings 导入译文”；有记录后又在文件名后加“点击导入或更换译文文件”。都是可点击导入卡的第二行。上次使用的文件有价值，格式大全和点击教学可移到选择器。[shell/file_desk_details.py:242](../../src/transbridge/ui/shell/file_desk_details.py#L242)
- [ ] <a id="f4"></a>**F4 · 中 · ② · 延后到具体操作弹窗中**　导出块在译文计数后拼“可写回插件或导出为 XT / EET / ParaTranz”，无译文时又预告“点击导出将先引导导入已有译文”。保留真实数量或无译文状态，格式和下一步放到导出流程。[shell/file_desk_details.py:228](../../src/transbridge/ui/shell/file_desk_details.py#L228)

## 工作台与 ParaTranz 管理 · 6 处

- [ ] <a id="w1"></a>**W1 · 高 · ④ · 降级为 Tooltip**　“双击编辑 · F2 行内编辑 · Ctrl+S 保存”。工作台表格右下角单独的 9 点次级标签，长期和左侧选中数量并排。只需移走快捷键行。[workbench/step2.py:256](../../src/transbridge/ui/workbench/step2.py#L256)
- [ ] <a id="w2"></a>**W2 · 中 · ④ · 延后到具体操作弹窗中**　工作台上方的 `GuidanceBanner` 在“详细”模式展开时，会追加“运行前可以确认作用域、估算和覆盖策略。”“检查入口会保留当前筛选、选择和词条位置。”“正式副作用前会先显示输出计划和预检结果。”三句分别来自翻译、检查、发布状态，使用同一个原因标签。横幅有真实操作按钮，只建议清理这些教学尾句。“自动”模式在上述正常状态隐藏横幅，“紧凑”模式只展示原因。[工作台挂载 · workbench/widget.py:149](../../src/transbridge/ui/workbench/widget.py#L149) · [文案 · guidance/state_machine.py:52](../../src/transbridge/ui/guidance/state_machine.py#L52) · [可见性 · guidance/presentation.py:30](../../src/transbridge/ui/guidance/presentation.py#L30)
- [ ] <a id="w3"></a>**W3 · 低 · ② · 降级为 Tooltip**　“按文件内容识别格式；多文件逐个打开。”文件浏览行和格式选择器之间固定多出一行。它解释程序如何处理输入，可以挂到格式控件或浏览按钮上。[workbench/open_file_dialog.py:54](../../src/transbridge/ui/workbench/open_file_dialog.py#L54)
- [ ] <a id="w4"></a>**W4 · 中 · ③ · 直接删除**　“修改仅在点击‘保存并关闭’后生效。”标签管理窗把保存按钮的语义再写成一整行，下方按钮本身已经叫“保存并关闭”。[workbench/labels_view.py:111](../../src/transbridge/ui/workbench/labels_view.py#L111)
- [ ] <a id="w5"></a>**W5 · 低 · ② · 精简为一句话**　“选择‘我的项目’中的一个项目。此选择只会在确认后绑定到当前本地工程。”同步目标弹窗顶部折行标签；从单文件入口打开时又变为“选择当前文件使用的 ParaTranz 项目。”建议只在绑定范围确实需要区分时显示，例如多个源文件共用同一目标。[默认文案 · workbench/remote_target_view.py:88](../../src/transbridge/ui/workbench/remote_target_view.py#L88) · [文件入口分支 · workbench/remote_target_view.py:587](../../src/transbridge/ui/workbench/remote_target_view.py#L587)
- [ ] <a id="p1"></a>**P1 · 高 · ④ · 降级为 Tooltip**　“双击词条可查看详情/编辑”。ParaTranz 词条页在工具栏下方为它单独留一行，还设置了 `INFO` 状态。表格本身已有双击行为和无障碍说明。[paratranz/strings_tab.py:123](../../src/transbridge/ui/paratranz/strings_tab.py#L123)

## 设置中心与项目编码 · 10 处

- [ ] <a id="c1"></a>**C1 · 高 · ① · 直接删除**　外观页主题预览下方的圆角通知框。**gettext key / 实际中文均为** `语言设置将在重启应用后生效；无障碍功能保持系统默认键盘行为。` 本页提供主题模式与主题选择，这段文案没有对应的语言或键盘控件。[实际挂载 · settings/center_layout.py:266](../../src/transbridge/ui/settings/center_layout.py#L266) · [msgid · i18n/messages.pot:382](../../src/transbridge/ui/i18n/messages.pot#L382) · [通知框样式 · foundation/components/__init__.py:71](../../src/transbridge/ui/foundation/components/__init__.py#L71)
- [ ] <a id="c2"></a>**C2 · 中 · ③ · 精简为一句话**　AI 服务表单顶部：“这些设置供所有 AI 任务共用。任务窗口只显示服务状态，不显示密钥。”前句交代作用范围，后句在设置页提前介绍另一个窗口。[settings/ai_service_page.py:29](../../src/transbridge/ui/settings/ai_service_page.py#L29)
- [ ] <a id="c3"></a>**C3 · 中 · ③ · 精简为一句话**　AI 默认参数页顶部：“这里编辑新任务使用的默认质量方案；任务弹窗仍可为单次运行覆盖这些值。”可缩为“单次任务可覆盖这些默认值。”[settings/ai_defaults_page.py:43](../../src/transbridge/ui/settings/ai_defaults_page.py#L43)
- [ ] <a id="c4"></a>**C4 · 低 · ② · 精简为一句话**　“关闭后保留完整历史，不滚动裁剪旧消息；达到上下文容量限制时会暂停并提示处理。”自动摘要开关下面永久占一行，用短句保留“关闭后达到容量上限会暂停”这一决策信息即可。[settings/ai_service_page.py:90](../../src/transbridge/ui/settings/ai_service_page.py#L90)
- [ ] <a id="c5"></a>**C5 · 中 · ② · 精简为一句话**　Embedding 页首：“关闭后仍保留精确和字面术语匹配；本地模型路径由模型管理器维护。”前半句有助于判断能否关闭；后半句是模型管理器的实现与导航说明。[settings/embedding_page.py:26](../../src/transbridge/ui/settings/embedding_page.py#L26)
- [ ] <a id="c6"></a>**C6 · 中 · ③ · 精简为一句话**　结果与冲突页首：“仅在同一个词条有不同修改时使用。未冲突的结果正常合入；原文变化或词条删除时保留结果待处理。设置影响之后开始的任务。”可以突出两个会影响当前选择的条件，即仅用于新任务的同词条冲突。[settings/task_results_page.py:19](../../src/transbridge/ui/settings/task_results_page.py#L19)
- [ ] <a id="c7"></a>**C7 · 中 · ③ · 精简为一句话**　默认编码表单前用三句介绍 Skyrim SE、创建新项目时复制默认值，以及“已有项目可在‘项目 → 文本编码’中修改”。保留默认设置影响新项目和独立文件的范围即可。[settings/text_encoding_page.py:19](../../src/transbridge/ui/settings/text_encoding_page.py#L19)
- [ ] <a id="c8"></a>**C8 · 低 · ③ · 直接删除**　共用编码控件在普通分支另写“按 {所选编码} 读取文本。”，与下拉框当前值相同。只删这个分支；UTF-8 失败时采用哪种回退编码是真实规则。该控件同时用于通用设置和项目编码，按共用实现计一处。[控件 · text_encoding_fields.py:55](../../src/transbridge/ui/text_encoding_fields.py#L55) · [设置页 · settings/text_encoding_page.py:33](../../src/transbridge/ui/settings/text_encoding_page.py#L33) · [项目页 · project_text_encoding_dialog.py:21](../../src/transbridge/ui/project_text_encoding_dialog.py#L21)
- [ ] <a id="c9"></a>**C9 · 低 · ② · 精简为一句话**　项目编码窗口底部：“保存设置不会改动已有原文。需要应用新的读取规则时，请使用‘更新来源’。”保留“已有原文需更新来源后才会重读”即可。[project_text_encoding_dialog.py:23](../../src/transbridge/ui/project_text_encoding_dialog.py#L23)
- [ ] <a id="c10"></a>**C10 · 低 · ② · 直接删除**　手动容量低于模型自动容量时，状态行在实际数值后追加“可点击‘使用自动容量’。”旁边已有同名按钮。只删点击指令，保留两个容量值。[settings/ai_service_page.py:143](../../src/transbridge/ui/settings/ai_service_page.py#L143)

## 下载、上传、同步与导出 · 10 处

- [ ] <a id="o1"></a>**O1 · 高 · ①④ · 直接删除**　“选好插件和更新方式后，点击‘下载并保存’。”批量下载窗口会在空闲时把这句放进 `INFO` 通知条，改变勾选后再次写入，连已经选好插件时也会出现。真实下载进度、错误和重试状态需要保留。[operations/batch_download_dialog.py:199](../../src/transbridge/ui/operations/batch_download_dialog.py#L199)
- [ ] <a id="o2"></a>**O2 · 中 · ② · 精简为一句话**　同一窗口顶部还有一段：“选择插件后下载并保存译文。分歧可在本轮确认，关闭后清理下载数据，再次下载会重新读取云端。”保留会影响用户决定的本轮数据生命周期；首句与主按钮重复。[operations/batch_download_dialog.py:93](../../src/transbridge/ui/operations/batch_download_dialog.py#L93)
- [ ] <a id="o3"></a>**O3 · 中 · ② · 精简为一句话**　差异审阅标题下：“先比较内容，再决定这条是否更新。不确定的可以先放着，其余翻译可以继续更新。”只需交代未决定的条目可以跳过。[实际挂载 · operations/sync_review_dialog.py:62](../../src/transbridge/ui/operations/sync_review_dialog.py#L62) · [文案 · operations/sync_review_direction.py:27](../../src/transbridge/ui/operations/sync_review_direction.py#L27)
- [ ] <a id="o4"></a>**O4 · 中 · ③ · 直接删除**　对比区左卡标题“我的内容”下面又固定写“当前工程中的翻译”，并按右侧选择器高度给它定高。可以将卡标题直接命名为“工程中的译文”。[operations/sync_review_detail.py:101](../../src/transbridge/ui/operations/sync_review_detail.py#L101)
- [ ] <a id="o5"></a>**O5 · 中 · ② · 延后到具体操作弹窗中**　下载审阅遇到多条等译云端记录时，会追加“以后上传时，若仍有多个目标，需要另行确认。”保留本轮采用共同译文的事实，将未来上传的规则放到上传环节。[operations/sync_review_detail.py:228](../../src/transbridge/ui/operations/sync_review_detail.py#L228)
- [ ] <a id="o6"></a>**O6 · 低 · ③ · 精简为一句话**　项目所有者首次配置上传规则时，问题下面又写“你可以为你的项目配置更加自定义的上传规则，以约束成员的上传行为”。有价值的部分只有规则对成员生效。[operations/upload_policy_flow.py:86](../../src/transbridge/ui/operations/upload_policy_flow.py#L86)
- [ ] <a id="o7"></a>**O7 · 中 · ② · 直接删除**　默认规则保存成功后，信息弹窗又写“以后可以在上传窗口中点「编辑项目政策」修改。”这是成功回执下方的额外指路。[operations/upload_policy_flow.py:102](../../src/transbridge/ui/operations/upload_policy_flow.py#L102)
- [ ] <a id="o8"></a>**O8 · 中 · ② · 精简为一句话**　多方案导出框内固定显示“不勾选：使用当前方案。勾选后：每个方案导出到各自文件夹，原译文不变。”可缩为“默认使用当前方案，多选时按方案分目录导出。”[operations/write_scheme_fields.py:29](../../src/transbridge/ui/operations/write_scheme_fields.py#L29)
- [ ] <a id="o9"></a>**O9 · 低 · ③ · 直接删除**　方案差异统计行在数量后又加“只显示方案之间不同的译文。”窗口标题和差异表已表达这一点，计数和转换提示数应保留。[operations/scheme_comparison_dialog.py:100](../../src/transbridge/ui/operations/scheme_comparison_dialog.py#L100)
- [ ] <a id="o10"></a>**O10 · 低 · ③ · 精简为一句话**　补充来源向导页首固定拼接“{操作名} · 已保存的译文仍保留在工程中。”跳过选项和最终范围页还会说明译文保留行为，可把这项保证集中在实际选择跳过的位置。[source_input_batch_dialog.py:134](../../src/transbridge/ui/source_input_batch_dialog.py#L134)

## AI 翻译、任务与模型窗口 · 13 处

- [ ] <a id="a1"></a>**A1 · 中 · ④ · 降级为 Tooltip**　“勾选一个或多个插件；拖拽调整顺序”。任务左栏“处理内容”下的永久 `Hint` 标签。拖拽能力可挂在列表上，勾选框和全选按钮已说明选择方式。[tools/ai_translator/task_sources_view.py:44](../../src/transbridge/ui/tools/ai_translator/task_sources_view.py#L44)
- [ ] <a id="a2"></a>**A2 · 低 · ② · 精简为一句话**　“筛选条件应用于已选插件；当前选择和主表视图仅针对打开任务时的当前内容。”范围组内固定显示。建议保留跨插件选择和主表选区的差别，在容易混淆的选项旁说明。[tools/ai_translator/scope_view.py:248](../../src/transbridge/ui/tools/ai_translator/scope_view.py#L248)
- [ ] <a id="a3"></a>**A3 · 低 · ④ · 降级为 Tooltip**　“术语来源（拖拽调整优先级）”。操作教学直接写进分组标题，可只保留“术语来源”，将排序说明挂到列表。[tools/ai_translator/single_task_view.py:266](../../src/transbridge/ui/tools/ai_translator/single_task_view.py#L266)
- [ ] <a id="a4"></a>**A4 · 中 · ③ · 直接删除**　“使用已发布的项目术语和所选译名方案。”工程、状态、术语版本下方另设一行 `QLabel`，没有给出当前使用的任何具体值。[tools/ai_translator/project_terminology_view.py:31](../../src/transbridge/ui/tools/ai_translator/project_terminology_view.py#L31)
- [ ] <a id="a5"></a>**A5 · 中 · ② · 降级为 Tooltip**　普通校对策略下固定显示“校对会在同一阶段纠错、统一术语并优化表达；可调整下方润色强度。”同一选择器已有近义 Tooltip。严格策略可能增加模型调用和耗时，应保留该分支。[控件 · tools/ai_translator/postprocess_view.py:93](../../src/transbridge/ui/tools/ai_translator/postprocess_view.py#L93) · [实际刷新 · tools/ai_translator/view_state.py:133](../../src/transbridge/ui/tools/ai_translator/view_state.py#L133)
- [ ] <a id="a6"></a>**A6 · 低 · ② · 降级为 Tooltip**　正常状态在任务实际使用的方案名后继续解释“任务开始后会固定该修订。”同一标签已经同步设置 Tooltip。保留方案名和预览方案与实际执行方案不一致时的提醒。[文案 · tools/ai_translator/naming_scheme_controller.py:52](../../src/transbridge/ui/tools/ai_translator/naming_scheme_controller.py#L52) · [挂载 · tools/ai_translator/single_task_view.py:255](../../src/transbridge/ui/tools/ai_translator/single_task_view.py#L255)
- [ ] <a id="a7"></a>**A7 · 高 · ③ · 直接删除**　“此处只读查看已记录的动态术语，不会修改或保存术语。”窗口名已是“查看动态术语库”，下方是禁用编辑的表格。这句话仍在表格上方单占一行。[tools/ai_translator/_term_editor_dialog.py:36](../../src/transbridge/ui/tools/ai_translator/_term_editor_dialog.py#L36)
- [ ] <a id="a8"></a>**A8 · 中 · ④ · 降级为 Tooltip**　“在‘采用候选’列勾选采用、取消勾选保留原译文；确认应用前可随时更改。”润色预览表上方的教学段落，可移到列头；现有“全部采用候选”“全部保留原译文”按钮也已说明两种选择。[tools/ai_translator/_polish_preview_dialog.py:76](../../src/transbridge/ui/tools/ai_translator/_polish_preview_dialog.py#L76)
- [ ] <a id="a9"></a>**A9 · 高 · ② · 延后到具体操作弹窗中**　任务历史表顶部固定解释“翻译、校对和混合任务均可按恢复记录继续；保存的候选会重新核验。有检查点的旧任务会先确认当前配置，再接续处理并重新校对。”仅查看历史时也要读这段旧任务续跑教程。[tools/ai_translator/task_history_dialog.py:75](../../src/transbridge/ui/tools/ai_translator/task_history_dialog.py#L75)
- [ ] <a id="a10"></a>**A10 · 中 · ② · 精简为一句话**　结果处理窗口在正常态复述“选择词条后保留当前译文、采纳 AI 结果或恢复覆盖前译文”，随后才交代“处理期间再次修改的词条会保留待处理”。保留后半句和真正的处理异常。[tools/ai_translator/task_merge_dialog.py:133](../../src/transbridge/ui/tools/ai_translator/task_merge_dialog.py#L133)
- [ ] <a id="a11"></a>**A11 · 中 · ④ · 降级为 Tooltip**　日志正文前固定显示“自动刷新 · 上翻阅读时暂停更新正文”。普通阅读时可只显示刷新状态；确有新日志、当前位置被保留时再显示操作提示。[tools/ai_translator/_llm_log_viewer.py:88](../../src/transbridge/ui/tools/ai_translator/_llm_log_viewer.py#L88)
- [ ] <a id="a12"></a>**A12 · 中 · ② · 精简为一句话**　本地模型列表标题下：“模型仅在需要时下载到本机。下载完成后会自动设为当前模型，你也可以在已安装模型间切换。”保留下载会自动切换当前模型的后果即可。[tools/ai_translator/embedding_model_dialog.py:185](../../src/transbridge/ui/tools/ai_translator/embedding_model_dialog.py#L185)
- [ ] <a id="a13"></a>**A13 · 低 · ④ · 降级为 Tooltip**　混合模式规则表标题“动作分配规则（从上到下按优先级匹配）:”把排序教学写进标题，表中另有优先级和移动操作。只处理括注。[tools/ai_translator/_rule_editor_widget.py:105](../../src/transbridge/ui/tools/ai_translator/_rule_editor_widget.py#L105)

## 智能助手、历史搜索与 FOMOD · 7 处

- [ ] <a id="h1"></a>**H1 · 中 · ② · 直接删除**　启动技能按钮前固定写“点击启动后发送；仍遵守当前执行模式和权限确认。”只删常态文案，发送失败后同一标签承载的恢复提示要保留。[tools/smart_assistant/skill_launcher.py:36](../../src/transbridge/ui/tools/smart_assistant/skill_launcher.py#L36)
- [ ] <a id="h2"></a>**H2 · 低 · ② · 降级为 Tooltip**　同窗在实际提交范围后固定加“切换会话会关闭此预览。”可以继续显示范围，把窗口生命周期的说明移出正文。[tools/smart_assistant/skill_launcher.py:77](../../src/transbridge/ui/tools/smart_assistant/skill_launcher.py#L77)
- [ ] <a id="h3"></a>**H3 · 中 · ③ · 精简为一句话**　参考文件窗口在列表上方一次讲解提取文本、排版、每次发送的快照、移除的影响，以及未发送附件退出后不恢复。预览格式可贴近预览区，已发送材料留存和未发送材料不恢复的后果应保留。[tools/smart_assistant/attachment_dialog.py:25](../../src/transbridge/ui/tools/smart_assistant/attachment_dialog.py#L25)
- [ ] <a id="h4"></a>**H4 · 低 · ③ · 直接删除**　历史搜索详情栏标题“来源详情（合并结果仍保留每个真实来源）”。下方列表就列出各个来源。只删括注即可。[tools/history_search/window.py:172](../../src/transbridge/ui/tools/history_search/window.py#L172)
- [ ] <a id="h5"></a>**H5 · 中 · ② · 降级为 Tooltip**　FOMOD 表单就绪后在按钮上方显示“已填写必需信息。下一步检查输入与输出，确认后才会开始构建。”同一字符串已经同步给按钮 Tooltip。只清理就绪分支，缺输入和执行失败提示有用。[tools/fomod/fomod_panel.py:195](../../src/transbridge/ui/tools/fomod/fomod_panel.py#L195)
- [ ] <a id="h6"></a>**H6 · 低 · ③ · 直接删除**　展开“高级过滤规则”后，内层分组标题再写“决定哪些文件包含在输出安装包中”。可去掉这个解释性标题，保留过滤选项和保留、剔除规则冲突时的优先级说明。[tools/fomod/form_view.py:103](../../src/transbridge/ui/tools/fomod/form_view.py#L103)
- [ ] <a id="h7"></a>**H7 · 高 · ③ · 直接删除**　启动技能时，上方只读 `QLabel` 和下方可编辑输入框都填入同一个 `spec.description`。有描述的技能会把**同一段全文连续显示两遍**；没有描述时，上方又回退为“该技能尚未提供说明，请确认适用范围后填写要求。”保留可编辑的本次要求即可。[只读副本 · tools/smart_assistant/skill_launcher.py:22](../../src/transbridge/ui/tools/smart_assistant/skill_launcher.py#L22) · [编辑框 · tools/smart_assistant/skill_launcher.py:34](../../src/transbridge/ui/tools/smart_assistant/skill_launcher.py#L34)

## 项目术语、历史与译名方案 · 21 处

这是命中最集中的模块。多个页面会把同一个工作流状态后面的固定教学尾句一起渲染；保留状态数据、单独清理尾句，比删除整张卡片更准确。

- [ ] <a id="t1"></a>**T1 · 高 · ④ · 直接删除**　项目术语主页面的工作流条在已有生效版本时显示“可以继续提取或导入术语。查看和手动修改请打开‘查看与编辑术语’。”下方就有同名入口。只删正常态按钮教学，保存状态、冲突数和失败信息继续显示。[挂载 · tools/terminology/workflow_bar.py:61](../../src/transbridge/ui/tools/terminology/workflow_bar.py#L61) · [文案 · tools/terminology/workflow_state.py:90](../../src/transbridge/ui/tools/terminology/workflow_state.py#L90)
- [ ] <a id="t2"></a>**T2 · 高 · ④ · 直接删除**　版本页“当前使用”卡又把同一段“查看和手动修改请打开‘查看与编辑术语’”拼进草稿状态行。这是与 T1 分开的第二个可见位置，可以共用一次文案修正。[tools/terminology/object_views.py:345](../../src/transbridge/ui/tools/terminology/object_views.py#L345)
- [ ] <a id="t3"></a>**T3 · 中 · ③ · 精简为一句话**　提取设置用一段文字介绍名称字段、正文抽取、真假冲突、缓存、自动归并、人工处理和应用时机。最值得留在选项旁的是“复用抽取缓存仍会调用模型判断冲突”，它会影响用户的选择。[tools/terminology/extraction_options.py:32](../../src/transbridge/ui/tools/terminology/extraction_options.py#L32)
- [ ] <a id="t4"></a>**T4 · 中 · ④ · 精简为一句话**　提取成功的结果块连续两行写“应用后，后续翻译将采用本次术语结果。”“无差异术语已默认采用；处理冲突后即可应用，也可以丢弃本次结果。”可根据实际待处理数只显示当前需要的动作。[结果块 · tools/terminology/build_view.py:235](../../src/transbridge/ui/tools/terminology/build_view.py#L235) · [正常态文案 · tools/terminology/build_projection.py:50](../../src/transbridge/ui/tools/terminology/build_projection.py#L50)
- [ ] <a id="t5"></a>**T5 · 中 · ② · 精简为一句话**　“处理术语冲突”窗口页首：“选择译名并保存到草稿；返回主界面应用后生效。”保留草稿生效边界即可。[文案 · tools/terminology/object_views.py:55](../../src/transbridge/ui/tools/terminology/object_views.py#L55) · [弹窗挂载 · tools/terminology/task_dialog.py:29](../../src/transbridge/ui/tools/terminology/task_dialog.py#L29)
- [ ] <a id="t6"></a>**T6 · 高 · ③ · 直接删除**　方案映射页灰色页头：“正在查看：方案映射。这里是所选方案的译名；当前生效结果请切换到‘当前生效’。”它先复述当前页名，再介绍另一个入口，下方还紧接真正的映射说明。[tools/terminology/object_views.py:230](../../src/transbridge/ui/tools/terminology/object_views.py#L230)
- [ ] <a id="t7"></a>**T7 · 中 · ③ · 精简为一句话**　映射列表上方解释“外部来源导入的方案独有术语仅在选用此方案时生效。其他映射需匹配已确认的项目基础术语；缺少基础术语时，可前往草稿补充并发布。”保留当前方案的作用范围，需要补基础术语时再指路。同一标签追加的实际诊断应保留。[tools/terminology/source_browser.py:175](../../src/transbridge/ui/tools/terminology/source_browser.py#L175)
- [ ] <a id="t8"></a>**T8 · 高 · ③ · 直接删除**　版本页标题下：“查看已发布内容，或把当前调整发布为新版本。”它概括旁边已经可见的版本内容和发布按钮。[tools/terminology/object_views.py:269](../../src/transbridge/ui/tools/terminology/object_views.py#L269)
- [ ] <a id="t9"></a>**T9 · 低 · ② · 降级为 Tooltip**　“当前使用”卡在实际版本号下面再写“已发布版本用于后续翻译；保存草稿不会使其生效。”可将草稿与生效版本的区别放到草稿或发布控件旁。[tools/terminology/object_views.py:284](../../src/transbridge/ui/tools/terminology/object_views.py#L284)
- [ ] <a id="t10"></a>**T10 · 中 · ② · 延后到具体操作弹窗中**　历史版本卡常驻“恢复历史内容会创建新版本，不会删除中间记录。”恢复确认流程本身已有同类后果说明，浏览历史列表时无需先读。[列表挂载 · tools/terminology/object_views.py:327](../../src/transbridge/ui/tools/terminology/object_views.py#L327) · [恢复确认 · tools/terminology/version_interactions.py:67](../../src/transbridge/ui/tools/terminology/version_interactions.py#L67)
- [ ] <a id="t11"></a>**T11 · 高 · ④ · 直接删除**　同步卡普通态：“请选择备份或双向同步，生成计划后检查全部影响。”正下方就是“备份已发布版本…”和“双向同步…”按钮。只清理空闲默认摘要，目标、远端影响确认和未知结果继续显示。[tools/terminology/sync_view.py:75](../../src/transbridge/ui/tools/terminology/sync_view.py#L75)
- [ ] <a id="t12"></a>**T12 · 高 · ③ · 直接删除**　报告页标题下：“按用途选择文件，系统自动使用对应的数据版本。”没有说明当前会用哪个版本，两种实际导出项已经分行列出。[tools/terminology/reports_view.py:39](../../src/transbridge/ui/tools/terminology/reports_view.py#L39)
- [ ] <a id="t13"></a>**T13 · 低 · ③ · 降级为 Tooltip**　“术语质量报告”导出行副文案：“来源覆盖、不同译法、待复核项和质量诊断”。这是有价值的报告目录，但可以随导出项按需查看。[tools/terminology/reports_view.py:58](../../src/transbridge/ui/tools/terminology/reports_view.py#L58)
- [ ] <a id="t14"></a>**T14 · 低 · ③ · 精简为一句话**　“当前版本更新日志”导出行副文案：“面向发布说明和维护审查，可导出 Markdown 与 Excel”。格式有助于选择，面向什么用途与标题重复。[tools/terminology/reports_view.py:66](../../src/transbridge/ui/tools/terminology/reports_view.py#L66)
- [ ] <a id="t15"></a>**T15 · 低 · ④ · 直接删除**　历史比较完成后，变化数后面固定拼“可搜索并选择查看完整前后内容。”搜索框和明细区已经可见。只删尾句。[tools/terminology/history_view.py:61](../../src/transbridge/ui/tools/terminology/history_view.py#L61)
- [ ] <a id="t16"></a>**T16 · 中 · ④ · 降级为 Tooltip**　冲突队列续接时提示“从上次位置继续 · 完整队列可查看前面的术语”，保存后又写“点击重置可查看完整队列”。后一处还有具体问题：此时按钮标签其实是“完整队列”。保留保存和续接位置的状态即可。[队列状态 · tools/terminology/conflicts_view.py:209](../../src/transbridge/ui/tools/terminology/conflicts_view.py#L209) · [按钮与保存后文案 · tools/terminology/conflict_review_controller.py:116](../../src/transbridge/ui/tools/terminology/conflict_review_controller.py#L116)
- [ ] <a id="t17"></a>**T17 · 中 · ③ · 精简为一句话**　译名方案管理页在搜索框上方用整段文字介绍临时预览、导出、另存翻译版本、继续编辑、AI 翻译、草稿和发布。当前页只需突出“保存草稿后，发布才可预览新修订”。[tools/terminology_profiles/manager_layout.py:55](../../src/transbridge/ui/tools/terminology_profiles/manager_layout.py#L55)
- [ ] <a id="t18"></a>**T18 · 中 · ③ · 精简为一句话**　外部导入预览顶部针对新建方案详细解释完整导入、独立副本、后续更新、基础术语及筛选；合并模式又换成一段新版本说明。建议每种模式只说明实际写入目标和“筛选不改变导入范围”。[新建文案 · tools/terminology_profiles/import_dialog.py:49](../../src/transbridge/ui/tools/terminology_profiles/import_dialog.py#L49) · [合并文案 · tools/terminology_profiles/import_dialog.py:56](../../src/transbridge/ui/tools/terminology_profiles/import_dialog.py#L56)
- [ ] <a id="t19"></a>**T19 · 中 · ② · 精简为一句话**　导入策略选项下：“将导入到上方指定的方案。来源内重复词条，保留时取首条，采用时取末条。下一步预览后确认导入。”中间的重复项规则有用；首尾分别复述目标控件与“继续预览”按钮。[tools/terminology_profiles/import_policy_dialog.py:44](../../src/transbridge/ui/tools/terminology_profiles/import_policy_dialog.py#L44)
- [ ] <a id="t20"></a>**T20 · 低 · ② · 精简为一句话**　方案状态行在“尚未发布”后继续教用户“可先保存草稿，或点击‘发布并预览’查看译名转换效果”；已发布时又提示“下方可预览此方案”。保留发布状态和影响当前版本关联的事实。[tools/terminology_profiles/manager_dialog.py:176](../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py#L176)
- [ ] <a id="t21"></a>**T21 · 低 · ② · 精简为一句话**　提取详情的正常预检成功框显示“将读取当前工程已登记且启用的来源，并包含当前翻译版本尚未写回的调整。”相邻字段已列出来源范围，可只强调“包含尚未写回的调整”。阻断原因和可展开的技术详情有独立用途。[实际挂载 · tools/terminology/build_view.py:201](../../src/transbridge/ui/tools/terminology/build_view.py#L201) · [文案 · tools/terminology/preflight_presentation.py:24](../../src/transbridge/ui/tools/terminology/preflight_presentation.py#L24)

## 汇总清单

- **高 15 处**：S1、S4、W1、P1、C1、O1、A7、A9、H7、T1、T2、T6、T8、T11、T12。
- **中 39 处，低 27 处，总计 81 处。** 模块分布为启动与工程窗口 10、文件翻译 4、工作台 5、ParaTranz 管理 1、设置与编码 10、上传下载等操作 10、AI 翻译 13、助手及其他工具 7、项目术语与译名方案 21。
- **最值得整体检查的模式**是页面自己的折行标签，以及正常状态字符串末尾拼接的按钮教学。`foundation/components/` 提供外观与换行能力；启动页星芒卡有独立样式。删除公共样式会同时影响真实通知、状态和操作卡，无法准确处理上述命中。
- **已核实的排除项**包括主窗口显式隐藏的三张旧操作卡、术语列表中渲染时再次隐藏的说明标签、智能助手空会话引导、`dialogue/` 无选中词条提示，以及更新安装、覆盖、强制上传和丢弃草稿的风险说明。`presentation/` 未发现独立挂载的同类常驻 UI。[隐藏操作卡 · main_window.py:241](../../src/transbridge/ui/main_window.py#L241) · [隐藏术语说明 · tools/terminology/effective_view.py:87](../../src/transbridge/ui/tools/terminology/effective_view.py#L87)

**验证范围**：按当前磁盘版本扫描了 `src/transbridge/ui/` 下 589 个 Python 文件，核对了内嵌样式、gettext 模板、中文资源及跨模块挂载。使用了 `rg --files`、`rg -n`、Python `ast`、`git status --short`，并用仓库 `.venv` 的 Python 以 `-B` 和 Qt `offscreen` 抽查启动卡、打开文件弹窗及引导模式。未逐窗做桌面截图验收；本次没有代码改动，未运行 pytest、Ruff 或格式化。
