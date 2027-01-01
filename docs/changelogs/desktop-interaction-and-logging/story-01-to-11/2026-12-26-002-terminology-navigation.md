# 术语列表刷新时保留翻页目标

2026-12-26 · desktop-interaction-and-logging · [S05、S11](../../../../plans/desktop-interaction-and-logging/plan.md) · [上一轮记录](2026-12-26-001-desktop-feedback-and-local-logs.md)

扩大复测时，在 601 个词条的草稿中前进五次，首行偶发停在 Item 0400，预期是 Item 0500。测试单独重跑通过。用可控队列在每次点击下一页后、读取完成前触发同一查询的刷新，稳定重现目标退回上一页。原实现取消读取后用当前显示页覆盖了待加载页。

| 文件 | 操作和目的 |
|---|---|
| `src/transbridge/ui/tools/terminology/page_window.py` | 修订 `prepare_refresh`。读取进行中时保留目标地址并丢弃旧缓存，保留原重试接口和默认行为 |
| `src/transbridge/ui/tools/terminology/paged_models.py` | 修订 `refresh` 与 `accept_error`。传递加载状态，更新读取代次并拒收旧回调。保留异常诊断，空错误消息也能启用重试 |
| `src/transbridge/ui/tools/terminology/pagination_bar.py` | 修订 `render`。保留可点击的重试入口，不向用户展示底层异常 |
| `src/transbridge/ui/tools/terminology/conflicts_view.py` | 修订冲突队列失败信号的处理。清除加载状态，只在分页栏说明失败 |
| `tests/ui/tools/terminology/test_manual_pagination.py` | 新增在五次翻页途中分别刷新并注入迟到响应的用例，核对首行、筛选和读取次数。补测原始错误只进入日志和失效游标可重试 |
| `tests/ui/tools/terminology/test_browsing_failures.py` | 修订缺少查询服务时的断言，检查失败状态、按钮和诊断分离 |
| `tests/ui/tools/terminology/test_conflict_review_controller.py` | 新增冲突列表单次失败只显示一个可用提示的断言 |

## 回归

修复前 5 项聚焦用例均失败。修复后执行以下离线命令，第一组 35 项通过，第二组 503 项通过。旧查询回调仍失效，来源变化导致游标失效时仍回到首页。没有进行实机或在线操作。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/tools/terminology/test_manual_pagination.py tests/ui/tools/terminology/test_browsing_failures.py tests/ui/tools/terminology/test_conflict_review_controller.py tests/ui/tools/terminology/test_effective_browsing.py tests/ui/tools/terminology/test_paged_models.py tests/ui/tools/terminology/test_read_cancellation.py -m "not llm and not integration and not slow" -q --tb=short --disable-warnings --basetemp=qa-tmp-pilot-page/green
uv run --offline --no-sync --no-cache pytest tests/ui/tools/terminology tests/ui/tools/test_narrow_terminology_surfaces.py tests/ui/workbench/test_profile_refresh_async.py tests/ui/workbench/test_terminology_profile_switching.py tests/ui/tools/test_ai_project_terminology.py tests/contracts/terminology_sync tests/application/terminology_sync -m "not llm and not integration and not slow" -q --tb=short --disable-warnings --basetemp=qa-tmp-pilot-page/broad
```

[联验报告](../../../test-reports/desktop-assistant-and-local-logs-2026-12-26.md)记录其他分组、真实服务和实机验收的剩余范围。
