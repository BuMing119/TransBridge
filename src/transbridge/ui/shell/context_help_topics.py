# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Structured user-language help topics for the contextual help center."""

from __future__ import annotations

from enum import StrEnum

from transbridge.ui.shell.action_catalog import IntentId


class HelpSection(StrEnum):
    GETTING_STARTED = "快速上手与界面模式"
    PROJECTS_FILES = "工程、文件与版本管理"
    WORKBENCH_TOOLS = "工作台编辑与辅助工具"
    AI_TERMINOLOGY = "AI 翻译与术语体系"
    PARATRANZ = "ParaTranz 协作同步"
    EXPORT_SYSTEM = "导出、打包与系统设置"


def build_default_help_topics(topic_cls: type) -> tuple:
    """Build the curated catalog of help topics in display order."""

    return (
        # 1. 快速上手与界面模式
        topic_cls(
            "quick-start",
            "快速上手",
            "从创建工程到导出译文，了解翻译一个 Mod 的基本步骤。",
            "首次使用 TransBridge，或需要快速回顾标准工作流程时使用。",
            aliases=("新手引导", "入门", "流程", "怎么用"),
            section=HelpSection.GETTING_STARTED,
            entry_hint="开始中心，或顶部菜单「工程」「翻译」「ParaTranz」",
            steps=(
                (
                    "1. 在开始页选择 ESP、ESM 或 ESL 插件。只有其他格式的文件时，先选择「创建空工程」，"
                    "再在创建工程页选择「导入其他格式…」。"
                ),
                (
                    "2. 补齐已有译文（可选）：若已有 EET、xTranslator XML/SST、DSD JSON "
                    "或 ParaTranz JSON 译文，可勾选「同时导入已有译文」，或在建好工程后选择「翻译 → 导入译文…」。"
                ),
                "3. 生成与编辑译文：在工作台直接行内编辑、套用词典，或运行「翻译 → AI 翻译…」批量初译与润色。",
                "4. 统一术语与复核：对较大项目可打开「翻译 → 构建术语库…」校验异译，并筛选「有疑问」词条逐条确认。",
                (
                    "5. 导出或同步：在「翻译 → 导出当前文件…」导出成品插件/译文文件，"
                    "或通过「ParaTranz」菜单上传与下载协作译文。"
                ),
            ),
            notes=(
                "按 Ctrl+S 可将当前工程保存在本机。",
                "如果只是快速处理单个文件，可点击顶栏右上角切换到「简易模式」。",
            ),
            related_topics=("workspace-modes", "local-project", "open-translation-file", "write-back"),
        ),
        topic_cls(
            "workspace-modes",
            "标准模式与简易模式",
            "在多页签的完整翻译工作台与单文件极简操作台之间切换界面形态。",
            "处理完整工程、术语库与多任务时用标准模式；只想快速处理单个文件时用简易模式。",
            aliases=("简易模式", "标准模式", "文件翻译", "界面模式"),
            section=HelpSection.GETTING_STARTED,
            entry_hint="主窗口顶栏右上角「标准模式 / 简易模式」切换器",
            steps=(
                "1. 在顶栏右上角点击「标准模式」或「简易模式」，界面会即时切换，不会丢失当前工程与未保存译文。",
                "2. 简易模式聚焦当前文件：直接呈现导入译文、AI 翻译、ParaTranz 同步和导出文件等常用操作卡片。",
                "3. 同一工程包含多个文件时，可在简易模式顶部的来源切换器中切换当前文件，或展开最近打开的文件。",
            ),
            notes=(
                "两种模式使用同一个工程，在简易模式下做的修改切换到标准模式后同样可见。",
                "术语库构建、完整词条表格筛选、历史还原点管理等高阶功能建议切回标准模式使用。",
            ),
            related_topics=("quick-start", "local-project", "translation-content"),
        ),
        topic_cls(
            "drag-and-drop",
            "拖放文件操作",
            "直接把插件、译文文件或工程包拖入主窗口，由系统识别类型并引导确认操作。",
            "不想逐层打开文件浏览框，手头已有源文件、译文文件或 .transbridge 工程包时使用。",
            aliases=("拖拽", "拖入文件", "Drop"),
            section=HelpSection.GETTING_STARTED,
            entry_hint="将文件直接拖放到 TransBridge 主窗口任意工作区域",
            steps=(
                "1. 将 .esp/.esm/.esl、.eet/.xml/.sst/.json/.strings 或 .transbridge 文件拖入主窗口。",
                "2. 在弹出的确认面板中查看识别到的文件对象与将执行的操作（打开、新建工程、添加内容或导入译文）。",
                "3. 核对目标工程与作用范围后点击确认；若不符合预期，按 Esc 或取消即可安全退出，不会改动现有数据。",
            ),
            notes=(
                "拖放操作在确认前不会直接写入工程或覆盖译文。",
                "若同时拖入插件与外部译文文件，可先确认主来源，再在确认窗口按提示决定导入方式。",
            ),
            related_topics=("open-translation-file", "import-translations", "local-project"),
        ),
        topic_cls(
            "command-palette-shortcuts",
            "命令搜索与快捷键",
            "汇总命令搜索面板（Ctrl+K）与全窗口常用键盘快捷键，减少多层菜单查找。",
            "记住操作名称但一时找不到菜单入口，或希望纯键盘高效操作时使用。",
            aliases=("命令搜索", "快捷键", "Ctrl+K", "F1", "Ctrl+S", "Ctrl+Shift+I"),
            section=HelpSection.GETTING_STARTED,
            entry_hint="任意界面按 Ctrl+K 打开命令搜索；按 F1 打开本帮助窗口",
            steps=(
                "1. 按 Ctrl+K 呼出「查找命令」，支持用中文功能名、格式简称（如 ESP、DSD、快照）或最近工程名搜索。",
                (
                    "2. 常用快捷键：F1 打开功能与术语帮助；Ctrl+S 保存当前工程；"
                    "Ctrl+Shift+I 显示/隐藏智能助手；Ctrl+R 刷新 ParaTranz 项目列表；Ctrl+Q 退出应用。"
                ),
                "3. 在帮助、命令搜索等浮层或弹窗内按 Esc 可直接关闭当前窗口，不会误中止后台任务。",
            ),
            notes=("命令搜索结果会实时展示不可用原因；带有风险的同步或写回操作在执行前仍会弹出二次确认。",),
            related_topics=("quick-start", "smart-assistant", "task"),
        ),
        # 2. 工程、文件与版本管理
        topic_cls(
            "local-project",
            "本地翻译工程",
            "在本机保存同一项翻译工作的来源、翻译版本和历史还原点。",
            "需要继续此前工作、切换翻译版本或保存当前翻译时使用。",
            aliases=("工程", "Project", ".transbridge", "工程包", "导入其他格式", "同时导入已有译文"),
            related_intents=(IntentId.PROJECT_OPEN, IntentId.PROJECT_SAVE),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="开始中心，或顶部菜单「工程 → 新建工程… / 打开工程… / 导入工程包… / 导出工程包…」",
            steps=(
                (
                    "1. 在「工程 → 新建工程…」选择插件。只有其他格式的文件时，选择「创建空工程」，"
                    "再在创建工程页选择「导入其他格式…」。如果只想为插件补充译文，勾选「同时导入已有译文」。"
                ),
                (
                    "2. 备份与分享：通过「工程 → 导出工程包…」生成可跨电脑迁移的 .transbridge 归档包；"
                    "对方可通过「导入工程包…」恢复完整工程。"
                ),
                "3. 属性管理：可在「工程 → 工程属性…」中重命名工程或调整文本编码设置。",
            ),
            notes=(
                (
                    "EET、XML、SST、JSON 和 Strings 等来源缺少完整的插件结构，"
                    "无法查看任务与对话树或直接写回插件。其他功能也可能受格式限制。"
                ),
                "本地建项无需登录。与他人协作时可以再连接 ParaTranz。",
            ),
            related_topics=("paratranz-project", "translation-version", "restore-point", "text-encoding"),
        ),
        topic_cls(
            "plugin",
            "插件",
            "表示真实的 ESP、ESM 或 ESL 来源文件。",
            "要解析游戏插件、开始翻译或把译文写回插件时使用。",
            aliases=("ESP", "ESM", "ESL", "Bethesda 插件"),
            related_intents=(IntentId.PROJECT_CREATE, IntentId.PUBLISH_WRITE),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="新建工程、菜单「工程 → 添加翻译文件…」或「翻译 → 导出当前文件…」",
            steps=(
                "1. 在创建工程或「添加翻译文件…」时选择 .esp、.esm 或 .esl 插件文件。",
                "2. TransBridge 会解析其中的可翻译记录与上下文信息（包含对话、任务、物品、法术等分类）。",
                "3. 翻译完成后，可通过「导出当前文件…」把译文写回新的插件文件，或导出为 DSD JSON / XML 等外部格式。",
            ),
            notes=(
                "解析真实插件后才能使用依赖完整记录结构的对话视图及直接写回插件功能。",
                "若只拿到 XML、EET、SST 或 JSON 译文文件而没有原版插件，仍可作为通用「翻译内容」打开与翻译。",
            ),
            related_topics=("translation-content", "open-translation-file", "dialogue-view", "write-back"),
        ),
        topic_cls(
            "translation-content",
            "翻译内容",
            "表示当前可编辑的词条集合，也可来自 JSON、ESP-ESM Translator XML、ESP-ESM Translator EET、"
            "xTranslator XML 或 xTranslator SST。",
            "来源不是插件、来源类型不确定或多个来源合并时使用这个称呼。",
            aliases=("词条", "XML", "EET", "SST", "DSD", "Strings"),
            related_intents=(IntentId.WORKBENCH_MANAGE,),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="工作台来源切换栏、或「工程 → 添加翻译文件…」",
            steps=(
                "1. 同一个工程可以包含多个文件，例如主插件和补丁。",
                (
                    "2. 支持作为翻译内容打开的格式包括：Bethesda 插件、EET、EET XML、"
                    "xTranslator XML、SST (SSU8/SSU9)、DSD JSON、ParaTranz JSON 及 Strings。"
                ),
                "3. 在工作台顶部切换不同翻译内容后，表格、筛选统计、AI 翻译与导出动作都会以当前内容或所选内容为对象。",
            ),
            notes=(
                (
                    "只有与原始插件结构完整关联的内容，才支持直接写回为 ESP/ESM/ESL；"
                    "纯文本格式来源可导出为对应的 XML/JSON 等格式。"
                ),
            ),
            related_topics=("plugin", "open-translation-file", "import-translations", "write-back"),
        ),
        topic_cls(
            "open-translation-file",
            "打开翻译文件",
            "把插件、XML、EET、SST、DSD JSON 或 ParaTranz JSON 打开为当前工程的新翻译内容。",
            "想在当前工程中再翻译一个文件时使用。",
            aliases=("解析插件", "打开文件", "添加新插件", "添加翻译文件"),
            related_intents=(IntentId.WORKBENCH_CONTENT_PREPARE,),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="顶部菜单「工程 → 添加翻译文件…」",
            steps=(
                "1. 在已打开的工程中点击「工程 → 添加翻译文件…」。",
                "2. 选择待翻译的源文件（通常可保留「自动识别文件内容」，也可手动指定具体格式）。",
                "3. 有旧译文时，可勾选「同时导入已有译文」并选择译文文件。确认后会将新文件加入当前工程。",
            ),
            notes=(
                (
                    "「添加翻译文件」会新增一份翻译内容；若只想把外部译文写入当前正在编辑的内容，"
                    "请改用「导入译文」；若原版 Mod 升级了版本，请改用「更新源文件」。"
                ),
            ),
            related_topics=("import-translations", "source-update", "translation-content", "drag-and-drop"),
        ),
        topic_cls(
            "import-translations",
            "导入译文",
            "从 EET、xTranslator XML/SST、DSD JSON、ParaTranz JSON 或 Strings 文件读取译文并填充到当前翻译内容。",
            "当前工程里已有源文件词条，想把外部已翻好的译文迁移或补全进来时使用。",
            aliases=("导入已有译文", "迁移源", "沿用译文", "词条迁移"),
            related_intents=(IntentId.SOURCE_MIGRATE,),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="顶部菜单「翻译 → 导入译文…」，或简易模式「沿用已有译文」卡片",
            steps=(
                "1. 先确保工作台当前选中了目标翻译内容。",
                "2. 选择「翻译 → 导入译文…」，挑选提供译文的外部文件。",
                "3. 选择导入策略（仅填充未翻译词条，或覆盖已有译文），预览匹配结果后确认应用。",
            ),
            notes=(
                "导入译文不会新增来源文件，也不会改变当前源文件的词条结构。",
                "若你的目标不是补译文，而是替换成新版 Mod 的原文，请使用「更新源文件」。",
            ),
            related_topics=("open-translation-file", "source-update", "dictionary"),
        ),
        topic_cls(
            "source-update",
            "更新源文件",
            "当原版 Mod 发布新版本后，用新版源文件替换当前翻译内容的来源，并按匹配规则沿用已有译文。",
            "原作者更新了插件或本地化文件，需要把旧版已完成的译文平滑迁移到新版词条时使用。",
            aliases=("源文件更新", "Mod 升级", "版本迁移"),
            related_intents=(IntentId.PROJECT_SOURCE_UPDATE,),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="顶部菜单「工程 → 更新源文件…」",
            steps=(
                "1. 在菜单选择「工程 → 更新源文件…」，挑选新版源文件。",
                "2. 系统自动比对新旧词条，并在预览窗口中列出沿用、新增、变动和移除的词条情况。",
                "3. 确认应用后，旧译文会保留到匹配的新词条中，新增或变更词条可继续翻译。",
            ),
            notes=(
                "更新前建议先在「历史还原…」中创建一个还原点，以便需要时随时回退对比。",
                "与「添加翻译文件」不同，更新源文件会就地更新当前内容，而不是额外加一份文件。",
            ),
            related_topics=("restore-point", "open-translation-file", "import-translations"),
        ),
        topic_cls(
            "translation-version",
            "翻译版本",
            "表示同一本地翻译工程内可以切换并继续编辑的一份译文状态。",
            "需要保留不同译法、复制当前工作或切换编辑状态时使用。",
            aliases=("版本", "Variant", "分支"),
            related_intents=(IntentId.PROJECT_VARIANT_CREATE, IntentId.PROJECT_VARIANT_COPY),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="顶部菜单「工程 → 管理翻译版本…」或工程栏版本切换器",
            steps=(
                "1. 打开「工程 → 管理翻译版本…」，可新建空白版本、复制当前版本，或切换当前活动版本。",
                "2. 常见用途：保留一版「人工精校版」与一版「AI 实验版」，或为不同命名风格分别维护译文。",
                "3. 切换版本后，工作台显示的全部词条译文与状态会随之切换为该版本内容。",
            ),
            notes=("「翻译版本」是可长期编辑的并行译文线；「历史还原点」则是某一时刻的只读留档，两者用途不同。",),
            related_topics=("restore-point", "local-project", "terminology-profiles"),
        ),
        topic_cls(
            "restore-point",
            "历史还原点",
            "表示某个翻译版本可恢复的只读历史状态，不是可直接编辑的翻译版本。",
            "需要在修改前留档，或从过去状态恢复时使用。",
            aliases=("快照", "Snapshot", "回滚", "还原"),
            related_intents=(IntentId.PROJECT_SNAPSHOT_SAVE, IntentId.PROJECT_SNAPSHOT_LOAD),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="顶部菜单「工程 → 历史还原…」或工程栏还原点按钮",
            steps=(
                "1. 在执行大批量导入、AI 覆盖、ParaTranz 合并或更新源文件前，先创建一个历史还原点并填写备注。",
                "2. 需要回退时，打开「历史还原…」选中对应还原点并载入，即可把当前版本恢复到当时的译文状态。",
                "3. 不再需要的旧还原点可在同一管理窗口中删除以节省空间。",
            ),
            notes=("载入还原点会覆写当前活动版本的译文状态，操作前若当前已有未留档改动，可先再存一个新还原点。",),
            related_topics=("translation-version", "source-update", "paratranz-sync"),
        ),
        topic_cls(
            "text-encoding",
            "文本编码",
            "控制解析与导出插件或文本文件时使用的字符编码（如 UTF-8、GBK、Windows-1252 等）。",
            "打开旧版 Mod 出现乱码，或需要为特定游戏/语言指定默认读写编码时使用。",
            aliases=("编码", "乱码", "UTF-8", "GBK", "CP1252"),
            related_intents=(IntentId.PROJECT_TEXT_ENCODING,),
            section=HelpSection.PROJECTS_FILES,
            entry_hint="「工程 → 工程属性… → 文本编码」或「设置 → 通用设置… → 文本编码」",
            steps=(
                "1. 全局默认编码：在「设置 → 通用设置… → 文本编码」中配置新建工程时的默认源编码与目标编码。",
                (
                    "2. 单工程编码：如果某个已有工程读取或写回出现字符异常，"
                    "可在「工程 → 工程属性…」中单独调整该工程的文本编码。"
                ),
                "3. 修改编码后，如有需要请重新核对受影响词条或重新导出检查成品。",
            ),
            notes=("Skyrim SE / 现代插件普遍使用 UTF-8，老旧 LE 插件或部分日韩/西欧插件可能需要对应区域编码。",),
            related_topics=("local-project", "plugin", "general-settings"),
        ),
        # 3. 工作台编辑与辅助工具
        topic_cls(
            "workbench-review",
            "词条编辑、状态与复核",
            "在工作台表格中筛选原文/译文、行内编辑并维护「未翻译 / 有疑问 / 已翻译」状态与标签。",
            "人工翻译、检查 AI 译文、集中处理标记为有疑问的词条时使用。",
            aliases=("工作台", "筛选", "有疑问词条", "标签", "状态"),
            related_intents=(IntentId.TRANSLATION_REVIEW,),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint="标准模式「工作台」页签：筛选栏、词条表格与右键菜单",
            steps=(
                "1. 筛选定位：使用筛选栏按原文、译文、翻译状态（未翻译 / 有疑问 / 已翻译）及自定义标签快速过滤词条。",
                (
                    "2. 行内编辑与标记：在表格中双击或按编辑键修改译文；"
                    "通过状态列或右键菜单切换词条状态、增删标签或取消翻译。"
                ),
                "3. 快速复核：当引导提示或统计区出现待复核词条时，可一键筛选「有疑问」词条集中核对。",
            ),
            notes=("当界面提示有疑问词条时，建议在导出最终插件或上传 ParaTranz 前逐一核对并改为已翻译。",),
            related_topics=("dialogue-view", "dictionary", "history-search", "write-back"),
        ),
        topic_cls(
            "dialogue-view",
            "对话视图",
            "按游戏任务（Quest）与对话上下文顺序阅读和编辑插件里的角色台词，避免孤立词条失真。",
            "翻译带有 NPC 对话、分支选项与任务文本的 ESP/ESM/ESL 插件时使用。",
            aliases=("对话", "Quest", "任务对话", "台词"),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint="在打开了插件来源的工作台词条中打开对话上下文编辑器",
            steps=(
                "1. 确保当前工程打开的是包含对话/任务记录的真实插件（ESP/ESM/ESL）。",
                "2. 在工作台中进入对话词条的上下文视图，按任务或对话分支顺序查看前置台词与回应。",
                "3. 在上下文视图中直接修改译文或选中片段查询词典，结果会同步回到当前工程。",
            ),
            notes=(("纯 XML/JSON/SST 等非插件来源缺少完整的插件记录关联，无法构建完整的任务对话树。"),),
            related_topics=("plugin", "workbench-review", "dictionary"),
        ),
        topic_cls(
            "dictionary",
            "翻译词典",
            "本地双语词典，支持查词、存入当前文件、批量存入历史译文和补全空白译文。",
            "需要在多个 Mod 之间复用固定译法、查某条常见词缀或批量填充空白词条时使用。",
            aliases=("词典查询", "存入词典", "批量存入词典", "批量转换词典", "套用词典", "词库"),
            related_intents=(
                IntentId.TRANSLATION_DICTIONARY,
                IntentId.TRANSLATION_DICTIONARY_SAVE,
                IntentId.TRANSLATION_DICTIONARY_SAVE_BATCH,
                IntentId.TRANSLATION_DICTIONARY_APPLY,
            ),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint=(
                "顶部菜单「翻译 → 词典与历史搜索… / 存入词典 / 套用词典」、工作台右键「查询词典…」与「设置 → 翻译词典」"
            ),
            steps=(
                (
                    "1. 查词：通过「翻译 → 词典与历史搜索…」或在工作台表格/对话编辑器右键「查询词典…」，"
                    "在「当前词典」页检索个人库与已导入主库并按库过滤或复制译文。"
                ),
                (
                    "2. 选择「翻译 → 存入词典 → 存入当前文件」，把当前已翻译、已检查或已审校的词条存入个人库"
                    "（不会收录「有疑问」词条，也可在通用设置中开启保存工程时自动存入）。"
                ),
                (
                    "3. 无需打开工程即可选择「翻译 → 存入词典 → 批量存入词典…」。"
                    "将 XML、SST、EET 等译文文件与对应的原文插件配对，确认后存入个人库并逐项核对结果。"
                    "默认保留个人库已有译文。"
                ),
                (
                    "4. 点击「翻译 → 套用词典」或打开新文件自动套用时，仅填补未翻译空白词条。"
                    "精确记录匹配会标记为「已翻译」，仅原文相同回退匹配会标记为「有疑问」。"
                ),
            ),
            notes=(
                (
                    "「套用词典」只填补未翻译的空白词条，不会覆盖已有译文；在工程中修改并保存已翻译词条"
                    "可更新个人库，取消翻译或降级不会删除已有词条。"
                ),
                "词典侧重整句/整词条复用；专有名词的严格规范与异译校验请使用「项目术语库」。",
            ),
            related_topics=("project-terminology", "history-search", "import-translations"),
        ),
        topic_cls(
            "history-search",
            "搜索历史翻译与术语",
            "在统一搜索窗口的「全部历史与术语」标签页跨工程检索本机历史翻译记录与术语条目。",
            "遇到熟悉的原文或不确定之前怎么翻时，跨本地工程查找参考译文与异译来源。",
            aliases=("搜索译文", "翻译历史", "查找术语", "历史记录"),
            related_intents=(IntentId.TRANSLATION_HISTORY_SEARCH, IntentId.TRANSLATION_DICTIONARY),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint="顶部菜单「翻译 → 词典与历史搜索… → 全部历史与术语」，或命令搜索「搜索历史翻译与术语…」",
            steps=(
                "1. 打开「翻译 → 词典与历史搜索…」，切换到「全部历史与术语」标签页（按需延迟检查索引）。",
                "2. 输入原文或译文关键词进行检索，可按工程或来源筛选查看上下文与译文。",
                "3. 参考或复制历史译文到当前工作台，保持系列 Mod 翻译口吻一致。",
            ),
            notes=("检索范围基于本机已保存和已索引的本地工程数据，不需要连接网络。",),
            related_topics=("dictionary", "project-terminology", "local-project"),
        ),
        topic_cls(
            "open-in-codex",
            "在 Codex 中打开",
            "用 Codex 桌面端的对话操作当前 TransBridge 窗口。",
            "需要用自然语言新建或打开工程、切换翻译版本、筛选词条或运行翻译任务时使用。",
            aliases=("Open in Codex", "TransBridge 工作台"),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint="Windows 开始页的「打开已有工程…」旁，或工作台当前文件栏的「AI 翻译」旁",
            steps=(
                "1. 点击「在 Codex 中打开」。尚未打开工程时也可以从开始页连接。",
                "2. 在「TransBridge 工作台」的新对话中核对预填消息并发送，等待 Codex 说明当前窗口的状态。",
                "3. 告诉 Codex 要操作的工程、翻译版本和文件。需要先检查差异时，请明确要求只预览。",
            ),
            notes=(
                "无需先打开智能助手或配置内置模型。批量 AI 翻译仍使用 TransBridge 的当前服务设置。",
                "首次连接后，可直接在 Codex 的「TransBridge 工作台」项目中新建对话。TransBridge 未运行时可自动启动。",
                "多个对话可连接同一窗口，共享视图、各自管理任务。切换目标后请重新核对文件和选区。",
                "再次点击按钮只会替换该窗口上一次通过按钮建立的连接。关闭窗口会断开该窗口的所有连接。",
            ),
            related_topics=("local-project", "ai-translation"),
        ),
        topic_cls(
            "smart-assistant",
            "智能助手",
            "内置的对话式 AI 翻译助手，可在确认与变更预览下协助查词、批量改写、翻译或调用工作台能力。",
            "希望用自然语言下达复杂筛选、批量译文检查、词典/术语查询或小范围修改指令时使用。",
            aliases=("助手", "聊天", "Copilot", "Ctrl+Shift+I"),
            related_intents=(IntentId.VIEW_SMART_ASSISTANT,),
            section=HelpSection.WORKBENCH_TOOLS,
            entry_hint="顶部菜单「视图 → 智能助手」或快捷键 Ctrl+Shift+I",
            steps=(
                "1. 按 Ctrl+Shift+I 唤出智能助手面板，直接用自然语言说明需求（例如分析异译、试译指定范围词条等）。",
                "2. 涉及修改工程数据或执行批量操作时，助手会展示变更预览或请求确认后再执行。",
                "3. 若对某轮修改不满意，可在对应对话轮次使用撤销能力恢复，并随时关闭面板。",
            ),
            notes=(
                "智能助手依赖可用的 AI 服务配置；请先在「设置 → AI 服务与 API…」中填写并验证至少一个模型配置。",
                "大批量整文件翻译建议使用专门的「AI 翻译…」任务窗口，便于断点恢复、并发控制与报告留档。",
            ),
            related_topics=("ai-translation", "command-palette-shortcuts", "general-settings"),
        ),
        # 4. AI 翻译与术语体系
        topic_cls(
            "ai-translation",
            "AI 自动翻译",
            "选择翻译内容和处理范围，批量翻译、润色或校对。",
            "已经选好要处理的翻译内容，并希望批量生成或润色译文时使用；长期服务配置在高级设置中修改。",
            aliases=("大模型", "LLM", "润色", "AI 翻译", "校对"),
            related_intents=(IntentId.TRANSLATION_AI,),
            section=HelpSection.AI_TERMINOLOGY,
            entry_hint="顶部菜单「翻译 → AI 翻译…」，或工作台/简易模式中的「AI 翻译」按钮",
            steps=(
                (
                    "1. 打开「AI 翻译…」，勾选本次要处理的一个或多个翻译内容，"
                    "并选择要处理的词条，例如只翻译空白词条，或润色已有译文。"
                ),
                "2. 选择翻译方式，核对模型、处理范围及是否覆盖已有译文后启动。",
                "3. 任务将在后台独立运行，可在任务活动中心或进度窗观察进度；支持随时停止并保留已完成的结果。",
            ),
            notes=(
                "支持断点续传与历史结果合入，中断后可在任务恢复记录中继续或只合入已完成部分。",
                "在「设置 → AI 服务与 API…」选择供应商和默认模型。"
                "选择 Codex (ChatGPT) 时使用本机 ChatGPT 登录，无需翻译 API Key。",
            ),
            related_topics=("task", "project-terminology", "embedding-search", "general-settings"),
        ),
        topic_cls(
            "project-terminology",
            "项目术语库与异译检查",
            "围绕当前工程提取、校验、修订并发布统一的项目术语表，防止同一专有名词前后译法不一致。",
            "翻译中大型 Mod 或需要多人/AI 严格保持专有名词一致时使用。",
            aliases=("术语工作台", "构建术语库", "检查异译", "术语报告", "术语历史"),
            related_intents=(IntentId.TERMINOLOGY_WORKBENCH,),
            section=HelpSection.AI_TERMINOLOGY,
            entry_hint="顶部菜单「翻译 → 构建术语库…」",
            steps=(
                "1. 打开「翻译 → 构建术语库…」，从当前工程来源或外部词库提取并构建候选术语。",
                "2. 在工作台页面检查同名异译冲突（同一原文出现多个不同译名）、审阅修订草稿并决定采纳译法。",
                "3. 确认后发布生效术语版本，后续 AI 翻译与工作台校验会自动遵循该术语库。",
            ),
            notes=("构建与修订术语库会保留版本历史与变更报告，支持查看历次术语改动。",),
            related_topics=("terminology-profiles", "terminology-alignment", "ai-translation", "dictionary"),
        ),
        topic_cls(
            "terminology-profiles",
            "译名方案与多方案对比",
            "允许为同一工程维护多套不同的术语译名方案（如音译版、意译版），并支持实时预览与多方案分目录导出。",
            "需要同时照顾不同玩家群体偏好的译名习惯（例如官方译名与民间常用译名）时使用。",
            aliases=("术语方案", "译名方案", "多方案导出", "方案对比"),
            section=HelpSection.AI_TERMINOLOGY,
            entry_hint="工作台「译名方案」栏，或导出窗口中的方案选择项",
            steps=(
                "1. 在工作台译名方案栏打开管理窗口，基于当前工程创建、复制或编辑不同的译名方案映射。",
                "2. 在工作台下拉切换要预览的译名方案，可即时查看不同方案下词条译名的替换效果与差异对比。",
                (
                    "3. 在「导出当前文件…」或「批量导出文件…」中勾选多个方案与输出目录，"
                    "即可一次生成按方案分目录的多个成品。"
                ),
            ),
            notes=("切换译名方案不会修改原来的译文。",),
            related_topics=("project-terminology", "write-back", "translation-version"),
        ),
        topic_cls(
            "terminology-alignment",
            "AI 术语定位与定位缓存",
            "由 AI 判断术语在长句中的精确对应位置，并把定位结果缓存到当前翻译版本以减少重复请求。",
            "开启基于术语的智能替换或译名方案对齐，并希望控制自动调用行为或清理旧判断缓存时使用。",
            aliases=("AI 术语位置判断", "定位缓存", "术语对齐"),
            related_intents=(
                IntentId.SETTINGS_TERMINOLOGY_ALIGNMENT,
                IntentId.SETTINGS_ALIGNMENT_CACHE_CLEAR,
            ),
            section=HelpSection.AI_TERMINOLOGY,
            entry_hint="顶部菜单「设置 → AI 术语定位偏好…」或命令搜索「清除当前版本定位缓存」",
            steps=(
                "1. 在「设置 → AI 术语定位偏好…」中设置是否在需要对齐时自动启用 AI 位置判断，以及是否先弹出询问。",
                "2. 已判定的位置信息会随当前翻译版本缓存，重复应用译名方案时无需反复消耗模型额度。",
                "3. 若大幅修改了术语库或怀疑旧对齐缓存过期，可通过命令搜索执行「清除当前版本定位缓存」。",
            ),
            notes=("清除定位缓存只会重置位置判断记录，不会修改已经写好的译文，也不会影响其他翻译版本。",),
            related_topics=("terminology-profiles", "project-terminology", "ai-translation"),
        ),
        topic_cls(
            "embedding-search",
            "Embedding 与语义检索",
            "使用本地或远程向量模型对词条与术语进行语义相似度检索，为 AI 翻译和术语匹配提供参考候选。",
            "希望在词形不完全一致时依然能命中相关术语或相似历史译法时使用。",
            aliases=("向量检索", "语义匹配", "本地模型", "Embedding"),
            section=HelpSection.AI_TERMINOLOGY,
            entry_hint="顶部菜单「设置 → 通用设置… → Embedding 与语义检索」",
            steps=(
                "1. 打开「设置 → 通用设置… → Embedding 与语义检索」。",
                "2. 选择使用托管的本地向量模型（可按需下载）或配置兼容的远程 Embedding 服务。",
                "3. 配置完成后，AI 翻译与相关术语检索会自动结合语义相似度补充候选参考。",
            ),
            notes=("首次使用本地模型时需要下载模型权重；若网络受限或希望轻量运行，也可关闭或切换为纯词法检索。",),
            related_topics=("ai-translation", "project-terminology", "general-settings"),
        ),
        # 5. ParaTranz 协作同步
        topic_cls(
            "paratranz-project",
            "ParaTranz 云端项目",
            "表示 ParaTranz 服务中的远端协作项目，不等同于本地翻译工程。",
            "准备上传、下载或与团队同步译文时使用。",
            aliases=("云端项目", "ParaTranz", "账号", "Token"),
            related_intents=(IntentId.SYNC_UPLOAD, IntentId.SYNC_DOWNLOAD),
            section=HelpSection.PARATRANZ,
            entry_hint="左侧导航栏「ParaTranz」页、右上角账号入口，或菜单「ParaTranz」",
            steps=(
                "1. 在「设置 → 通用设置… → ParaTranz」填入 API Token 并保存，顶栏账号区会显示当前在线身份。",
                (
                    "2. 在「ParaTranz」页面浏览或刷新（Ctrl+R）你的云端项目列表，"
                    "也可通过「ParaTranz → 账户信息… / 私信…」查看账号与消息。"
                ),
                "3. 将本地翻译工程绑定到对应的 ParaTranz 项目（或在同步窗口选定目标项目），即可开始协同工作。",
            ),
            notes=("本地翻译工程存放在本机磁盘，ParaTranz 项目存放在云端服务器；删除本地工程不会删除云端项目。",),
            related_topics=("paratranz-sync", "local-project", "general-settings"),
        ),
        topic_cls(
            "paratranz-sync",
            "ParaTranz 同步",
            "在本地翻译内容与 ParaTranz 云端项目之间上传或下载译文。",
            "需要与其他译者同步进度时使用。提交前请核对目标项目和将要覆盖的内容。",
            aliases=("上传", "下载", "合并", "下载并合并", "分类上传"),
            related_intents=(IntentId.SYNC_UPLOAD, IntentId.SYNC_DOWNLOAD),
            section=HelpSection.PARATRANZ,
            entry_hint="顶部菜单「ParaTranz → 上传… / 下载并合并…」，或工作台同步卡片",
            steps=(
                (
                    "1. 上传：选择「ParaTranz → 上传…」，预览待创建/更新的文件、"
                    "分类上传策略以及与云端已有译文的差异后提交。"
                ),
                (
                    "2. 下载与合并：选择「ParaTranz → 下载并合并…」，拉取云端最新译文"
                    "并在审阅窗口核对冲突与覆盖规则后再合并到本地。"
                ),
                "3. 若当前账号对云端项目仅拥有普通成员权限，系统会按实际权限安全调整可用的同步与填空策略。",
            ),
            notes=("执行覆盖性合并或上传前，建议先确认预览摘要中的新增、更新与冲突条目数，必要时先创建历史还原点。",),
            related_topics=("paratranz-project", "restore-point", "task"),
        ),
        # 6. 导出、打包与系统设置
        topic_cls(
            "write-back",
            "导出文件",
            "把当前译文发布到受支持的插件或输出文件。",
            "从工作台的“导出文件”打开独立窗口，选择格式与保存位置后直接导出；有问题时显示原因。",
            aliases=("发布", "导出译文", "写回文件", "批量导出", "DSD JSON", "ParaTranz JSON"),
            related_intents=(IntentId.PUBLISH_WRITE, IntentId.PUBLISH_WRITE_BATCH),
            section=HelpSection.EXPORT_SYSTEM,
            entry_hint="顶部菜单「翻译 → 导出当前文件… / 批量导出文件…」",
            steps=(
                (
                    "1. 单文件导出：点击「翻译 → 导出当前文件…」，选择目标格式"
                    "（插件、EET、XML、SST、DSD JSON、ParaTranz JSON 等）与输出路径。"
                ),
                (
                    "2. 批量或分方案导出：点击「批量导出文件…」可一次导出工程内多个来源；"
                    "若设置了多个译名方案，可勾选方案分别输出到子目录。"
                ),
                "3. 点击「导出」后会自动检查文件和编码。目标已存在时，请核对文件名再决定是否替换。",
            ),
            notes=(
                "如果原文件为非插件格式（如 XML/JSON），只能导出为支持的译文交换格式，无法凭空生成缺失结构的游戏插件。",
            ),
            related_topics=("plugin", "terminology-profiles", "fomod", "text-encoding"),
        ),
        topic_cls(
            "fomod",
            "FOMOD 安装包翻译",
            "处理 FOMOD 安装器文本并生成可发布的安装包产物。",
            "来源包含 FOMOD 配置，且需要检查归档与发布计划时使用。",
            aliases=("安装器", "安装包", "ModuleConfig", "压缩包"),
            related_intents=(IntentId.PUBLISH_FOMOD,),
            section=HelpSection.EXPORT_SYSTEM,
            entry_hint="顶部菜单「翻译 → 翻译 FOMOD 安装包…」",
            steps=(
                "1. 通过「翻译 → 翻译 FOMOD 安装包…」打开 FOMOD 工具面板。",
                "2. 载入包含 fomod/ModuleConfig.xml 的安装器文件或 Mod 压缩包，预览提取出的选项名称与说明文本。",
                (
                    "3. 流水线会自动优先对齐旧版归档译文，并用本地翻译词典（个人库优先于当前启用的主库）的"
                    "精确记录匹配填充，未匹配项可交由 AI 翻译后打包导出。"
                ),
            ),
            notes=(
                (
                    "FOMOD 仅自动采用词典中的「精确记录匹配」（同一插件定位且原文一致），"
                    "不会使用跨插件纯文本回退自动覆盖。"
                ),
                (
                    "若同时翻译 Mod 本体插件与 FOMOD 安装器，可先翻译插件并存入个人库或当前启用的主库，"
                    "再打包 FOMOD 以直接复用。"
                ),
            ),
            related_topics=("write-back", "dictionary", "project-terminology"),
        ),
        topic_cls(
            "task",
            "任务",
            "翻译、同步和导出可以在后台进行。打开任务中心查看进度和结果。",
            "运行 AI 翻译、同步、写回或 FOMOD，并需要查看进度、日志或结果时使用。",
            aliases=("运行", "后台任务", "任务中心", "任务活动", "取消任务"),
            related_intents=(IntentId.TASK_OPEN_ACTIVITY,),
            section=HelpSection.EXPORT_SYSTEM,
            entry_hint="顶部菜单「视图 → 任务与结果…」",
            steps=(
                "1. 打开「视图 → 任务与结果…」，找到要查看的任务。",
                "2. 选择任务，查看处理进度、结果或未完成的原因。",
                "3. 需要中止时，选择该任务提供的停止或取消操作。",
            ),
            notes=("在任务中心窗口按 Esc 只会关闭窗口，不会意外停止正在执行的后台任务。",),
            related_topics=("ai-translation", "paratranz-sync", "write-back"),
        ),
        topic_cls(
            "general-settings",
            "通用设置与数据存放位置",
            "集中管理界面外观与主题、AI 服务与 API、Embedding、ParaTranz、术语库、翻译词典及工程存储路径。",
            "首次配置 API 密钥、管理翻译词典主库、调整术语与 AI 默认参数或迁移本地数据目录时使用。",
            aliases=(
                "设置",
                "主题",
                "深色模式",
                "浅色模式",
                "API",
                "术语库",
                "翻译词典",
                "主库",
                "数据目录",
                "存储位置",
            ),
            related_intents=(IntentId.SETTINGS_APPEARANCE, IntentId.SETTINGS_SERVICES, IntentId.SETTINGS_DICTIONARY),
            section=HelpSection.EXPORT_SYSTEM,
            entry_hint="顶部菜单「设置 → 通用设置…」，或「设置 → 翻译词典 → 翻译词典设置…」",
            steps=(
                "1. 在「外观」分栏切换浅色/深色主题并实时预览效果。",
                "2. 在「AI 服务」「Embedding 与语义检索」「ParaTranz」中分别配置模型接口、向量检索与协作 Token。",
                (
                    "3. 在「术语库」配置专有名词来源优先级，在「翻译词典」管理自动存入/套用开关"
                    "及主库的导入、启停与删除。"
                ),
                (
                    "4. 如需把本地工程数据库和缓存迁移到其他磁盘，可在「数据存放位置」分栏发起安全迁移"
                    "（需先保存未决修改且无运行中任务）。"
                ),
            ),
            notes=("迁移数据存放位置时，主窗口会校验当前工程保存状态与后台任务，确认无冲突后再重启完成迁移。",),
            related_topics=("dictionary", "ai-translation", "embedding-search", "paratranz-project", "text-encoding"),
        ),
        topic_cls(
            "software-update",
            "软件检查更新",
            "检查 GitHub 官方发布的 TransBridge 新版本，查看更新日志并支持安装包自动下载与校验安装。",
            "想确认当前是否为最新版，或从官方发布页更新到新版本时使用。",
            aliases=("检查更新", "新版本", "升级", "更新日志"),
            related_intents=(IntentId.HELP_CHECK_UPDATE,),
            section=HelpSection.EXPORT_SYSTEM,
            entry_hint="左侧导航栏「检查更新」、顶部菜单「帮助 → 检查更新」，或「关于 TransBridge」弹窗",
            steps=(
                "1. 安装版启动后会静默检查一次是否有新版本，有更新时在导航栏提示，也可随时手动点击「检查更新」。",
                (
                    "2. 发现新版本后可查看发布说明；点击「更新并重启」会下载安装包并校验 SHA-256 摘要，"
                    "随后自动保存并启动安装程序。"
                ),
                "3. 若当前从源码运行，更新窗口会提示前往 GitHub 发布页面手动获取安装包。",
            ),
            notes=("自动安装要求关闭同版本的其他 TransBridge 主窗口；若安装中断，下次启动会提示上次未完成的原因。",),
            related_topics=("general-settings", "command-palette-shortcuts"),
        ),
    )


__all__ = ["HelpSection", "build_default_help_topics"]
