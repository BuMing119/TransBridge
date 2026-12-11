# 按维护成本复核前三轮热点治理

2026-12-10 · FR34 / ADR-056 · S02、S03、S04、S05、S06、S10

## 规范与原方案

`AGENTS.md` 记录了模块归属、函数和类的选择、业务状态写入、查询副作用、公开接口、依赖方向与参数组织。FR34 规定维护收益与行为分别验收；ADR-056 描述选择边界时的约束。[实施计划](../../../../plans/hotspot-modularity-governance/plan.md)复核了前三轮的切片及保留理由，S03/S04/S05 的实施说明与实际调用方对齐。需求、文档和计划索引已同步。

## 实现与行为

- **工程状态。** `application/projects/lifecycle.py` 中普通切换和新建共用锁内激活步骤。内容与变体的非空更新、空更新及保存确认在许可回调范围内最多发布一次。修复前，部分入口在许可回调跳过写入时返回成功并通知投影。修复后返回 `ACTIVE_CONTENT_NOT_AUTHORIZED`，代际、修订与事件均不推进。切换准备和导出租约返回独立回执；公开字典的修改不能改变内部登记。`test_lifecycle.py` 经真实入口复现拒绝、重复回调和回执污染。
- **翻译校对。** `ai_translator/translator.py` 保留运行顺序、已提交条目的范围、报告与失败反馈。`post_processor/translation_review.py` 用两个函数配置阶段并调用现有执行服务；`post_processor.py` 在注册默认检查器时提供稳定的阶段名。严格模式替换检查器实现时仍会执行原阶段。初译与复核复用输入投影，通过 `term_database.py` 的公开操作获取术语作用域。`test_translator_term_conflicts.py` 通过真实入口验证阶段标识，相关术语测试使用新的公开方法。
- **EET XML 翻译键。** `parser/eet_parser.py` 定义 XML 节点与已解析记录的定位接口；`converter/translation_entry.py`、`translation_import_matching.py`、`application/io/xml_template.py` 和 `writer/eet_xml_writer.py` 使用同一键串规则，旧写入器的重复索引解析已移除。`test_eet_parser.py` 针对缺 EDID、无效或空索引和零索引固定键串；原文消歧及快照格式沿用原行为。
- **工作台分页。** `ui/workbench/project_paging.py` 取得表格、筛选状态和术语视口开关，通过 Qt 信号交付结果。页和统计携带所属集合；`step2.py` 持有视图更新和工程订阅。`test_project_paged_workbench.py` 在切换源和关闭预览时延迟释放统计读取，验证旧结果不会交付给新视图。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/ai_translator tests/application/translation tests/contracts/translation tests/application/projects tests/persistence/v2/test_lifecycle_save_transactions.py tests/persistence/v2/test_project_provisioning.py tests/contracts/io tests/integration/publish tests/converter tests/parser/test_eet_parser.py tests/writer/test_eet_xml_writer.py tests/ui/test_step2_incremental_rendering.py tests/integration/gui/test_project_paged_workbench.py tests/contracts/ui/test_ui_modularity_audit.py -m 'not llm' -q --tb=short --basetemp=.tmp-gov-all
uv run --offline --no-sync --no-cache pytest tests/application/projects/test_lifecycle.py tests/ui/workbench tests/ui/test_step2_incremental_rendering.py tests/integration/gui/test_project_paged_workbench.py tests/ui/tools/test_proofread_resume_wiring.py -m 'not llm' -q --tb=short --basetemp=.tmp-gov-spot
.venv/Scripts/ruff.exe check src tests
.venv/Scripts/ruff.exe format --check src tests
git -c core.safecrlf=false diff --check
```

联合回归 2,653 项通过、2 项因 Windows 符号链接不可用跳过，23 条警告。最终工作台、工程回执和校对恢复复验 172 项通过，14 条警告，两组用例部分重叠。Ruff 两项和差异检查通过。此次验证限于受影响范围；使用离屏 Qt 和测试模型客户端，未执行手工视觉检查和真实 LLM 调用。

## 保留边界

翻译批次的共享术语池仍有私有访问；插件写入对旧适配器内的部分私有操作仍有反向引用。两项分别在变更术语写入与插件发布时复审。工程同步许可若已执行写入后再自行抛错，底层可能返回失败而数据已生效；原有回执语义和持久化事务在本轮分别处理。无需迁移现有工程、检查点或翻译文件。
