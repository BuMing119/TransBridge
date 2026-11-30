# S32 排序码更新按每批 1000 条提交

2026-11-30 · paratranz-categorized-upload / S32 · [实施计划](../../../../plans/paratranz-categorized-upload/plan.md) · [批量改号初版](2026-11-20-001-file-upload-differences.md)

## 问题与修复

分类上传会合并多个文件中需要改排序码的词条。用户截图显示，ParaTranz 对一次批量编辑返回 HTTP 400 和 `At most 1000 items per request`。旧实现仅在收到 HTTP 413 后拆批，遇到这次按条数拒绝的请求便停止。截图中的 186 是本轮失败或待核实的文件数。

- 修改 [file_publication.py](../../../../src/transbridge/paratranz/file_publication.py)。`FilePublicationGateway.rename_keys` 在发送前按输入顺序分批，每批最多 1000 条。若某批仍收到 HTTP 413，先拆小该批并处理，再继续后续批次。每批核对服务端返回的词条 ID，中途失败时沿用已确认的 ID 生成各文件的回执。
- 修改 [test_file_upload_sorted_keys.py](../../../../tests/paratranz/test_file_upload_sorted_keys.py)。覆盖 1000、1001 和 2501 条的分批边界，逐项比对顺序和请求字段。新增跨文件用例，确认第二批失败时，第一批已全部确认的文件计为成功，跨批且尚未完成的文件进入补传列表。扩展 HTTP 413 用例，覆盖队列中还有后续批次的情况。
- 更新[分类上传说明](../../../dev/paratranz-categorized-upload.md)，说明单次改号的条数上限和 HTTP 413 后的处理顺序。

## 验证

修复前，四个定向用例中恰好 1000 条的用例通过，另外三个失败。修复后的上传、并发、文件回执及界面补传回归共 144 项通过。排序投影、补传和工程重开另有 16 项通过。Ruff 静态检查、格式检查和 Git 空白检查通过。

```powershell
uv run --offline --no-sync --no-cache pytest tests/paratranz/test_file_upload_sorted_keys.py tests/paratranz/test_file_publication.py tests/paratranz/test_concurrent_file_publication.py tests/paratranz/test_file_transport_keys.py tests/application/projects/test_categorized_upload.py tests/ui/operations/test_categorized_upload_retry.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/contracts/io/test_dialogue_order_projection.py tests/paratranz/test_dialogue_order_file_retry.py tests/application/projects/test_dialogue_order_publication.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --no-cache --check src tests
git diff --check
```

同机三个独立 Python 进程各自在不同临时目录解析同一份测试 ESP，分别使用 1、37 和 829 作为 `PYTHONHASHSEED`。通过分类上传路径生成的 7 对原文与完整上传 key 逐项一致。该验证使用相同的软件版本、完整插件内容和解析方式。[测试插件](../../../../tests/dialogue_order_support.py)

## 遗留项

尚未使用两台实体设备对照生成结果，也未在反馈用户的线上项目复验补传。本次验证未运行全仓 pytest。
