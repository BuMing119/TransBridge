# Story 18：FOMOD 流水线对齐 Schema v4 SQLite 词典精确匹配

- **所属 Plan**: [translation-memory 计划](../plan.md#story-18fomod-流水线对齐-schema-v4-sqlite-词典精确匹配)
- **状态**: 已实现（2026-12-07） · [交付记录](../../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)
- **对应需求**: [D-6](../../../docs/requirements/dictionary-ux-overhaul.md#d-6fomod-流水线对齐-sqlite-词典库与帮助文案同步)、[FR15.4.3](../../../docs/requirements.md#fr154-esp-词条迁移与翻译记忆套用)、[FR23.3](../../../docs/requirements.md#fr23-fomod)、[ADR-014](../../../docs/adr/014-fomod-translation-memory.md)

## 目标与原始验收标准

将正式桌面 FOMOD 入口及备用流水线接入配置目录的 Schema v4 SQLite 词典库，严格执行“仅同记录定位且原文一致的精确匹配自动套用，跨插件纯文本命中不自动覆盖”的 FR23.3 / ADR-014 修订合同，并独立同步 FOMOD 帮助词条：
- [x] 新增只读适配层 `LibraryTranslationMemoryService`（将目标分区的 Schema v4 SQLite `DictionaryLibrary` 个人库 + 当前激活主库适配为 `FomodCandidatePlanner` 查询接口）：仅返回**同记录定位（`locator`）且原文一致的精确匹配候选**（`TmMatchStatus.EXACT`，附带 `entry_stage ∈ {1, 3, 5}` 与 `dictionary:personal` / `dictionary:main:<name>` provenance）；**跨记录/跨插件纯文本命中与原文变化记录不自动套用**；个人库优先于激活主库（默认 `PREFER_PROJECT`），保留显式冲突检查边界；遇到 Schema v1–v3 旧库明确失败。
- [x] **正式桌面 FOMOD 入口**（`ui/operations/production.py` 的 `build_operation_plan_facade` → `_fomod_engine_factory`）与备用 `FomodPanel._PipelineWorker` 均向 `FomodPipeline` 注入实际配置的词典根目录（`runtime.settings["translation_memory_root"]` / `context.dictionary_base_dir`，缺省回退 `default_library_dir()`）与源/目标语言分区；显式注入 `tm_manager` 的旧调用与测试路径保持不变。
- [x] 覆盖非默认 `translation_memory_root` + `ai_enabled=False` 下正式工厂端到端命中精确记录、拒绝跨插件纯文本自动覆盖、拒绝 Schema v1–v3 旧库、个人库优先于主库以及旧 `tm_manager` 注入回归。
- [x] 仅更新 `context_help_topics.py` 中 `fomod` 词条关于精确词典复用的描述（使 S18 独立于 S16/S17 验收）。

## 前置依赖与受影响调用方

- **前置依赖**：[Story 15](story-15-main-library-storage-and-import.md)（底层依托 S14 的 Schema v4 `entry_stage ∈ {1, 3, 5}` 约束与拒绝 v1–v3 旧库逻辑）。
- **受影响调用方**：
  - `src/transbridge/ui/operations/production.py`（**正式桌面 FOMOD 工厂路径**：`build_operation_plan_facade` → `submit_fomod` → `_fomod_engine_factory`）
  - `src/transbridge/fomod/pipeline.py`（`FomodPipeline.__init__` / `_translate_plugins`）
  - `src/transbridge/ui/tools/fomod/fomod_panel.py`（备用路径 `_PipelineWorker.run` 与传入 `OperationPlanFacade` 之前的上下文一致）
  - `src/transbridge/application/fomod/candidate_planner.py`（保持其现有消费接口不变）
  - `src/transbridge/ui/shell/context_help_topics.py`（仅 `fomod` 词条）

## 数据流与正式入口接线

```text
正式桌面入口:
  build_operation_plan_facade(runtime, runtime_context)
    │ 读取 runtime.settings.get("translation_memory_root") (缺省 default_library_dir())
    │ 经 _fomod_engine_factory(rules, dictionary_base_dir=..., source_language=...)
    ▼
  FomodPipeline(rules=..., llm_config=..., dictionary_base_dir=..., source_language=...)
    │
    ├─ tm_manager is not None ──► 沿用显式注入的内存 TranslationMemoryQueryService(tm_manager)
    │
    └─ tm_manager is None     ──► 构造分区 DictionaryLibrary(base_dir=dictionary_base_dir, source_locale=..., target_locale=...)
                                    ▼
                          LibraryTranslationMemoryService(library)
                            • 读取 Schema v4 SQLite（遇到 v1-v3 抛出 DictionaryLibraryError 阻断）
                            • 只按 locate_entry + 原文一致精确匹配 (EXACT)，绝不走 text_index 纯文本匹配
                            • 个人库 SCOPE_PROJECT / 激活主库 SCOPE_GLOBAL
                            • 默认 PREFER_PROJECT（同级相同译文或个人优先选定；主库/个人冲突可追踪 provenance）
                                    ▼
                          FomodCandidatePlanner.plan(..., tm_policy=self._tm_policy)
                            • 命中精确词典 -> dict_applied += 1 + Provenance("fomod", "translation-memory", "dictionary:...")
                            • 跨插件纯文本 / 原文变化 -> unresolved -> 交由 AI 翻译或保留 stage=0
```

> 关键设计说明：
> 1. **为什么不能跳过 `production.py` 只改 `FomodPanel`**：`FomodPanel` 在桌面主窗口下通过 `self._operation_plan_facade`（由 `ui/operations/production.py::build_operation_plan_facade` 创建）提交任务；`_PipelineWorker` 仅在未传入 `operation_plan_facade` 时启用。因此 `production.py` 是正式 FOMOD 生产链路的必经点。
> 2. **为什么不直接把 SQLite 塞进 `TranslationMemoryQueryService`**：FOMOD 归档内部插件的 `source_namespace` 由归档相对路径哈希生成（`_plugin_namespace(rel)`），与工程保存时的插件哈希不同，走 `TranslationMemoryQueryService` 的 `source_exact` 检查会把所有记录全跳空。使用专用 `LibraryTranslationMemoryService` 直接按 `LibraryRecord` 的 `(locator, original)` 精确匹配（同 FormID + 规范化/原文校验）并**显式禁用纯文本跨插件回退**，既满足 FR23.3 精确边界，又不受归档内路径变化影响。

## 关键接口与数据结构

1. **`src/transbridge/translation_memory/library_tm_adapter.py`（计划新增）**：
   - `LibraryTranslationMemoryService`：
     - `__init__(self, library: DictionaryLibrary)`；
     - 懒加载或在执行期从 `library` 打开只读数据库连接（触发 Schema v4 校验，遇到 v1–v3 立即抛出 `DictionaryLibraryError`，库不存在则视为空快照）；
     - 索引个人库（`library_name == ""`，归属 `dictionary_id = "personal"`，`scope = SCOPE_PROJECT`）与当前激活主库（`library_name == active_main`，归属 `dictionary_id = f"main:{active_main}"`，`scope = SCOPE_GLOBAL`），**每条记录校验 `entry_stage in {1, 3, 5}`**；
     - 实现 `query(request: TranslationMemoryQuery, cancellation: object | None = None) -> TranslationMemoryQueryResult`：
       - 检查 `cancellation` 与 `StagePolicy.evaluate(..., StageOperation.TM_READ)`；
       - 通过 `locate_entry` 计算 `request.entry_key` 对应的 `locator`；
       - **仅执行精确记录定位匹配**：
         - `requires_original_match`（`request.entry_key.original is not None`）时要求 `record.original == request.original`；
         - 普通记录要求 `_normalize_text(record.original) == _normalize_text(request.original)`（若原文已变，**不自动套用**，可跳过不命中，严禁仅凭文本相同跨 locator 自动套用）；
       - 命中后构造 `TranslationMemoryCandidate(..., match_status=TmMatchStatus.EXACT, matched_via="key", provenance=(Provenance("dictionary", "translation-memory", f"dictionary:{dictionary_id}"),))`；
       - 按 `request.conflict_policy`（`PREFER_PROJECT` / `REQUIRE_CONFIRMATION` / `EXPLICIT_DICTIONARY`）仲裁并返回结果。

2. **`src/transbridge/fomod/pipeline.py`**：
   - 抽出语言规范化 helper `_locale_code(value: str | None) -> str`（复用/兼容 `_LANGUAGE_CODES` 与 `"en_US"` / `"zh_CN"` / `"chinese"` / `"zh"` 等写法，映射到 `DictionaryLibrary` 两位码）；
   - `FomodPipeline.__init__` 新增关键字参数：`dictionary_base_dir: Path | str | None = None`、`source_language: str = "english"`、`tm_policy: TmConflictPolicy | None = None`；
   - `_translate_plugins` 中：
     - `self._tm_manager is not None`：保持 `TranslationMemoryQueryService(self._tm_manager)` 与默认 `TmConflictPolicy.REQUIRE_CONFIRMATION`；
     - `self._tm_manager is None`：以 `base_dir = self._dictionary_base_dir`（None 时 `DictionaryLibrary` 自动回退 `default_library_dir()`）、`source_locale=_locale_code(encodings.source_language or self._source_language)`、`target_locale=_locale_code(target_locale)` 构造 `DictionaryLibrary` 与 `LibraryTranslationMemoryService(library)`，默认 `tm_policy = self._tm_policy or TmConflictPolicy.PREFER_PROJECT`（若个人库内部或多源无法自动消解仍进入 `conflicts` 阻断）。

3. **`src/transbridge/ui/operations/production.py` & `src/transbridge/ui/tools/fomod/fomod_panel.py`**：
   - `build_operation_plan_facade` 读取 `translation_memory_root = runtime.settings.get("translation_memory_root")`（若无则回退 `encoding_defaults` 同级的默认目录或 `None`）以及 `encoding_defaults.load().source_language`（或每次在工厂内部读取最新配置）；
   - `_fomod_engine_factory(rules, *, dictionary_base_dir=..., source_language=...)` 将 `dictionary_base_dir`（与 `source_language`）传入 `FomodPipeline(...)`；
   - `FomodPanel._PipelineWorker` 同样读取 `getattr(ctx, "dictionary_base_dir", None)` 与 `context_text_encodings(ctx).source_language` 传入 `FomodPipeline(...)`。

4. **`src/transbridge/ui/shell/context_help_topics.py`**：
   - 仅更新 `fomod` 词条的 `notes` / `steps`：说明无旧版归档或旧归档未命中时，会从当前分区的个人词典与活动主库中复用**同记录精确匹配**译文，不进行跨插件纯文本猜测覆盖。

## 依赖有序的实现步骤

1. **实现 `LibraryTranslationMemoryService` 只读精确匹配适配器**
   - 文件：`src/transbridge/translation_memory/library_tm_adapter.py`（计划新增）
   - 变更：读取 Schema v4 `DictionaryLibrary`（个人库 + 当前激活主库），严格限制仅精确 `locator` + 原文一致命中返回候选，禁用跨记录纯文本自动套用；遇到 Schema v1–v3 抛出 `DictionaryLibraryError`。
   - 验证：`uv run pytest tests/test_fomod_sqlite_dictionary.py -q`

2. **接入 `FomodPipeline` 与正式入口 `ui/operations/production.py` / 备用 `FomodPanel`**
   - 文件：`src/transbridge/fomod/pipeline.py`、`src/transbridge/ui/operations/production.py`、`src/transbridge/ui/tools/fomod/fomod_panel.py`
   - 变更：贯通 `translation_memory_root` 与语言分区，保留 `tm_manager` 显式注入路径不变。
   - 验证：`uv run pytest tests/test_fomod_sqlite_dictionary.py tests/test_fomod_pipeline.py tests/test_fomod_typed_pipeline.py tests/test_fomod_tm_provenance.py tests/ui/test_fomod_journey.py -q`

3. **更新 `fomod` 帮助词条**
   - 文件：`src/transbridge/ui/shell/context_help_topics.py`（仅 `fomod` 词条）
   - 验证：`uv run pytest tests/ui/test_command_palette_help.py -q`

## 文件变更清单

- 新增：`src/transbridge/translation_memory/library_tm_adapter.py`
- 修改：`src/transbridge/fomod/pipeline.py`
- 修改：`src/transbridge/ui/operations/production.py`
- 修改：`src/transbridge/ui/tools/fomod/fomod_panel.py`
- 修改：`src/transbridge/ui/shell/context_help_topics.py`（仅 `fomod` 词条）
- 新增/修改测试：`tests/test_fomod_sqlite_dictionary.py`（新增）、`tests/test_fomod_pipeline.py`、`tests/test_fomod_tm_provenance.py`、`tests/ui/test_fomod_journey.py`、`tests/ui/test_command_palette_help.py`

## 边界条件与错误处理

- `target_locale` 支持 `"chinese"`、`"zh"`、`"zh_CN"`、`"zh-CN"` 等多种传入形态，需规范映射至 `"zh"`（与 `dictionary_apply._LANGUAGE_CODES` 对齐），未识别语言时记录警告并安全降级为空候选（不崩溃）。
- 同一精确 `locator` 若存在多个来源冲突且策略为 `REQUIRE_CONFIRMATION` 时，产生 `FomodCandidateConflict` 并阻断发布；默认 `PREFER_PROJECT` 下优先使用个人库。
- 传入非默认 `translation_memory_root`（如测试临时目录或迁移后数据目录）时，必须读取该目录下的 `libraries.sqlite3`，绝对不能回退去读用户全局默认 `AppData` 目录。
- 在 `test_fomod_sqlite_dictionary.py` 中专门覆盖：
  1. 经 `build_operation_plan_facade` 正式工厂 + 非默认 `translation_memory_root` + `ai_enabled=False`：同 FormID 精确记录命中并写出，provenance 含 `dictionary:personal` / `dictionary:main:<name>`；
  2. 同英文原文、不同 FormID 的跨插件记录在 FOMOD 中**不被**词典套用（`dict_applied == 0`）；
  3. 遇到 Schema v1–v3 旧 `libraries.sqlite3` 明确失败；
  4. 显式传入内存 `tm_manager` 的旧测试用例全部继续通过。

## 测试策略与验证命令

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest `
  tests/test_fomod_sqlite_dictionary.py `
  tests/test_fomod_pipeline.py `
  tests/test_fomod_typed_pipeline.py `
  tests/test_fomod_tm_provenance.py `
  tests/application/fomod `
  tests/ui/test_fomod_journey.py `
  tests/ui/test_command_palette_help.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

## 风险与回退

- **风险**：FOMOD 正式入口与备用入口读取 `source_language` 时，如果用户改了默认文本编码设置但未重启主窗口，工厂内应通过 `encoding_defaults.load()` 实时读取最新源语言和存储配置。**缓解**：在 `_fomod_engine_factory` 执行期读取最新默认编码而非仅在应用启动时缓存。
- **回退**：可通过 `FomodPipeline` 开关或参数隔离回退为空 `TranslationMemoryManager`。
