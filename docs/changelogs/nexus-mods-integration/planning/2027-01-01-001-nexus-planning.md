# Nexus Mods 原版跟踪与汉化发布规划

2027-01-01 · Epic `nexus-mods-integration` · planning · 产品范围已确认，ADR 为提议，计划为草稿，0/28。此次只整理项目文档，未实现 N 网功能。

## 本次增量

| 文件 | 操作与原因 |
|---|---|
| [FR37](../../../requirements/nexus-mods-integration.md) | 新增九节需求与验收。区分原版变化、工程适配和线上发布，明确成品选择、结果核实、离线使用及发行范围。 |
| [需求总表](../../../requirements.md#fr37) | 新增 FR37 入口和当天变更历史，保留已有需求状态。 |
| [ADR-061](../../../adr/061-nexus-mods-integration.md) | 新增架构提议。选择独立应用服务，区分工程关联、远程观察和发布记录，规定来源事务、上传步骤、兼容交换与回退。 |
| [开发计划](../../../../plans/nexus-mods-integration/plan.md) | 新增五阶段计划，保留 S01～S22，细化高级维护 S23～S28，列出依赖、落点、回归和真实联调条件。 |
| [文档索引](../../../INDEX.md) | 新增 FR37 与 ADR-061 导航，更新需求编号范围。 |
| [待办清单](../../../MEMO.md#development) | 将空的待开发说明替换为已确认的 Nexus 接入范围，指向第一阶段。 |
| [计划索引](../../../../plans/INDEX.md) | 在近期实施与验收中登记新计划，明确尚未实施。 |
| [增量索引](../../INDEX.md) | 增加本次规划记录的链接。 |

## 验证与边界

以下现有工程关联、工程包、批量源更新、任务、归档策略和 FOMOD 发布测试共 69 项通过。Ruff 静态检查通过，格式检查覆盖 3,472 个文件，无需改动。各命令退出码均为 0。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/application/projects/test_remote_binding.py tests/persistence/project_store/test_archive.py tests/application/projects/test_batch_source_update.py tests/contracts/tasks/test_operation_task_adapter.py tests/test_fomod_archive_policy.py tests/test_fomod_staging_publish.py -q -p no:cacheprovider -o tmp_path_retention_policy=none
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
~~~

使用 `.venv/Scripts/python.exe -B -X utf8 -` 在内存中检查新增文档及索引条目的相对链接、显式锚点、Markdown 表格、FR 编号、阶段、Story 顺序与依赖。用 `git diff --check` 检查所改索引和需求总表，并逐项复核原有工作区差异。既有工作台 Python API 变更不计入本记录。

未执行全量 pytest、GUI 验收、账号注册或真实网络读写。官方文档与待核实接口见 [ADR-061](../../../adr/061-nexus-mods-integration.md)。实际能力需后续按 S01 联调，首个公开版本还需确认应用注册和授权流程。
