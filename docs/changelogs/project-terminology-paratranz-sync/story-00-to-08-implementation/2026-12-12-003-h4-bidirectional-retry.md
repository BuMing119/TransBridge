# H4 术语双向同步重试一致性

2026-12-12 · project-terminology-paratranz-sync · [S04 安全重试](../../../../plans/project-terminology-paratranz-sync/stories/story-04-backup-execution-retry.md) · [S05 入站复核](../../../../plans/project-terminology-paratranz-sync/stories/story-05-bidirectional-inbound-review.md)

首轮已保存入站集。出站部分成功并核对超时项后，远端快照包含本批已确认的写入。重试失败项时，旧实现会在远端写成功后用新快照重建原计划的入站集，触发 `remote snapshot no longer matches the source plan`，导致本次结果和关联未能提交。

## 变更

- 修改 [execution_models.py](../../../../src/transbridge/application/terminology_sync/execution_models.py)。`TerminologySyncRetryToken` 在既有完整性校验中纳入逐项列表观察值和可确定的整库快照摘要。新字段有默认值，未携带新证据的凭据仍使用原摘要格式。
- 修改 [execution_retry.py](../../../../src/transbridge/application/terminology_sync/execution_retry.py)。`build_retry_token` 保留未被本批写入替换的原始修订和观察摘要。核对时补充已写项的列表证据。`validate_retry_inputs` 在重发前核验持久关联、预期远端成员、内容、修订、摘要和待创建项重名，阻止无关新增、修改、删除和已删项重现。
- 修改 [executor.py](../../../../src/transbridge/application/terminology_sync/executor.py)。首次执行按原计划保存入站事实，重试只提交运行结果、关联和基线，保留原来源运行与复核状态。`_commit` 使用本次实际读取的快照摘要，避免回退至原计划摘要。保留 `inbound.py` 中构建入站集时的严格快照检查。
- 新增 [test_h4_bidirectional_retry.py](../../../../tests/application/terminology_sync/test_h4_bidirectional_retry.py)。模拟成功、提交后超时、明确失败和同时存在的入站术语。核对后仅重发一次失败项，验证 SQLite 中的运行结果、三条关联、基线和唯一入站集。另覆盖过期凭据、外部变化、零成功、连续部分成功、受管更新与删除及写回和列表元数据差异。

## 验证

修复前用 H4 用例复现快照异常及外部修改未在写入前拦截。以下命令使用离屏 Qt、临时数据库和模拟远端。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/application/terminology_sync/test_h4_bidirectional_retry.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/application/terminology_sync/test_h4_bidirectional_retry.py tests/application/terminology_sync/test_backup_executor.py tests/application/terminology_sync/test_mixed_recovery.py tests/application/terminology_sync/test_reconciliation.py tests/application/terminology_sync/test_inbound.py tests/application/terminology_sync/test_service.py tests/application/terminology_sync/test_task_failure_feedback.py tests/paratranz/test_terms_service.py
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/terminology_sync/execution_models.py src/transbridge/application/terminology_sync/execution_retry.py src/transbridge/application/terminology_sync/executor.py tests/application/terminology_sync/test_h4_bidirectional_retry.py
uv run --offline --no-sync --no-cache ruff format --no-cache --check src/transbridge/application/terminology_sync/execution_models.py src/transbridge/application/terminology_sync/execution_retry.py src/transbridge/application/terminology_sync/executor.py tests/application/terminology_sync/test_h4_bidirectional_retry.py
git diff --check -- src/transbridge/application/terminology_sync/execution_models.py src/transbridge/application/terminology_sync/execution_retry.py src/transbridge/application/terminology_sync/executor.py tests/application/terminology_sync/test_h4_bidirectional_retry.py
```

H4 单独运行 15 项通过。相关回归合计 63 项通过，含上述 15 项。pytest 报告 3 条 SWIG 类型弃用警告。Ruff 检查和格式检查通过，Git 空白检查通过。按分工未跑全库套件，未访问真实服务。

## 兼容与边界

- 无数据库迁移。重试凭据中逐项观察值的大小随远端术语数线性增长。
- [正式端口](../../../../src/transbridge/application/ports/paratranz_terms.py) 的写回和列表项都用可选字符串 `server_revision`，没有来源标记。[适配器](../../../../src/transbridge/paratranz/terms_service.py) 的 `_write_result` 经 `_revision` 优先取响应头，包括 `X-Snapshot-Revision`，而 `_term` 从列表记录取修订。[受控服务](../../../../tests/integration/terminology_sync/controlled_server.py) 同时返回整库 `snapshot-N` 和单项 `term-N`。H4 用模拟响应验证了同一条未变化术语的两种修订及摘要可以不同。
- 因此本批写成功到首次列表重读之间，只能用持久远端 ID、存在性和授权内容验证写入。此间若仅修订由 `r1` 变成 `r2` 且正文不变，直接重试或先核对再重试均不能据此判定外部变更。获得同源列表证据后，修订或摘要单独变化也会在重发前被拦截。
