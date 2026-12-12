# M6 Windows 术语数据库长路径修复

2026-12-12 · [项目全来源术语构建、版本管理与统一报告](../../../../plans/project-terminology-build-versioning-reporting/plan.md) · [Story 04 项目隔离 SQLite 仓储](../../../../plans/project-terminology-build-versioning-reporting/stories/story-04-sqlite-repository-pagination-cache.md)

## 复现与结果

在 Windows 临时目录里，254 字符的术语库在开启写事务时失败，264 字符的库在连接时失败。带扩展前缀的只读路径还会触发 `invalid uri authority: %3F`。含 24 个 🌟 的路径只有 238 个码点，却占 262 个 UTF-16 单元，原长度判断遗漏了这种情况。

现在上述路径均可建库、重开写入和只读查询。只读连接拒绝写入，缺库时不建目录。既有数据库位置、格式、迁移历史中的备份路径和连接配置保持不变，无需额外迁移。

## 文件变更

- 修改 `src/transbridge/filesystem_paths.py` 的 `extended_path`。Windows 扩展路径阈值仍为 240，改按 UTF-16 单元计数。保留强制扩展、已有前缀、UNC 和非 Windows 处理。
- 修改 `src/transbridge/persistence/terminology/paths.py` 的 `TerminologyPaths`。在 Windows 上复用 `OsPersistenceFilesystem.canonicalize` 解析根目录和目标路径，防止普通路径解析遗漏深目录中的越界联接。
- 修改 `src/transbridge/persistence/terminology/connection.py` 的 `TerminologyConnectionFactory.open` 和 `_connect`。文件检查和建目录使用 `extended_path`，只读探测及读写连接统一使用 `sqlite_uri` 的 `ro` 和 `rwc` 模式。
- 修改 `src/transbridge/persistence/terminology/migration.py` 的 `_create_digest_bound_backup` 和 `integrity_check_path`。旧库打开时，备份暂存、发布、校验和清理使用支持长路径的文件名与 SQLite URI。
- 新增 `tests/persistence/terminology/test_m6_database_paths.py`。10 项回归覆盖短路径、边界及深路径、中文和空格、`% #&`、补充平面字符、盘符与 UNC 前缀、只读缺库、目录联接越界和旧库备份。

## 验证

Windows、Python 3.12.12、SQLite 3.50.4，仅使用隔离临时数据。初始 6 项中 5 项失败。修复主连接后，旧库升级仍在创建暂存目录时失败。后续分别复现了越界联接未被拦截和 3 项 UTF-16 长度用例失败。

最终聚焦回归 **40 项通过，0 跳过**，有 3 条 SWIG 弃用警告。沙箱限制创建目录联接，最终回归在允许创建联接的环境中执行。5 个 Python 文件的 Ruff 检查和格式检查均通过，`git diff --check` 对本项已跟踪改动通过。临时目录已清理。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONDONTWRITEBYTECODE = "1"
if (Test-Path -LiteralPath '.tmp-m6-5f5f-final') { throw "Temporary directory already exists" }
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m6-5f5f-final tests/persistence/terminology/test_m6_database_paths.py tests/persistence/terminology/test_storage.py tests/persistence/terminology/test_profile_selection_migration.py tests/persistence/terminology/test_read_only_background.py tests/persistence/terminology/test_repository.py tests/persistence/test_long_database_paths.py
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/filesystem_paths.py src/transbridge/persistence/terminology/connection.py src/transbridge/persistence/terminology/migration.py src/transbridge/persistence/terminology/paths.py tests/persistence/terminology/test_m6_database_paths.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/filesystem_paths.py src/transbridge/persistence/terminology/connection.py src/transbridge/persistence/terminology/migration.py src/transbridge/persistence/terminology/paths.py tests/persistence/terminology/test_m6_database_paths.py
git diff --check -- src/transbridge/filesystem_paths.py src/transbridge/persistence/terminology/connection.py src/transbridge/persistence/terminology/migration.py src/transbridge/persistence/terminology/paths.py tests/persistence/terminology/test_m6_database_paths.py
```

## 遗留项

本项无已知未修复失败。未在非 Windows 主机实跑，UNC 仅验证路径转换，未连接网络共享。按分工未运行全仓套件和全仓 Ruff。
