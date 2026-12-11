# S13 仓储、变体与自动翻译业务包

2026-12-11 · [FR34.7](../../../requirements/hotspot-modularity-governance.md) · [ADR-056](../../../adr/056-codebase-hotspot-governance-and-modularity-ratchet.md) · [实施计划](../../../../plans/hotspot-modularity-governance/plan.md)

本次承接[上一轮 26 项复核](2026-12-11-001-600-line-review.md)。以下文件路径相对 `src/transbridge`。三个包共 21 个 Python 文件，包含 3 个公开入口。

## 代码归属

- [repository](../../../../src/transbridge/persistence/v2/repository/__init__.py) 接替 `persistence/v2/repository.py`。`json_repository.py` 执行 JSON 读写、版本迁移与隔离。`project_repository.py` 和 `variant_repository.py` 负责各自的读写入口，继续共用根锁和修订检查。`session_repository.py` 校验附件并申请会话租约。`exceptions.py` 定义三种冲突，原入口继续导出所有七个类型。
- [variant](../../../../src/transbridge/persistence/v2/variant/__init__.py) 接替 `persistence/v2/variant.py`。`aggregate.py` 接收变更集，维护修订、编辑和提交。`materializer.py` 比对来源、报告指纹冲突并提交恢复结果。`snapshot.py` 维护快照值及旧格式解码。原有 11 个公开符号继续由包导出。共享的 `deferred_variant_rows.py` 留在 V2 层，类型引用指向快照模块。
- [translator](../../../../src/transbridge/ai_translator/translator/__init__.py) 接替 `ai_translator/translator.py`。`auto_translator.py` 组织运行流程，`config.py` 与 `result.py` 定义输入配置和输出。`batch_runner.py`、`batch_stream.py`、`rounds.py` 分别处理批次重试、流响应和轮次进度。`request.py` 和 `monitored_request.py` 负责请求内容及在途请求的退出。`run_terms.py` 与 `reuse.py` 分别管理本次运行的术语和已有译文接纳。通用规划器、流式解析器和条目结果仍供其他功能使用。

包内实现直接导入叶子模块。旧的 `ai_translator/translation_request.py`、`translation_rounds.py`、`translation_reuse.py` 与 `persistence/v2/variant_snapshot.py` 仅重导出同一实现。待兼容性变更版本确认仓外调用方完成迁移，再移除旧入口。工程、会话及翻译文件沿用原格式。

## 联动与验证

- 仓储测试在 `json_repository` 处计数，变体代次测试在 `aggregate` 处监听扫描。三个包分别验证类身份、异常捕获或旧函数引用。额外以三种入口顺序在新进程检查 21 个公开符号与其实现均为同一对象。
- `benchmark_variant_snapshot.py` 可加载历史单文件及拆包后的 Git 快照。`benchmark_ai_stream_concurrency.py` 与 `benchmark_term_snapshot.py` 兼容两种源码目录。当前和 HEAD 并发基准均接纳并恢复 4/4 条译文。并发基准在脚本中统一采集查词、请求与解析时间，请用同一版脚本比较两个源码版本。
- `AGENTS.md`、FR34、ADR-056、S04 和实施计划记录了类的归属与迁移契约。[开发索引](../../../dev/INDEX.md)和[翻译模块说明](../../../dev/ai_translator.md)指向现行实现。

以下分组使用 `uv run --offline --no-sync --no-cache pytest`，统一追加 `-q --tb=line` 和独立的 `--basetemp`。专项复验与大组有重叠。

| 用例范围 | 结果 |
| --- | --- |
| `tests/ai_translator tests/application/translation tests/contracts/translation tests/integration tests/packaging tests/scripts` | 1,821 通过，4 跳过 |
| `tests/persistence tests/application/projects tests/application/sessions` | 1,228 通过，1 跳过，2 失败 |
| 仓储、变体、FOMOD、翻译取消和模块化契约复验 | 131 通过 |
| 最终导入、项目重开、检查点与翻译轮次等复验 | 124 通过 |

两项失败均位于 [test_saved_project_sources.py](../../../../tests/persistence/v2/test_saved_project_sources.py:84)。两种场景均已通过恢复和切换版本的断言，随后在 SQLite 原始字节中检出来源绝对路径。上一轮已在治理前的 Git HEAD 上复现。

`ruff check`、`ruff format --check` 覆盖 src、tests 和上述三个基准脚本，均通过。`git diff --check` 通过。`scripts/audit_modularity.py` 仍以 1 退出，报告原有 67 处 UI 跨宿主私有访问。本次采用关联回归，全库其他测试沿用上一轮验收记录。
