# H2 术语同步核对后保留失败项

2026-12-12 · [project-terminology-paratranz-sync / S04](../../../../plans/project-terminology-paratranz-sync/stories/story-04-backup-execution-retry.md)

核对超时项只能确认该项的远端结果。先前最后一项未知结果得到确认时，其他明确失败项也会一并消失。

## 变更

- 修改 `src/transbridge/application/terminology_sync/execution_models.py`。重试凭据在混合场景保留待重试结果和原始诊断，纳入既有凭据完整性校验，避免待重试项脱离原计划。
- 修改同目录 `execution_retry.py`。生成凭据时合并已确认和核对成功的条目，验证待重试项属于已授权计划。
- 修改同目录 `executor.py`。核对时仅更新获得确认的关联，汇总仍未知及明确失败的结果，保留部分完成状态与重试入口。
- 新增 `tests/application/terminology_sync/test_mixed_recovery.py`，覆盖反复核对、过期凭据、归属限制和只重试失败项。
- 修改 `tests/ui/tools/terminology/test_sync_review_details.py`，通过离屏面板检查诊断、按钮和实际发送记录。

## 验证

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest tests/application/terminology_sync tests/ui/tools/terminology/test_sync_view.py tests/ui/tools/terminology/test_sync_review_details.py tests/ui/tools/terminology/test_sync_lifecycle.py tests/contracts/terminology_sync tests/smart_assistant/tools/test_terminology_sync_tools.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/integration/terminology_sync -q
```

第一组 95 项通过。集成组在获准访问本机模拟服务的环境下复测，35 项通过。未连接真实远端或人工操作原生窗口。本项无遗留问题。
