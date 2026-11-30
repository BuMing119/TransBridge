# 项目导出权限不足时完成批量下载与上传比对

2026-11-30 · paratranz-categorized-upload / S31，关联 S32 上传比对。[实施计划](../../../../plans/paratranz-categorized-upload/plan.md) · [ADR-047](../../../adr/047-opt-in-categorized-project-upload.md)

## 下载与上传

- `artifact_download.py` 在同步下载触发新导出收到 403 时，查询最近一次已有包，并在下载前后核对导出 ID 与时间。没有包时提示联系管理员生成，禁止下载时提示联系管理员获取权限。身份失效、限流、超时及包校验失败保留各自的错误。
- `artifact_file_reads.py` 的 `prepare` 接受已有包策略并返回带生成时间的提示。`artifact_member_index.py` 的缺文件提示适用于两种导出包。
- `batch_download_snapshot.py` 在所选云端文件达到 50 个时启用下载回退，将已有包提示随来源返回。`project_download.py` 和 `download_view.py` 在预览及保存详情中保留提示，`_project_download.py` 将其交给助手的警告字段。
- `file_publication.py` 的 `force_comparison` 在归档准备返回 403 时使用逐文件当前内容完成上传比对。已有包只供下载使用。
- 更新 FR3.4.4、FR3.4.5、ADR-047、S31 计划，以及 `docs/dev/paratranz.md` 和 `docs/dev/paratranz-categorized-upload.md` 中的读取规则。

## 回归验证

- `test_fresh_artifact_download.py`、`test_artifact_file_downloads.py` 覆盖无包、禁止下载、包在下载期间变化、非权限错误及临时资源清理。
- `test_project_download_use_case.py`、`test_project_download.py` 验证使用已有包保存译文后，窗口回执和助手警告均能看到生成时间。`test_file_publication.py` 验证 50 文件上传在无法导出时逐一读取，云端与本地一致时只发生读取请求。
- `uv run --offline --no-sync --no-cache pytest tests/paratranz tests/contracts/paratranz tests/ui/operations tests/smart_assistant/tools/test_project_download.py -q --tb=short` 通过 1368 项，跳过 1 项需要专用凭据的在线术语测试。
- `uv run --offline --no-sync --no-cache pytest tests/contracts/paratranz/test_project_download_use_case.py tests/smart_assistant/tools/test_project_download.py -q --tb=short` 最终复验通过 25 项。`ruff check src tests` 与 `ruff format --check src tests` 通过。

权限组合使用本地模拟服务验证。真实项目的成员及管理员账号尚未联调。
