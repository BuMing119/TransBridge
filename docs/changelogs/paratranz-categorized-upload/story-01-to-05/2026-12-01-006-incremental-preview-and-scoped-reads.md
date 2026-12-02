# 上传弹窗增量预览缓存与按需读取优化

2026-12-01 · paratranz-categorized-upload / S04 上传选择与进度

针对「分类上传到 ParaTranz」弹窗每次勾选插件或文件时引发卡顿与重复加载的问题，重构弹窗预览状态管理并消除底层全库扫描与重复读取，使已缓存插件切换、文件勾选实时响应，且预览加载期间不再锁死交互。[前次上传详情改进](2026-11-30-005-stable-upload-details.md)

## 实现与回归

- 修改 [reads.py](../../../../src/transbridge/persistence/project_store/reads.py)。新增 `iter_source_read_entries`（仅读取不可变源条目列，跳过逐版本译文状态连接与解码）与 `read_namespace_counts`（使用 SQLite `GROUP BY` 聚合各命名空间可见词条数）。
- 修改 [source_reads.py](../../../../src/transbridge/persistence/project_store/source_reads.py)。为 `ProjectSourceReads.source()` 增加按数据库文件签名（大小、修改时间、SQLite 第 1 页变更计数）与工程/版本/来源/指纹/排序选项索引的 LRU 缓存（上限 16 项），`include_dialogue_order=False` 时可复用已缓存条目并跳过 `format_fields` 解码；新增 `namespace_counts()` 将 SQL 聚合计数与内存草稿/未保存变更叠加。
- 修改 [file_source_catalog.py](../../../../src/transbridge/application/projects/file_source_catalog.py) 与 [categorized_upload.py](../../../../src/transbridge/application/projects/categorized_upload.py)。`build_file_sources_catalog` 支持注入预聚合 `namespace_counts`，避免重复全表扫描 `variant.entries`；当 `snapshot()` 传入 `source_ids` 时，在 `DeferredVariantRows` 上改用 `for_sources(target_namespaces)` 仅读取目标插件词条。
- 新增 [upload_preview_state.py](../../../../src/transbridge/ui/operations/upload_preview_state.py)，并修改 [categorized_upload_dialog.py](../../../../src/transbridge/ui/operations/categorized_upload_dialog.py) 与 [upload_transfer_view.py](../../../../src/transbridge/ui/operations/upload_transfer_view.py)。弹窗改为按 `source_id` 增量缓存已加载的预览文件，取消或重勾已缓存插件零后台请求；预览加载期间保持插件列表、文件列表与模式下拉框可交互，取消勾选当前唯一加载中插件时自动中止过期任务，新勾选插件在当前读取结束后自动补齐；文件树改用 `setUpdatesEnabled(False)` + `addTopLevelItems` 批量刷新、统一行高与可调计数列，并对未变更的状态文本与摘要文本跳过重复控件重绘；将预览防抖调整为 250ms。
- 更新 [test_categorized_upload_dialog.py](../../../../tests/ui/operations/test_categorized_upload_dialog.py) 与 [test_categorized_upload.py](../../../../tests/application/projects/test_categorized_upload.py)。补充增量预览缓存、并发勾选补拉、过期加载取消、单文件勾选不重建树、作用域 `for_sources` 隔离、数据库只读缓存命中/失效/取消及 SQL 计数叠加测试。

## 验证记录

- UI 与对话缓存测试（沙箱内）：`.venv\Scripts\pytest.exe tests/ui/operations/test_categorized_upload_dialog.py tests/contracts/io/test_dialogue_order_cache.py tests/ui/operations/test_upload_mode_routing.py -q` — **49 passed**。
- 工程存储与上传会话测试（因 Windows 沙箱限制 `os.link`，以 `BypassSandbox` 运行）：`.venv\Scripts\pytest.exe tests/application/projects/test_categorized_upload.py tests/application/projects/test_batch_download_sources.py tests/application/projects/test_dialogue_order_publication.py tests/ui/operations/test_file_upload_input_scope.py tests/ui/operations/test_categorized_upload_bridge.py -q` — **68 passed**。
- 代码规范与格式检查：`.venv\Scripts\ruff.exe check src tests`（All checks passed）与 `.venv\Scripts\ruff.exe format --check src tests`（2841 files already formatted）。
- 未运行/边界说明：本次未向线上 ParaTranz 执行真实网络上传，也未进行人工实机桌面截图验收；另 `tests/ui/test_long_text_window_layout.py` 中 `CategorizedUploadDialog._status` 为既有旧测试残留失败，不在本次改动范围内未作修改。

已知遗留项：无。
