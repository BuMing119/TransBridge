# 热点治理首轮：分页状态、裁决规则、术语写入与审计

2026-12-10 · [实施计划](../../../../plans/hotspot-modularity-governance/plan.md) · S01、S02、S03 及 S07 中重复的版本写入。

## 变更与验证对象

- 工作台的 `project_paging.py` 仍负责异步读取以及集合、查询和修订的校验。`step2.py` 接收当前页与统计结果，更新条目、标签、总数和摘要。关闭时释放上下文订阅。`test_step2_incremental_rendering.py` 覆盖关闭后的结果与信号，`test_project_paged_workbench.py` 通过当前页脚反馈检查读冲突及恢复。
- 后处理的 `arbitration_rules.py` 集中快判、模型失败降级及离线裁决。`review_decision.py` 承载共用裁决数据，`llm_arbiter.py` 保留旧导入入口并公开快判方法，`post_processor.py` 在原有阶段中使用规则。`test_advisory_terminology.py` 和 `test_proofread_pipeline.py` 覆盖规则结果、词条标识及流水线调用。
- 术语持久化的 `version_writes.py` 集中版本键、版本与词条、规范差异及生效指针写入。`repository.py` 与 `publish.py` 在各自事务内复用这些操作；原子发布在原有位置记录附属数据并触发故障注入。既有仓储契约、事务回滚和只读存储测试覆盖两个入口。
- `scripts/audit_ui_modularity.py` 将体量列为复审提示，按强连通分量报告实际依赖边，跳过常规类型检查分支。`test_ui_modularity_audit.py` 覆盖包导入、输入顺序、已有环内新增的边及 CLI 退出码。抽查发现智能助手源文件导入工具有模块级 UI 依赖，会话编排器有模块级 Qt 依赖，校对工具在运行路径中导入 UI 报告。审计范围保留在现有 UI 树。

## 复审结论

同一项目的活动状态、保存和切换继续由生命周期服务的同一把锁保护。`AppContext` 继续服务现有兼容调用方，`TaskRuntime` 保留任务状态机。流式重试、图执行、术语检索和格式适配按计划中的触发条件复审。

## 验证记录

- 在相同工作树上分别以 `PYTHONHASHSEED=1,2,3` 运行 `scripts/audit_ui_modularity.py`，三次完整输出相同，每次有 113 条发现，含 34 条环内依赖边。结构问题使退出码为 1；契约测试单独验证仅有体量提示时返回 0。
- 首次分页集成暴露了旧错误控件断言，随后复跑发现滚动范围快照早于统计触发布局。测试改为读取当前错误提示并在统计和布局就绪后检查完整滚动范围。
- 最终运行 `uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_project_paged_workbench.py tests/ui/workbench tests/ui/test_step2_incremental_rendering.py tests/contracts/ui/test_ui_modularity_audit.py tests/ai_translator/post_processor tests/application/translation tests/contracts/translation tests/contracts/terminology/test_repository_contract.py tests/persistence/terminology -q --tb=short`，983 项通过，14 条弃用警告。
- `ruff check src tests scripts/audit_ui_modularity.py`、`ruff format --check src tests scripts/audit_ui_modularity.py` 和 `git diff --check` 通过。本轮覆盖受影响链路，未运行全仓 pytest。
