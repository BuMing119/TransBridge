# T1 Windows 工程包并发导入与写入锁

2026-12-12 · [project-storage-redesign / S08](../../../../plans/project-storage-redesign/plan.md)

## 变更

- 修改 `src/transbridge/persistence/v2/filesystem.py`。目录遍历和路径边界检查统一比较已解析的普通路径和扩展长度路径，实际访问仍使用原有规范路径。修复同一目录被误判为跨盘的问题。
- 修改同目录 `session_write_lease.py`。同线程重入按相同规则识别锁文件。Windows 直接用 `LockFile` 锁定首字节，避免竞争者在加锁前写入已锁区域。仅将锁冲突转换为占用提示，其他系统错误继续上报。兼容原有非空锁文件及空文件。
- 修改 `tests/persistence/v2/test_ids_paths.py`，覆盖盘符、UNC、设备路径、相邻目录及跨根拒绝。
- 新增同目录 `test_session_write_lease.py`，覆盖同线程重入、竞争、释放、旧锁兼容以及非竞争错误。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/persistence/v2/test_project_archive.py tests/persistence/v2/test_os_filesystem.py tests/persistence/v2/test_ids_paths.py tests/persistence/test_long_database_paths.py tests/persistence/test_assistant_attachment_cleanup.py tests/persistence/v2/test_session_write_lease.py -q --tb=short
$archives = @('tests/persistence/v2/test_project_archive.py') * 10
uv run --offline --no-sync --no-cache pytest @archives -q -k concurrent_imports --tb=short --keep-duplicates
```

沙箱内的临时项目创建受硬链接限制。获准在常规临时目录复测，66 项通过。并发导入用例在修复前和修复后各 10 轮均通过。

独立路径探针复现了普通根和扩展路径双向混用的误拒绝，修复后同根通过，相邻目录仍被拒绝。另用临时目录、6 个线程和屏障执行 150 轮首次抢锁，900 次尝试中的意外权限错误从 4 次降至 0 次。修复后 150 次获得锁、750 次返回占用。

未在真实 UNC 网络共享或非 Windows 平台验证。
