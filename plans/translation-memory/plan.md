# translation-memory（通用翻译记忆/词典系统）

**对应需求**: [翻译词典 UX 模式重构需求](../../docs/requirements/dictionary-ux-overhaul.md) · [FR15.1](../../docs/requirements.md#fr151-翻译词典) · [FR15.4](../../docs/requirements.md#fr154-esp-词条迁移与翻译记忆套用) · [FR16.5](../../docs/requirements.md#fr165-词典套用与存词典agent-工具注册补全) · [FR29](../../docs/requirements.md#fr29历史翻译与术语统一搜索)
**架构决策**: [ADR-014](../../docs/adr/014-fomod-translation-memory.md) · [ADR-038](../../docs/adr/038-rebuildable-history-search-projection.md)
**技术模块**: application + translation_memory + fomod + smart_assistant + ui
**业务域**: 翻译基础设施
**状态**：S11–13 已实现（2026-11-26）；**S14–18 词典 UX 模式重构已实现（2026-12-07，5/5 完成）**，交付与验证记录见[词典 UX 模式重构](../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)。S11–13 验证范围见[词典库](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-26-001-dictionary-libraries.md)及[只读查询窗口](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-26-002-read-only-lookup.md)的交付记录。 2026-11-27 补充[保存入库与套用条件](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-27-003-save-and-apply.md)与[词典设置](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-27-004-dictionary-settings.md)。

## 词典 UX 模式重构计划（S14–S18，已实现）

### 目标与非目标

- **目标**：打通词典“套用赋阶段（路线 A）→ 有疑问复核/导出 → 排除有疑问入库 → 外部导入管理具名主库 → 设置清晰拆分 → 统一双视图查词与 FOMOD 对齐”的完整用户闭环。
- **非目标**：不恢复 `.tbdict`；不增加词典行内编辑或逆向删库；自动套用与自动入库不改弹窗；不在搜索窗口直接写回工程；不重写外部术语表读取引擎。

### 当前实现事实与关键约束

1. **`StagePolicy` 耦合风险（高优先级陷阱）**：`src/transbridge/application/io/stage_policy.py` 第 98 行目前写为 `_PUBLISH_TRANSLATION = _TM_WRITABLE`。S14 收紧 `_TM_WRITABLE` 排除 `Stage.QUESTIONABLE (2)` 时，**必须显式拆分两者**，保持 `_PUBLISH_TRANSLATION` 包含 `Stage.QUESTIONABLE`，否则文本回退命中（`stage=2`）在导出插件/EET/XML/SST 时会静默退回英文原文。
2. **SQLite Schema v4 与废除旧库**：当前软件处于测试开发阶段，用户明确不兼容旧库。S14 将 `libraries.sqlite3` 升级至 Schema v4（`library_records` 新增 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`），打开 Schema v1–v3 旧库直接报错拒绝，不做自动迁移。
3. **文件规模门禁（`AGENTS.md`）**：
   - `src/transbridge/ui/workbench/step2.py` 当前已超过 700 行（866 行），禁止继续向其堆砌逻辑；S17 仅允许通过极窄回调向 `build_entry_menu` 传入词典查词动作。
   - `src/transbridge/ui/tools/history_search/window.py` 当前 443 行；S17 应通过独立容器/词典浏览视图模块组合实现双视图窗口，避免单文件突破 500 行，且不得在窗口构造或 UI 线程同步调用 `index.status()` 打开 SQLite。
4. **单语插件导入与事务原子性**：`prepare_open_file` 解析单个 `.esp/.esm/.esl`（含伴随 Strings）时文本进入 `original`、`translation` 为空；外部导入插件进入具名主库**必须成对提供原文基准插件与配对译文来源**。向已有主库追加时必须在同一 `BEGIN IMMEDIATE` 事务内校验目标主库存在（防止解析期间被删后重建）；`prepare_translation_import` 需打通取消令牌透传。
5. **正式桌面 FOMOD 入口路径**：桌面主链路经 `OperationPlanFacade` → `src/transbridge/ui/operations/production.py`（`_fomod_engine_factory`）构建 `FomodPipeline`，而非仅经 `FomodPanel._PipelineWorker`。S18 须从正式工厂和备用路径同时传入实际 `translation_memory_root` 与分区语言，并严格遵循仅精确记录匹配自动套用（纯文本不自动覆盖）的 FR23.3/ADR-014 修订规则。
6. **帮助文案与独立验收边界**：`src/transbridge/ui/shell/context_help_topics.py` 的文案更新按各自功能拆归 S14/S16/S17/S18 分别同步，避免 S18 耦合 S16 与 S17 的验收。
7. **跨入口状态同步与测试更新**：`DictionarySettingsMenu` 与新设「翻译词典」页共享应用内变更广播；S14 须同步更新 S11–13 遗留的“stage=0 保留 / 失败静默”契约测试。

### Story 拆分与交付顺序

```text
[S14 套用分级阶段、入库门槛(Schema v4)、自动日志与手动弹窗]
                │
                ▼
[S15 具名主库原子删改、所属库查询与双语/配对导入用例]
       ┌────────┼────────┐
       ▼        ▼        ▼
[S16 通用设置拆分与主库 UI]  [S17 统一双视图搜索窗口与右键查词]  [S18 FOMOD 正式入口对齐 SQLite 精确匹配]
```

> S14 与 S15 为核心基础设施与契约基础；S15 完成后，S16、S17、S18 各自包含自身对应的帮助文案片段同步，相互独立、可按任意顺序独立验收。

---

### Story 14：套用分级阶段、入库门槛收紧（Schema v4）与手动弹窗反馈

- **状态**: 已实现（1/1） · [详细指南](stories/story-14-apply-stages-write-gate-feedback.md)
- **对应需求**: D-1、D-2、D-3 · **依赖**: 无

**验收标准**:
- [x] `StagePolicy._TM_WRITABLE` 改为 `{TRANSLATED, CHECKED, REVIEWED}`（排除 `QUESTIONABLE`），`StagePolicy._PUBLISH_TRANSLATION` 保持包含 `QUESTIONABLE`；`StagePolicy.allows_tm_write` 对 `stage=2` 返回 `False`。
- [x] `DictionaryLibrary` 升级至 Schema v4（`library_records` 新增 `entry_stage INTEGER NOT NULL CHECK (entry_stage IN (1, 3, 5))`）；废除并拒绝读取 Schema v1–v3 旧库。
- [x] `prepare_library_application`、`apply_open_file_dictionary`、`_apply_initial_dictionary` 与助手 `apply_dictionary` 统一实现：`via == "key"` 设为 `Stage.TRANSLATED (1)`，`via == "text"` 设为 `Stage.QUESTIONABLE (2)`；非 `stage=0` 或非空译文继续跳过。
- [x] `apply_open_file_dictionary` 与 `_apply_initial_dictionary` 两条自动套用路径保持界面静默，并向应用日志记录来源与 `applied / key_hits / text_hits / misses` 统计。
- [x] `DictionaryLibrary.save` / `save_revision`、`TranslationMemoryManager.save_from_collection`、`SavedDictionarySource`、`save_dictionary` 均跳过 `stage=2`；工程改译保存更新个人库，清空（取消翻译）或降级（标为有疑问）保存不删除个人库原有记录。
- [x] `DictionaryCommands`（菜单「存入词典 / 套用词典」）成功与失败均通过 `QMessageBox` 弹窗提示（含写入条数或填入/精确/文本/未命中统计与警告）；取消或主窗关闭时不弹窗。
- [x] 同步 `context_help_topics.py` 中 `dictionary` 词条关于套用阶段、入库范围与手动反馈的说明，并更新相关契约、应用、助手与 UI 回归测试。

**主要文件落点**: `src/transbridge/application/io/stage_policy.py`、`src/transbridge/translation_memory/library.py`、`src/transbridge/translation_memory/library_matching.py`、`src/transbridge/application/projects/dictionary_apply.py`、`src/transbridge/application/io/open_translation_file.py`、`src/transbridge/application/projects/provisioning_sources.py`、`src/transbridge/ui/shell/dictionary_commands.py`、`src/transbridge/smart_assistant/tools/tool_migrator.py`、`src/transbridge/smart_assistant/prompts.py`、`src/transbridge/ui/shell/context_help_topics.py`

**实现步骤**:
1. 拆分 `StagePolicy` 写入与发布集合，升级 `DictionaryLibrary` 至 Schema v4（记录 `entry_stage`、拒绝 v1–v3）；
2. 调整 `prepare_library_application`、`apply_open_file_dictionary` 与 `_apply_initial_dictionary` 为按 `via` 分级赋 `stage`（`1`/`2`）并输出结构化命中日志；
3. 改造 `DictionaryCommands` 结果/错误槽在主线程弹出成功/失败 `QMessageBox`（保留关闭/取消保护）；
4. 同步助手描述、帮助词条 `dictionary` 段落与相关单元测试。

---

### Story 15：具名主库原子删改、所属库浏览契约与外部文件导入用例

- **状态**: 已实现（1/1） · [详细指南](stories/story-15-main-library-storage-and-import.md)
- **对应需求**: D-2、D-4、D-5 · **依赖**: S14

**验收标准**:
- [x] `DictionaryLibrary` 新增结构化读取与原子管理能力：`library_entries()`（返回 `(original, translation, library_name, source_mod)`，明确区分 `""` 个人库与具名主库）、`list_main_summaries()`（各具名主库名、条数与激活状态）、`delete_main(name)`（删除指定主库及其记录，若该库处于激活状态则同时清除激活标记）；`save()` 新增严格模式参数（如 `require_main: bool = False`），在**同一 `BEGIN IMMEDIATE` 写事务内校验目标主库存在**后再追加，防止解析期间主库被删时重建该主库。
- [x] 新增应用层主库外部导入用例（`src/transbridge/application/projects/dictionary_main_import.py`）：支持新建主库或追加到已有主库；原生双语单文件（EET / EET XML / xTranslator XML / SST / ParaTranz JSON）直接读取对照译文，游戏插件（`.esp/.esm/.esl`）必须成对提供原文基准插件与配对译文来源（单选插件缺少配对来源时明确提示补齐并阻断）；遵循分区语言/编码，只写入 stage 1/3/5 有效译文，无有效译文则阻断不建空库。
- [x] 打通 `prepare_open_file` → `prepare_translation_import` 及下游配对读取/匹配函数的 `cancellation` 取消透传链路。
- [x] 主库变更（新建/追加/切换/删除）具备统一的应用内变更广播机制（供设置页、设置菜单与搜索窗口订阅）。
- [x] 覆盖单文件导入、真实双语插件配对导入、独立单语插件拦截、解析期间删库导致追加失败、配对解析中途取消、主库删除与 `library_entries` 所属库区分的单元测试通过。

**主要文件落点**: `src/transbridge/translation_memory/library.py`、`src/transbridge/application/io/open_translation_file.py`、`src/transbridge/application/io/translation_import.py`、`src/transbridge/application/io/migration_import.py`、`src/transbridge/application/io/xml_translation_import.py`、`src/transbridge/application/io/legacy_migration.py`、`src/transbridge/application/projects/dictionary_main_import.py`（计划新增）、`src/transbridge/ui/shell/dictionary_events.py`（计划新增）

**实现步骤**:
1. 在 `DictionaryLibrary` 增加 `delete_main`、`list_main_summaries`、`library_entries` 与 `save(require_main=...)` 事务内存在性校验；
2. 打通 `prepare_translation_import` 及其内部 XML/SST/JSON/Strings 路径的 `cancellation` 透传；
3. 实现外部文件导入应用用例（显式区分单文件双语与配对插件模式，不挂载当前工程方案投影）；
4. 增加进程内词典变更广播。

---

### Story 16：通用设置拆分（「术语库」+「翻译词典」页）与主库管理界面

- **状态**: 已实现（1/1） · [详细指南](stories/story-16-settings-dictionary-page-and-main-ui.md)
- **对应需求**: D-4 · **依赖**: S15

**验收标准**:
- [x] `SettingsSection` 与 `SECTION_LABELS` 中将 `SettingsSection.TERMINOLOGY` 显示名由「术语与词典」改为「术语库」；新增 `SettingsSection.DICTIONARY`（「翻译词典」），放在「术语库」之后（兼容旧别名 `"dictionary"`）。
- [x] 新增 `DictionarySettingsPage`（独立模块 `src/transbridge/ui/settings/dictionary_page.py`）：只读显示当前游戏/源语言/目标语言分区；提供「保存工程时自动存入个人库」「打开文件或新建工程时自动套用词典」复选框；提供具名主库列表（含条数与当前激活标记）、切换激活 / 取消激活、新建或追加导入外部文件弹窗、删除主库（含二次确认）。
- [x] 主库导入弹窗支持选择「新建主库（输入名称）」或「追加到现有主库」、主文件浏览；当主文件为插件（`.esp/.esm/.esl`）时**强制要求**勾选并填写配对译文来源与格式（否则提示补齐并禁用提交），原生双语单文件无需强制配对；后台 `ApiWorker` 执行解析与入库，支持取消且不阻塞设置对话框。
- [x] 通用设置与菜单栏「设置 → 翻译词典」（`DictionarySettingsMenu`）状态双向同步；菜单新增「打开翻译词典设置…」快捷跳转动作（打开 `SettingsDialog("dictionary")`）；同步更新 `context_help_topics.py` 中 `general-settings` 词条描述。

**主要文件落点**: `src/transbridge/ui/settings/sections.py`、`src/transbridge/ui/settings/center_layout.py`、`src/transbridge/ui/settings_dialog.py`、`src/transbridge/ui/settings/dictionary_page.py`（计划新增）、`src/transbridge/ui/settings/dictionary_import_dialog.py`（计划新增）、`src/transbridge/ui/shell/dictionary_settings.py`、`src/transbridge/ui/shell/tool_windows.py`、`src/transbridge/ui/shell/context_help_topics.py`

**实现步骤**:
1. 调整 `sections.py` 与 `center_layout.py` 导航与别名；
2. 构建 `DictionaryImportDialog`（含插件强制配对校验与取消控制）与 `DictionarySettingsPage`；
3. 接入 `SettingsDialog.apply_draft` / 即时主库后台动作与 `DictionarySettingsMenu` 同步，同步 `general-settings` 帮助词条。

---

### Story 17：统一只读搜索窗口（当前词典 + 全部历史与术语）与工作台入口

- **状态**: 已实现（1/1） · [详细指南](stories/story-17-unified-search-window.md)
- **对应需求**: D-5 · **依赖**: S15

**验收标准**:
- [x] 合并 `DictionaryLookupDialog` 与 `HistorySearchWindow` 为同一窗口，顶部提供「当前词典」与「全部历史与术语」视图切换；保留多窗口独立实例与 Windows 任务栏独立按钮能力。
- [x] 「当前词典」视图直读 `DictionaryLibrary.library_entries()`，显示「原文 / 译文 / 所属库（个人库或主库名）/ 来源文件」四列，提供按所属库筛选下拉、不区分大小写字面匹配与高亮、长句换行、双击/按钮复制译文；保存词典、切换项目语言或变更主库时自动刷新。
- [x] 全异步懒加载：窗口 `__init__` 与切页槽**不在 UI 线程同步调用 `index.status()`**；仅当从历史入口打开或首次切到「全部历史与术语」视图时，在后台线程池异步探测 `index.status()` 再决定直接查询或触发 `refresh_index()`；历史 SQLite 读库阻塞期间窗口仍可切回「当前词典」或安全关闭。FR29 既有行为完整保留。
- [x] 「翻译」菜单合并为单一统一搜索入口（命令搜索同时保留「词典查询」「搜索历史翻译与术语」别名）；主工作台词条表格右键菜单（`build_entry_menu`）与对话编辑器右键菜单均提供「查询词典…」，打开统一窗口的「当前词典」视图并预填检索词；同步更新 `context_help_topics.py` 中 `dictionary`（检索入口部分）与 `history-search` 词条。

**主要文件落点**: `src/transbridge/ui/tools/dictionary_results.py`、`src/transbridge/ui/tools/dictionary_lookup.py`、`src/transbridge/ui/tools/history_search/window.py`（及拆出的视图模块）、`src/transbridge/ui/shell/tool_windows.py`、`src/transbridge/ui/shell/menu_builder.py`、`src/transbridge/ui/shell/action_catalog.py`、`src/transbridge/ui/shell/intent_composition.py`、`src/transbridge/ui/workbench/entry_menu.py`、`src/transbridge/ui/workbench/step2.py`、`src/transbridge/ui/shell/context_help_topics.py`

**实现步骤**:
1. 升级 `DictionaryResultsTable` 支持 4 列（含「所属库」）及复制选中译文；
2. 将 `DictionaryLookupDialog` 抽离为可复用的 `CurrentDictionaryView` 部件；
3. 改造统一搜索窗口承载「当前词典 | 全部历史与术语」双视图，并在线程池实现后台 `index.status()` 探测与懒刷新；
4. 收敛菜单、同步 `history-search` 帮助词条并在 `build_entry_menu` + `step2.py` 接入主表格右键查词。

---

### Story 18：FOMOD 流水线对齐 Schema v4 SQLite 词典精确匹配

- **状态**: 已实现（1/1） · [详细指南](stories/story-18-fomod-sqlite-dictionary-alignment.md)
- **对应需求**: D-6、FR15.4.3、FR23.3、ADR-014 · **依赖**: S15

**验收标准**:
- [x] 新增只读适配层 `LibraryTranslationMemoryService`（将目标分区的 Schema v4 SQLite `DictionaryLibrary` 个人库 + 当前激活主库适配为 `FomodCandidatePlanner` 查询接口）：仅返回**同记录定位（`locator`）且原文一致的精确匹配候选**（`TmMatchStatus.EXACT`，附带 `entry_stage ∈ {1, 3, 5}` 与 `dictionary:personal` / `dictionary:main:<name>` provenance）；**跨记录/跨插件纯文本命中与原文变化记录不自动套用**；个人库优先于激活主库（默认 `PREFER_PROJECT`），保留显式冲突检查边界；遇到 Schema v1–v3 旧库明确失败。
- [x] **正式桌面 FOMOD 入口**（`ui/operations/production.py` 的 `build_operation_plan_facade` → `_fomod_engine_factory`）与备用 `FomodPanel._PipelineWorker` 均向 `FomodPipeline` 注入实际配置的词典根目录（`runtime.settings["translation_memory_root"]` / `context.dictionary_base_dir`，缺省回退 `default_library_dir()`）与源/目标语言分区；显式注入 `tm_manager` 的旧调用与测试路径保持不变。
- [x] 覆盖非默认 `translation_memory_root` + `ai_enabled=False` 下正式工厂端到端命中精确记录、拒绝跨插件纯文本自动覆盖、拒绝 Schema v1–v3 旧库、个人库优先于主库以及旧 `tm_manager` 注入回归。
- [x] 仅更新 `context_help_topics.py` 中 `fomod` 词条关于精确词典复用的描述（使 S18 独立于 S16/S17 验收）。

**主要文件落点**: `src/transbridge/translation_memory/library_tm_adapter.py`（计划新增）、`src/transbridge/fomod/pipeline.py`、`src/transbridge/ui/operations/production.py`、`src/transbridge/ui/tools/fomod/fomod_panel.py`、`src/transbridge/ui/shell/context_help_topics.py`

**实现步骤**:
1. 实现 `LibraryTranslationMemoryService` 只读精确匹配适配器（严格拒绝纯文本自动套用与 v1–v3 旧库）；
2. 在 `FomodPipeline`、`ui/operations/production.py`（`_fomod_engine_factory`）及 `FomodPanel` 中注入实际配置的 `translation_memory_root` 与语言分区；
3. 同步 `fomod` 帮助词条并运行 FOMOD 端到端与回归验证。

---

### 风险与回退方案

- **S14 阶段语义变更风险**：`StagePolicy` 是全局策略单点，若 `_PUBLISH_TRANSLATION` 遗漏 `QUESTIONABLE` 将影响所有格式写回。缓解：第一步先写 `test_stage_policy.py` 锁定 `Stage.QUESTIONABLE` 对 `TM_WRITE` 为 `False`、对 `PUBLISH` 为 `True`；回退仅需还原 `stage_policy.py` 与 `dictionary_apply.py`。
- **S16 主库外部导入复杂度**：部分游戏插件为无内置译文的英文原版或编码特殊。缓解：导入用例复用 `prepare_open_file` + `prepare_translation_import` 经过验证的编解码与配对路径，零译文即拦截报错；若个别冷门格式解析失败，单独报错不影响已有个人库与主库。
- **S17 统一搜索窗口初始化耗时**：历史索引在大型工作区首次刷新较慢。缓解：通过懒刷新隔离「当前词典」与「全部历史与术语」，默认开窗即秒查 `libraries.sqlite3`，不触发 `history.sqlite3` 重建。

---

## 当前交付计划（已完成基线：S11–S13）

对应 [FR15.1](../../docs/requirements.md)。以下 Story 11 至 13 接替早期桌面词典方案，01 至 10 为历史实施记录。

S11、S12 已接入工程的实际译名方案。保存整句时使用默认译名，套用时转换到目标正文方案。见[实现、回归及性能实测](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-28-006-dictionary-default-terminology.md)。

- **S11 SQLite 保存。** 在 `translation_memory/` 实现按游戏和语言分区的个人与具名主库、活动主库持久化、事务化增量保存。验证修订重存、不同来源同文异译、取消与语言隔离。工程保存时按上次成功入库的版本读取当前来源，首次全读，后续只读变更词条。见[实现与 10 万条实测](../../docs/changelogs/translation-memory/story-11-to-13/2026-11-28-005-incremental-dictionary-save.md)。
- **S12 套用与共享入口。** 统一桌面、助手和插件打开时的来源识别、个人库及当前主库候选排序、阶段限制和修订校验。验证补丁覆盖、文本兜底、库间优先级及稳定性。历史搜索通过只读接口读取 SQLite 中各分区的全部库。
- **S13 独立词典查询窗口。** 翻译菜单及编辑器选区共用只读查询窗口。后台读取当前游戏及语言分区的个人库和所有具名主库，按双语文本检索；表格呈现来源文件、命中高亮和自动换行。验证无来源、请求取消和语言分区切换场景。

**旧格式退役**：`.tbdict` 文件留在原位置，应用移除读取、导入和迁移路径。回归覆盖旧文件原样保留、套用和查询跳过旧记录、历史搜索排除旧缓存记录，以及 FOMOD 显式候选边界。

## 历史 Story

### Story 01: 词典数据模型与持久化存储

**验收标准**:
- [ ] 定义 `DictionaryEntry`（权威对象）：translation/original/source/imported_at/updated_at/tags，不含 hit_count
- [ ] 定义 `Dictionary`（一本词典）：scope（project/global）、scope_id、entries（权威对象表）、key_index、text_index（命中计数 hits 落在索引值）
- [ ] 定义 `TranslationMemoryManager`：管理多本词典、按 `(scope, scope_id)` 定位、`add()`/`save()`/`load()`/`merge()`
- [ ] 原文键规范化复用 `_normalize_text`（统一换行 + 去首尾空白，不剥离游戏标记）
- [ ] JSON 持久化往返无损（含中文文本，`ensure_ascii=False`，顶层 schema_version，原子写）

> 详细实现指南见 `plans/translation-memory/stories/story-01-data-model.md`

### Story 02: 查询与逐级兜底

**验收标准**:
- [ ] `query(complete_key, original, context) -> QueryResult`，键索引优先（命中即停），文本索引兜底
- [ ] 逐级兜底：当前 project 词典 → global 词典
- [ ] 键命中返回原文一致性判定：EXACT（原文一致）/ STALE（原文已变，需复核）
- [ ] 文本命中收集候选后按 scope 优先级（project 优先于 global）仲裁
- [ ] 命中计数落在索引值上，键/文本两条路径独立计数

> 详细实现指南见 `plans/translation-memory/stories/story-02-query-fallback.md`

### Story 03: 存为词典（从集合落地）

**验收标准**:
- [ ] 提供「将 `TranslationEntryCollection` 的已翻译条目写入指定词典」接口
- [ ] 支持全量（整个集合）与选中子集两种粒度
- [ ] 写入时同时登记键索引（complete_key=entry.id）与文本索引（规范化原文=entry.original），指向同一权威对象
- [ ] 写入时允许指定目标词典（scope/scope_id）与词典标签
- [ ] 跳过空译文条目与 stage==9/-1（锁定/隐藏）条目；复用现有集合遍历（`for e in collection`）

> 详细实现指南见 `plans/translation-memory/stories/story-03-save-from-collection.md`

### Story 04: 套用到集合与统计

**验收标准**:
- [ ] `apply_to_collection(collection, context) -> ApplyResult`，遍历集合按词典补空译文
- [ ] 键索引优先匹配（entry.id），键未命中再走文本索引（entry.original）
- [ ] 仅填补空译文（overwrite 默认 False）；排除 stage==9/-1；命中回填对应索引 hits
- [ ] 套用结果统计（键命中数/文本命中数/未命中数/实际填充数）+ needs_review（键命中但 STALE 的条目）

> 详细实现指南见 `plans/translation-memory/stories/story-04-query-apply.md`

### Story 05: GUI 集成

**验收标准**:
- [ ] 主窗口「小工具」菜单提供「翻译词典」入口，打开词典管理面板
- [ ] 词典管理面板：查看各词典、键索引/文本索引条目、按词典/词典标签筛选、查看来源与命中计数、存为词典按钮
- [ ] 存为词典对话框：选择 scope/scope_id、粒度（整个集合/选中条目）、词典标签

> 详细实现指南见 `plans/translation-memory/stories/story-05-gui.md`

## 架构依赖

- 引用 ADR：`docs/adr/014-fomod-translation-memory.md`（决策 1 键+文本分层、决策 2 精确匹配、决策 3 独立 `translation_memory/` 包、决策 3.1 两档 scope + 单表权威对象 + 双索引 + 逐级兜底 + EXACT/STALE；**更新节 2026-08-14 词典粒度重构**）
- 依赖的技术决策：精确匹配规范化复用 `converter/translation_entry.py::_normalize_text`（本地浅封装，暂不上移）
- 依赖的接口契约：`TranslationEntryCollection`（复用 `__iter__`/`get`/`to_dict`，不修改）；持久化复用 `persistence/_utils.py::atomic_write_json`/`validate_name`

## 风险与回退方案

- **原文含游戏标记导致命中率下降**：本次按 ADR-014 采用精确匹配；若后续命中率不足，可升级为 D3（忽略换行+颜色、保留占位符）作为文本索引匹配模式选项，向后兼容
- **词典文件随累积变大**：本次按 scope 分文件（project/global 各自 `.json`），复用原子写；规模超阈值后再评估 SQLite 迁移（存储层已抽象为 manager 接口，可无痛替换）
- **词典标签不参与匹配**：若后续需要「按词典标签过滤匹配范围」，可在 `query` 增加标签过滤参数，当前明确仅管理/筛选

---

## 词典粒度重构（FR15.1.6）— 追加 Story

> 本段为 2026-08-14 追加：替换上述 Story 01-05 所实现的词典数据模型（见 ADR-014 更新节）。Story 06-10 为重构成套交付，编码时按序推进。

### Story 06: 数据模型重构（一文件一 mod）

**验收标准**:
- [ ] `Dictionary` 字段重构为 `{ mod_file_id, scope(单值 project|global), entries, key_index, text_index }`，移除 `scope_id`
- [ ] `DictionaryEntry` 字段重构为 `{ translation, original, source_mod, form_id_with_plugin, imported_at, updated_at, tags }`，移除 `source`（被 `source_mod` 取代）
- [ ] 词条主键 `entry_id = sha1(mod_file_id | 原文)`，不含 scope，验证跨 scope 切换不换 ID
- [ ] 文件后缀 `.tbdict`（内容仍为 JSON，`schema_version` 保留），`to_dict`/`from_dict` 适配新字段
- [ ] scope 单值校验（project/global），保留 `VALID_SCOPES`

**详细文档**: `plans/translation-memory/stories/story-06-model-refactor.md`

### Story 07: 定位/命名/加载重构

**验收标准**:
- [ ] manager 定位键从 `(scope, scope_id)` → `mod_file_id`（`_key`/`_dict`/`dictionaries` 全链路）
- [ ] 文件命名从 `{scope}__{scope_id}.json` → `{mod_file_id}.tbdict`
- [ ] `load()` 扫描 `*.tbdict`，以 `mod_file_id` 唯一索引；同名文件重复 → 硬校验抛错（不静默覆盖）
- [ ] `save_from_collection` 从打开文件路径推断 `source_mod`，并持久化 `form_id_with_plugin`
- [ ] 旧 `*.json` 词典文件弃置（不加载、不迁移）

**详细文档**: `plans/translation-memory/stories/story-07-locate-load-refactor.md`

### Story 08: 多词典组合查询与冲突仲裁（性能重点）

**验收标准**:
- [ ] `query` 改为多词典全查兜底：同名 mod 词典（最优先）→ 其余 project → 其余 global
- [ ] 键索引命中即停仅限「同名 mod 词典」内；跨词典文本命中收集候选后仲裁
- [ ] `QueryResult.conflicts` 真正填充（译文 + 来源词典 + 胜者），不再空转
- [ ] 仲裁规则：同名 mod > project > global；同级内命中计数高的优先（可配置）
- [ ] **性能约束**：全查兜底必须避免每次 query 线性扫全部词典——采用「按 mod_file_id 索引 + 惰性加载 + 命中即短路同名 mod」策略，全局词典文本索引预建合并索引或分级缓存；大词典（万级词条）查询耗时需在验收测试中量化
- [ ] `_normalize_cache` 加锁/按词典隔离，避免多词典并发串味

**详细文档**: `plans/translation-memory/stories/story-08-multi-dict-query.md`

### Story 09: scope 修改 + 分享/导入

**验收标准**:
- [ ] 提供 GUI 入口修改词典 scope（global ↔ project 切换），单值覆盖
- [ ] 「导入词典」：选 `.tbdict` 复制进 `data/translation_memory/`，同名提示覆盖/跳过
- [ ] 「导出」：选目标位置复制出去；「打开词典目录」：定位到词典目录
- [ ] 导入时校验 `.tbdict` 后缀与内容格式，损坏文件报告明确错误

**详细文档**: `plans/translation-memory/stories/story-09-scope-share.md`

### Story 10: GUI 面板改造 + 冲突可视化仲裁界面

**验收标准**:
- [ ] 词典面板适配 mod 粒度：词典列表按 mod_file_id 展示、显示 scope 标签
- [ ] 套用词典时激活集规则（同名 mod → project → global）默认自动，无需手动勾选
- [ ] 冲突仲裁对话框：列出命中冲突的词条（原文 + 多个候选译文 + 来源词典），用户逐条采纳/拒绝
- [ ] 存词典对话框改为「从打开文件路径推断 mod 名」，支持用户确认/修改 mod 名

**详细文档**: `plans/translation-memory/stories/story-10-gui-arbitration.md`

## 架构依赖（重构追加部分）

- 引用 ADR：`docs/adr/014-fomod-translation-memory.md` 更新节（2026-08-14：一文件一 mod、`.tbdict`、主键 sha1(mod名|原文)、更新语义、全查兜底、冲突仲裁、分享导入、旧数据弃置）
- 依赖的接口契约：`TranslationEntry.form_id_with_plugin`（`converter/translation_entry.py`，已存在持久化字段，供词典持久化复用）

## 风险与回退方案（重构追加部分）

- **多词典全查性能**：Story 08 重点——若全查兜底性能不达标，回退为「同名 mod 优先 + global 文本预建合并索引」，或引入按活跃度分级缓存；必须在 QA 阶段量化万级词典查询耗时
- **旧数据弃置不可逆**：本次明确不迁移旧 `*.json`；若后续发现需要旧数据，需从源 collection 重新「存为词典」重建（源数据仍在，非永久丢失）
- **冲突仲裁交互复杂度**：全查兜底下冲突概率上升，若逐条仲裁体验过重，可退化为「默认采纳最高优先级译文 + 冲突仅报告不逐条选」

## 综合整改状态增量（2026-08-18）

- `partially-verified`：保留 S01～S10 历史交付；locale、Stage、provenance、来源变化和 FOMOD 冲突策略尚未通过本轮验收。
- `blocked_by`：`translation-io-kernel-v2` S02/S05、`fomod-pipeline-v2` S03、`release-hardening-v2` S02。
- `superseded_by`：只按文本/旧 key 直接套用正式集合的边界由 EntryKey/ExternalEntryRef、CandidateSet 和显式仲裁取代。
