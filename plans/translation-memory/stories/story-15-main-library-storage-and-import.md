# Story 15：具名主库原子删改、所属库浏览契约与外部文件导入用例

- **所属 Plan**: [translation-memory 计划](../plan.md#story-15具名主库原子删改所属库浏览契约与外部文件导入用例)
- **状态**: 已实现（2026-12-07） · [交付记录](../../../docs/changelogs/translation-memory/story-14-to-18/2026-12-07-001-dictionary-ux-overhaul.md)
- **对应需求**: [D-2](../../../docs/requirements/dictionary-ux-overhaul.md#d-2词典入库门槛schema-v4-与个人库更新契约)、[D-4](../../../docs/requirements/dictionary-ux-overhaul.md#d-4通用设置拆分与具名主库外部导入管理)、[D-5](../../../docs/requirements/dictionary-ux-overhaul.md#d-5统一只读搜索窗口与工作台入口收敛)

## 目标与原始验收标准

为设置页主库管理（S16）与统一搜索窗口当前词典视图（S17）提供完整的后端存储、原子并发校验、全链路可取消的外部文件导入用例及应用内变更广播能力：
- [x] `DictionaryLibrary` 新增结构化读取与原子管理能力：`library_entries()`（返回 `(original, translation, library_name, source_mod)`，明确区分 `""` 个人库与具名主库）、`list_main_summaries()`（各具名主库名、条数与激活状态）、`delete_main(name)`（删除指定主库及其记录，若该库处于激活状态则同时清除激活标记）；`save()` 新增严格模式参数（如 `require_main: bool = False`），在**同一 `BEGIN IMMEDIATE` 写事务内校验目标主库存在**后再追加，防止解析期间主库被删时重建该主库。
- [x] 新增应用层主库外部导入用例（`src/transbridge/application/projects/dictionary_main_import.py`）：支持新建主库或追加到已有主库；原生双语单文件（EET / EET XML / xTranslator XML / SST / ParaTranz JSON）直接读取对照译文，游戏插件（`.esp/.esm/.esl`）必须成对提供原文基准插件与配对译文来源（单选插件缺少配对来源时明确提示补齐并阻断）；遵循分区语言/编码，只写入 stage 1/3/5 有效译文，无有效译文则阻断不建空库。
- [x] 打通 `prepare_open_file` → `prepare_translation_import` 及下游配对读取/匹配函数的 `cancellation` 取消透传链路。
- [x] 主库变更（新建/追加/切换/删除）具备统一的应用内变更广播机制（供设置页、设置菜单与搜索窗口订阅）。
- [x] 覆盖单文件导入、真实双语插件配对导入、独立单语插件拦截、解析期间删库导致追加失败、配对解析中途取消、主库删除与 `library_entries` 所属库区分的单元测试通过。

## 前置依赖与受影响调用方

- **前置依赖**：[Story 14](story-14-apply-stages-write-gate-feedback.md)（Schema v4 建表含 `entry_stage`、入库过滤排除 stage 2）。
- **受影响调用方**：
  - `DictionaryLibrary`：`dictionary_apply.py`、`dictionary_settings.py`、`dictionary_lookup.py`（S17 升级）、S16 新增设置页。
  - `open_translation_file.py::prepare_open_file`、`translation_import.py::prepare_translation_import`、`migration_import.py::prepare_migration_import`、`xml_translation_import.py::xml_translation_proposals`、`legacy_migration.py::prepare_legacy_migration`（保持旧参数默认值 `cancellation=None` 向后兼容）。

## 数据流

```text
外部导入请求 (main_name, mode=create|append, source_path, [translation_path])
  │
  ├─ 若为单文件双语格式 (EET / EET XML / XT XML / SST / ParaTranz JSON):
  │     直接走 prepare_open_file(..., apply_dictionary=None, cancellation=token)
  │
  └─ 若为游戏插件 (.esp / .esm / .esl):
        必须校验 translation_path 非空（否则报错：插件仅含单语原文，请补齐配对译文来源）
        走 prepare_open_file(source_path, OpenFileOptions(translation_path=...), ..., cancellation=token)
          └─ 内部透传 cancellation ──► prepare_translation_import(..., cancellation=token)
                                         └─ 透传到 XML / migration_import / legacy_migration 解析循环
  ▼
过滤可入库条目 (original/translation 非空 且 StagePolicy.allows_tm_write == True [stage 1/3/5])
  └─ 0 条可用译文 ──► 明确报错拦截，不建空主库
  ▼
DictionaryLibrary.save(eligible_entries, mod_id, main=main_name, create_main=..., require_main=...)
  └─ BEGIN IMMEDIATE 单事务内：
       • create_main=True  -> INSERT main_libraries，若已存在报 ValueError
       • require_main=True -> SELECT 1 FROM main_libraries，若不存在报 ValueError 并回滚（绝不复活已删主库！）
       • 执行 _upsert_records 写入（含 entry_stage）并 commit
  ▼
广播变更事件 (DictionaryEvents) ──► 设置页 / 菜单 / 已打开搜索窗口同步刷新
```

## 关键接口与数据结构

1. **`src/transbridge/translation_memory/library.py`（扩展现有类）**：
   - 新增 `MainLibrarySummary(name: str, entry_count: int, active: bool)`（frozen dataclass）。
   - 修改 `DictionaryLibrary.save(...)` 增加关键字参数 `require_main: bool = False`：
     - 校验 `create_main and require_main` 互斥（参数错误抛 `ValueError`）；
     - 进入 `with _database(self._path, write=True) as db:` 后：
       - 若 `require_main`：执行 `SELECT 1 FROM main_libraries WHERE (game, source_locale, target_locale) = (?, ?, ?) AND name = ?`；不存在立即 `raise ValueError(f"找不到主字典库：{main}")`（禁止执行 `INSERT ... ON CONFLICT DO NOTHING`）；
       - 若 `create_main`：仅在此时执行 `INSERT` 并检验 `rowcount`；
       - 保留原有 `main` 未设 `create_main`/`require_main` 时的兼容性或按显式标志控制。
   - 新增 `DictionaryLibrary.list_main_summaries() -> list[MainLibrarySummary]`：单次只读查询 `main_libraries` 与按 `library_name` 聚合的 `library_records` 计数，返回所有具名主库名、条数与 `active` 标志（库不存在返回 `[]`）。
   - 新增 `DictionaryLibrary.delete_main(name: str, *, commit: _Commit = _immediate) -> None`：
     - 在 write 事务中删除 `library_records`（匹配 `self._scope` 与 `library_name = name`）与 `main_libraries`（匹配 `self._scope` 与 `name = name`）；若 `main_libraries` 删除行数为 0 抛出 `ValueError(f"找不到主字典库：{name}")`；
     - 通过 `commit(db.commit)` 提交；个人库（`library_name = ''`）完全不受影响；若被删库原先 `active = 1`，删除后自动无激活主库。
   - 新增 `DictionaryLibrary.library_entries() -> Iterator[tuple[str, str, str, str]]`：
     - 返回 `(original, translation, library_name, source_mod)`，`library_name == ""` 表示个人库；保留 `lookup_rows()` 作为三元组兼容视图。

2. **全链路取消透传（`src/transbridge/application/io/`）**：
   - `translation_import.py::prepare_translation_import(..., cancellation: object | None = None)`：在读取前、匹配循环中检查取消，并把 `cancellation` 传入：
     - `migration_import.prepare_migration_import(..., cancellation=cancellation)`（在解析和条目映射循环插入 `_raise_if_cancelled` / `cancellation.raise_if_cancelled()`）；
     - `xml_translation_import.xml_translation_proposals(..., cancellation=cancellation)`（在 XML 节点扫描与匹配循环检查取消）；
     - `legacy_migration.prepare_legacy_migration(..., cancellation=cancellation)`（在读取 EET/XT/Strings 之间检查取消）。
   - `open_translation_file.py::prepare_open_file` 第 123 行调用 `prepare_translation_import` 时显式传入 `cancellation=cancellation`。

3. **`src/transbridge/application/projects/dictionary_main_import.py`（计划新增）**：
   - `BILINGUAL_MAIN_IMPORT_FORMATS = frozenset({FormatId.BINARY_EET, FormatId.XML_EET, FormatId.XML_XT, FormatId.SST_SSU8, FormatId.SST_SSU9, FormatId.JSON_PARATRANZ})`
   - `PLUGIN_MAIN_IMPORT_FORMATS = frozenset({FormatId.PLUGIN_SSE})`
   - `MainLibraryImportRequest(main_name, create_new, source_path, format_hint=None, translation_path=None, translation_format_hint=None, strings_lang="chinese", replace_existing=True)`
   - `MainLibraryImportResult(main_name, created, saved_count, total_candidates, source_mod)`
   - `import_main_library_from_file(library, request, context, *, encodings, cancellation=None) -> MainLibraryImportResult`：
     - 构造分区绑定且**不带 `projection_factory`** 的写入目标 `DictionaryLibrary`（确保外部主库按导入文件原始译文落盘，不套用当前恰好打开工程的译名方案）；
     - 入口校验：若 `not request.create_new` 先快速预检目标主库存在以尽早失败，同时在最终 `library.save(..., require_main=True)` 的写事务内做权威二次校验；
     - 格式探测器（`ProbeRequest`）识别主文件若为 `FormatId.PLUGIN_SSE`（或用户明确选了插件格式），**强制检查 `request.translation_path` 非空**；若为空直接抛出 `ValueError("游戏插件本身仅包含单语原文，请同时选择对应的译文来源（已汉化插件、Strings 目录、EET、XML、SST 或 ParaTranz JSON）。")`；
     - 调用 `prepare_open_file(..., apply_dictionary=None, allowed_formats=BILINGUAL_MAIN_IMPORT_FORMATS | PLUGIN_MAIN_IMPORT_FORMATS, cancellation=cancellation, ...)`；
     - 过滤 `entry.original.strip() and entry.translation.strip() and DEFAULT_STAGE_POLICY.allows_tm_write(entry.stage, entry.translation, original=entry.original)`；若为 `0` 条则抛出可读 `ValueError`，不调用 `library.save`；
     - 调用 `library.save(eligible, mod_id, main=main_name, create_main=request.create_new, require_main=not request.create_new, checkpoint=checkpoint)`。

4. **`src/transbridge/ui/shell/dictionary_events.py`（计划新增）**：
   - 挂载在 `QApplication` 实例上的轻信号中心 `DictionaryEvents`：`preferences_changed = pyqtSignal()`、`libraries_changed = pyqtSignal()`，供 S16 与 S17 订阅。

## 依赖有序的实现步骤

1. **扩展 `DictionaryLibrary` 读删与事务内 `require_main` 校验**
   - 文件：`src/transbridge/translation_memory/library.py`
   - 验证：`uv run pytest tests/test_dictionary_library.py -q`

2. **打通 `prepare_translation_import` 及下游取消透传**
   - 文件：`src/transbridge/application/io/open_translation_file.py`、`src/transbridge/application/io/translation_import.py`、`src/transbridge/application/io/migration_import.py`、`src/transbridge/application/io/xml_translation_import.py`、`src/transbridge/application/io/legacy_migration.py`
   - 变更：新增可选关键字参数 `cancellation=None`，在解析节点/条目循环周期性校验取消状态。
   - 验证：`uv run pytest tests/contracts/io/test_open_translation_file.py tests/contracts/io/test_translation_import.py -q`（按仓库现有测试路径）

3. **实现 `dictionary_main_import.py` 外部导入用例**
   - 文件：`src/transbridge/application/projects/dictionary_main_import.py`（计划新增）
   - 边界：测试覆盖：① EET/XT XML/SST/ParaTranz JSON 单文件新建与追加；② **真实 ESP 插件 + 已汉化 ESP / Strings 配对导入**；③ **单选已汉化 ESP（无配对来源）明确报错阻断且不建空库**；④ 解析期间另行删除目标主库后，`require_main=True` 写事务抛错回滚且不重建该主库；⑤ 配对解析途中触发取消令牌后及时中止、主库无变化；⑥ 当前活动工程存在译名方案时导入外部主库不被转换。
   - 验证：`uv run pytest tests/application/projects/test_dictionary_main_import.py -q`

4. **建立 `DictionaryEvents` 应用内广播**
   - 文件：`src/transbridge/ui/shell/dictionary_events.py`（计划新增）

## 文件变更清单

- 修改：`src/transbridge/translation_memory/library.py`
- 修改：`src/transbridge/application/io/open_translation_file.py`
- 修改：`src/transbridge/application/io/translation_import.py`
- 修改：`src/transbridge/application/io/migration_import.py`
- 修改：`src/transbridge/application/io/xml_translation_import.py`
- 修改：`src/transbridge/application/io/legacy_migration.py`
- 新增：`src/transbridge/application/projects/dictionary_main_import.py`
- 新增：`src/transbridge/ui/shell/dictionary_events.py`
- 新增/修改测试：`tests/test_dictionary_library.py`、`tests/application/projects/test_dictionary_main_import.py`、`tests/contracts/io/test_open_translation_file.py`

## 边界条件与错误处理

- 外部文件探测为 `JSON_DSD` 或 `JSON_TRANSBRIDGE`（不含完整可独立映射语义）作为独立主文件时，在 `ALLOWED_MAIN_IMPORT_FORMATS` 限制下明确报错并说明支持格式（`JSON_DSD` 可作为插件的配对译文来源导入）。
- 追加导入到已删除主库时，`require_main=True` 必须抛出明确的中文错误提示（如“找不到主字典库：xxx，可能已被删除”）。

## 测试策略与验证命令

```powershell
uv run --offline --no-sync --no-cache pytest `
  tests/test_dictionary_library.py `
  tests/application/projects/test_dictionary_main_import.py `
  tests/application/projects/test_dictionary_apply.py `
  tests/contracts/io/test_open_translation_file.py -q
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
```

## 风险与回退

- **风险**：给 `prepare_translation_import` 及其内部函数加 `cancellation` 参数时，需保持所有现有调用方（未传 `cancellation`）向后兼容。**缓解**：所有新增参数均为关键字默认 `None`。
- **回退**：新增用例与广播模块完全独立，表结构未再修改，回退成本极低。
