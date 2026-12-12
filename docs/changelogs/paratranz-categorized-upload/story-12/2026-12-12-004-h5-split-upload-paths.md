# H5 ParaTranz 拆分上传避免重名覆盖

2026-12-12，Epic `paratranz-categorized-upload`，S12 文件 API 补修，关联 S26 手动补传和 S30 并发调度。见[实施计划](../../../../plans/paratranz-categorized-upload/plan.md)和 [ADR-047](../../../adr/047-opt-in-categorized-project-upload.md)。

## 问题与修复

同批包含 `A.json` 和 `A_1.json` 时，前者遇到 HTTP 413 后曾将第一片写到后者的路径。即使按输入顺序执行，下一次写入也会沿用刚创建的文件 ID，两个回执都可能显示成功。现在分片跳过本批已占用的完整路径，示例中按顺序使用 `A_2.json`、`A_3.json`。

- 修改 `src/transbridge/application/file_upload.py`。执行前拒绝仅大小写不同的重复本地目标。串行和并发共用 `UploadInventory.reserve_split_paths`，按完整路径忽略大小写预留本批输入和已分配的编号。递归拆分时左半沿用被拒的分片号，右半再取下一可用号，保留原始传输键、顺序及实际失败分片。
- 修改 `src/transbridge/paratranz/project_upload.py`。`CategorizedUploadSession` 捕获本轮选中文件的全部路径，手动补传时继续预留已完成的目标，仅发送未完成输入。
- 修改 `src/transbridge/application/file_upload_renames.py`。批量改号遇到 404 后，`PendingFileRenames._relocate` 重建文件清单时沿用本批预留，避免重新比较后触发 413 时丢失保护。
- 修改 `tests/paratranz/test_concurrent_file_publication.py`。将同一路径先创建再更新的旧断言改为核对独立来源、不同写入路径、输入次序与内容。
- 新增 `tests/paratranz/test_h5_split_upload_paths.py`。使用模拟服务覆盖串行和并发、正反输入顺序、大小写与跨目录、多个已占编号、递归拆分、原 ID 更新、改号重定位和连续两次手动补传。

## 验证

旧实现运行首批 8 项定向用例，8 项均出现路径冲突。修复后这 8 项通过，补齐边界用例后定向检查 11 项通过。以下相关回归共 122 项通过，有 3 条 SWIG 弃用警告。5 个 Python 文件的 Ruff 检查和格式检查通过，Git 差异空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/paratranz/test_h5_split_upload_paths.py tests/paratranz/test_concurrent_file_publication.py::test_split_path_related_files_keep_input_order_and_complete_retry_facts --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/paratranz/test_h5_split_upload_paths.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_file_publication.py tests/paratranz/test_file_upload_retry.py tests/paratranz/test_file_upload_sorted_keys.py tests/paratranz/test_dialogue_order_file_retry.py tests/paratranz/test_file_transport_keys.py::test_413_splitting_preserves_encoded_keys
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/file_upload.py src/transbridge/application/file_upload_renames.py src/transbridge/paratranz/project_upload.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_h5_split_upload_paths.py
uv run --offline --no-sync --no-cache ruff format --no-cache --check src/transbridge/application/file_upload.py src/transbridge/application/file_upload_renames.py src/transbridge/paratranz/project_upload.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_h5_split_upload_paths.py
git diff --check -- src/transbridge/application/file_upload.py src/transbridge/application/file_upload_renames.py src/transbridge/paratranz/project_upload.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_h5_split_upload_paths.py
```

## 边界

预留范围为当前批次及其手动补传。云端已有同名文件或历史分片仍按原路径进行比较和更新，未增加跨批次来源绑定或数据迁移。未访问真实服务，未运行全库测试或全库 Ruff。分片停止条件由 M11 单独处理。
