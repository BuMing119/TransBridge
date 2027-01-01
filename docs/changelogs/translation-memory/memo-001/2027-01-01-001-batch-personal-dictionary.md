# MEMO-001 批量存入个人词典

2027-01-01 · Epic `translation-memory` · [FR15.1.8 与验收规则](../../../requirements/dictionary-ux-overhaul.md#memo-001) · [词典计划](../../../../plans/translation-memory/plan.md)

历史译文按原文插件收录到当前游戏和语言分区的个人库。主库仍由设置页单独管理。无需打开工程、迁移数据库或改写输入文件。

## 桌面入口

以下路径相对于 `src/transbridge/ui/`。

| 文件 | 操作和目的 |
| --- | --- |
| `shell/action_catalog.py` | 修改当前文件动作显示名，新增批量动作和搜索别名。 |
| `shell/menu_builder.py` | 将「存入词典」改为子菜单，分别暴露当前文件与批量动作。 |
| `shell/intent_composition.py` | 注册批量入口，空工程可用，词典操作忙时互斥。 |
| `shell/dictionary_commands.py` | 增加弹窗生命周期管理，有写入时刷新已打开的词典。 |
| `shell/context_help_topics.py` | 更新查词帮助与命令关联，说明配对和覆盖规则。 |
| `i18n/messages.pot` | 同步子菜单、动作和状态提示。 |
| `dictionary_batch/__init__.py` | 新增弹窗公开入口。 |
| `dictionary_batch/dialog.py` | 新增多选、目录、拖放、手动改配、后台扫描与写入，支持取消和重试失败项。 |
| `dictionary_batch/model.py` | 新增逐项选择、配对、结果和明细模型，区分插件名提示与已配对的文件。 |

## 解析和入库

以下路径相对于 `src/transbridge/`，批量用例位于 `application/projects/dictionary_batch/`。

| 文件 | 操作和目的 |
| --- | --- |
| `dictionary_batch/__init__.py` | 新增扫描与收录用例的公开接口。 |
| `dictionary_batch/models.py` | 新增分区、配对与结果记录，固定开始操作时的读入设置。 |
| `dictionary_batch/formats.py` | 新增扫描和解析共用的译文格式范围。 |
| `dictionary_batch/scan.py` | 新增顺序展开、去重与逐项诊断。 |
| `application/projects/source_input_candidates.py` | 为既有目录遍历增加可选取消检查。 |
| `dictionary_batch/pairing.py` | 新增内容探测和候选匹配。使用 XML、SST、EET 语音路径、DSD 和文件名线索，冲突时留待手动处理。 |
| `dictionary_batch/parse.py` | 新增插件配对解析，沿用插件记录身份，不套用词典或工程术语。 |
| `application/io/translation_import.py` | 向 XML 和迁移路径传递个人库收录选项。 |
| `application/io/xml_translation_import.py` | 个人库配对时跳过 MCM 和脚本资源，防止符号 ID 阻断正常插件记录。 |
| `application/io/migration_import.py` | 复用词典原文与阶段校验，个人库单插件导入拒绝 EET BDD。 |
| `dictionary_batch/service.py` | 新增逐文件调度和失败隔离，取消后区分已提交、已取消与未执行。 |
| `translation_memory/library.py` | 新增 `save_personal_import`，一次事务提交一份输入，不改变主库或工程保存检查点。 |
| `translation_memory/library_writes.py` | 从 `library.py` 提取记录筛选与写入，新增事务内的同键检查及统计，默认保留已有记录。 |

## 测试与文档

- 新增 `tests/application/projects/test_dictionary_batch.py` 验证混合输入、精确命中、分区、覆盖、部分失败与取消。
- 新增同目录 `test_dictionary_batch_pairing.py` 和 `test_dictionary_batch_parse.py`，分别覆盖候选歧义及格式识别、插件定位及过时原文和非插件记录。
- 新增 `tests/test_dictionary_personal_import.py`，覆盖并发、重复、提交前取消与主库隔离。
- 新增 `tests/ui/test_dictionary_batch_dialog.py`，覆盖选择、改配、重试、关闭与实际个人库写入。
- 修改 `tests/ui/test_dictionary_commands.py`、`test_main_window_shell.py`、`test_command_palette_help.py`，分别验证弹窗刷新与失败、菜单层级及忙闲状态、搜索别名。
- 更新 `docs/requirements.md`、`docs/requirements/dictionary-ux-overhaul.md`、`docs/MEMO.md` 和 `docs/changelogs/INDEX.md` 中本项入口、行为、验收和记录链接。

## 验证

下面的回归命令通过 386 项。Windows 未授予目录符号链接创建权限，既有目录发现测试跳过 1 项。

```powershell
uv run --offline --no-sync --no-cache pytest `
  tests/application/projects/test_dictionary_batch.py `
  tests/application/projects/test_dictionary_batch_pairing.py `
  tests/application/projects/test_dictionary_batch_parse.py `
  tests/application/projects/test_dictionary_apply.py `
  tests/application/projects/test_dictionary_main_import.py `
  tests/application/projects/test_dictionary_projection_storage.py `
  tests/application/projects/test_source_input_candidates.py `
  tests/application/terminology_profiles/test_dictionary_projection.py `
  tests/contracts/io/test_migration_import.py `
  tests/contracts/io/test_original_match_migration.py `
  tests/contracts/io/test_sst_migration_matching.py `
  tests/contracts/io/test_translation_import_policy.py `
  tests/test_dictionary_library.py `
  tests/test_dictionary_personal_import.py `
  tests/test_translation_memory.py `
  tests/test_translation_memory_gui.py `
  tests/test_fomod_sqlite_dictionary.py `
  tests/ui/test_dictionary_batch_dialog.py `
  tests/ui/test_dictionary_commands.py `
  tests/ui/test_dictionary_settings_menu.py `
  tests/ui/test_dictionary_settings_page.py `
  tests/ui/test_dictionary_save_changes.py `
  tests/ui/test_project_save_dictionary.py `
  tests/ui/test_main_window_shell.py `
  tests/ui/test_command_palette_help.py `
  tests/ui/test_intent_router.py `
  tests/ui/test_help_and_about.py `
  tests/ui/foundation/test_locale_service.py `
  -q -rs
```

- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 通过。
- `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 通过，共 3,389 个文件。
- `git diff --check` 检查本项涉及的已跟踪路径，通过。
- 只读调用 `scan_inputs` 与 `read_pair`。Remiel 的 XML、SSU9 分别匹配 8,041 和 8,203 条，Vigilant 的 ESP-ESM Translator XML 匹配 6,263 条。3DNPC 的 EET 会话含多种语音插件名，需手动配对。BDD 已拒绝。真实样本未写入用户词库。
- PyQt6 离屏核对菜单、浅色和深色弹窗、缩放、键盘勾选、待配对与结果状态。

## 验证边界

未运行全仓 pytest，未在可见 Windows 桌面人工操作。真实多来源 EET 会话仅验证识别，单插件 EET 的实际配对使用合成测试文件。
