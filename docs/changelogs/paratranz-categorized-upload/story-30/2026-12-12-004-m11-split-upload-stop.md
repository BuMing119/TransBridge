# M11 ParaTranz 拆分上传遇到全局错误时停止后续请求

2026-12-12，Epic `paratranz-categorized-upload`，S30 文件传输，关联 S12 文件 API 和 S26 手动补传。见[实施计划](../../../../plans/paratranz-categorized-upload/plan.md)、[ADR-047](../../../adr/047-opt-in-categorized-project-upload.md)和 [H5 分片路径保护](../story-12/2026-12-12-004-h5-split-upload-paths.md)。

## 问题与修复

串行上传收到 413 后，原先等两半都返回才检查整组回执。即使第一片已被 403 拒绝，第二片仍可能写入。并发执行依赖网关及时通知，部分提交后被全局停止的文件和待改号文件还可能让整轮显示为已取消。

- 新增 `src/transbridge/application/file_upload_stop.py`。每轮的 `UploadStop` 记录 401、403、重试耗尽的 429、工程或目标检查失败和取消，区分全局停止与取消。
- 修改 `src/transbridge/application/file_upload.py`。`execute_file_upload` 将同一停止状态交给文件发布和待改号处理。`_publish_parts` 收到每片回执就更新状态。未发分支沿用 H5 预留路径和原始传输键顺序，保留精确补传输入，已成功的分片不再发送。
- 修改 `src/transbridge/application/file_upload_parallel.py`。请求准入、主调线程检查和文件调度共用停止事件。已入队的检查等主调线程返回原始异常，避免超时后把检查失败记成跳过。独立的关闭信号允许异常退出时释放等待线程。正常收完在途回执后仍可执行待改号。
- 修改 `src/transbridge/application/file_upload_execution.py`。`upload_one` 在 404 刷新前检查停止，并保留刷新错误的 HTTP 状态。并发全局停止中断下一阶段时返回 `skipped`，保留已提交的原文、排序码或译文事实。
- 修改 `src/transbridge/application/file_upload_renames.py`。`PendingFileRenames.finish` 和批量改号 404 后的重新发布沿用本轮停止状态。未发送的改号在全局失败时列为待处理，取消时列为已取消。
- 新增 `tests/paratranz/test_m11_split_upload_stop.py`。用模拟服务验证串行、并发、嵌套拆分、已确认和未发送分片、路径预留、真实会话手动补传、一次性目标检查失败、延迟改号、恢复限流及超时不重发。

## 验证

首批 17 项中有 8 项在修复前复现多发请求。追加检查还分别复现了重定位失败导致待改号误报取消、目标检查失败后仍改号，以及另一文件被拒时原文已提交的分片误报取消。

最终 M11 回归 24 项通过，相关回归 124 项通过，合计 148 项。终审发现主调线程回传异常与工作线程等待超时的竞态，新增确定性用例先复现失败再通过。修复后预留 `a_1.json` 的五路并发目标检查用例另跑 35 次，均保留 1 项失败。H5 和并发上传 22 项复跑通过，不重复计数。pytest 有 3 条 SWIG 弃用警告。本项 6 个 Python 文件的 Ruff 检查、格式检查和已跟踪差异的空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/paratranz/test_m11_split_upload_stop.py --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/paratranz/test_h5_split_upload_paths.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_file_publication.py tests/paratranz/test_file_upload_retry.py tests/paratranz/test_file_upload_sorted_keys.py tests/paratranz/test_file_upload_fill_empty.py --show-capture=no
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/paratranz/test_h5_split_upload_paths.py tests/paratranz/test_concurrent_file_publication.py --show-capture=no
$raceTests = @('tests/paratranz/test_m11_split_upload_stop.py') * 35
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --show-capture=no --keep-duplicates -k "target_check_failure and 5 and not timeout" @raceTests
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/file_upload.py src/transbridge/application/file_upload_parallel.py src/transbridge/application/file_upload_renames.py src/transbridge/application/file_upload_execution.py src/transbridge/application/file_upload_stop.py tests/paratranz/test_m11_split_upload_stop.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/file_upload.py src/transbridge/application/file_upload_parallel.py src/transbridge/application/file_upload_renames.py src/transbridge/application/file_upload_execution.py src/transbridge/application/file_upload_stop.py tests/paratranz/test_m11_split_upload_stop.py
git --no-optional-locks diff --check -- src/transbridge/application/file_upload.py src/transbridge/application/file_upload_parallel.py src/transbridge/application/file_upload_renames.py src/transbridge/application/file_upload_execution.py src/transbridge/application/file_upload_stop.py tests/paratranz/test_m11_split_upload_stop.py
```

另用 `uv run --offline --no-sync --no-cache python -B -` 在离屏 Qt 中将模拟上传会话的汇总交给 `UploadTransferView.show_receipt`。待改号的 B 与拆分的 A 同批，A 第一片 404 后刷新遇 401、403 或最终 429 时均显示“上传未全部完成”，失败 1 项、待处理 2 项、取消 0 项。主动取消显示“上传已取消”。四种情况均保留 3 项可补传输入。另在内存模拟主调线程关闭，5 个已入队且未收到回复的检查均在超时上限内退出。

## 边界

仅使用模拟服务，未访问真实 ParaTranz，未运行全库测试、全库 Ruff 或构建。上传入口、文件格式及持久化不变，无需迁移。已发出的请求按原超时收尾，未知写入仍需手动核验补传。无已知未解决项。
