# 第三轮热点治理：流式恢复、后处理、XML 模板和工程标签

2026-12-10。复核第二轮留下的 13 个候选，涉及 S02、S04、S06–S08、S11。九个保留项的理由与重审条件见[治理计划](../../../../plans/hotspot-modularity-governance/plan.md)。

- **自动翻译。** `ai_translator/batch_translation_stream.py` 从 `translator.py` 接管单次请求的分片解析、重复识别和临时候选。`_run_batch` 继续控制请求预算及重试。恢复直接消费增量候选，重复 ID 撤销后不会被整段重扫重新接纳。递归子批继承指定术语与更新术语开关。`test_translator_term_conflicts.py` 固定这两处行为。
- **后处理。** `post_processor/batch_execution.py` 统一四个并行阶段提交、收集、失败回调、取消和等待在途请求的过程；`decision_writeback.py` 负责依据裁决选择最终译文、设置状态并统计人工复核条目。`post_processor.py` 保留五阶段顺序、事件及最终执行证据。`test_batch_execution.py` 和 `test_decision_writeback.py` 验证批次失败隔离、取消排空、执行写回及预览零写回。旧入口写入词条时仍有弃用提示。
- **格式适配。** `application/io/legacy_adapters.py` 合并 EET 和 xTranslator 的 XML 写入步骤。`xml_template.py` 负责记录定位、阶段策略应用与序列化。`source_preservation.py` 通过同一模板读取原文与译文，发布校验和实际写入采用相同定位规则。`test_legacy_format_adapters.py` 在两个格式的解析、修改、写出、重读用例中同时验证源值。
- **工程标签。** `ui/project_labels.py` 准备按身份替换的标签和更新范围，`ui/context.py` 保留权限、修订检查与命令提交。`test_project_labels.py`、`test_project_paged_workbench.py` 覆盖整集替换、空精确变更、原文区分与跨页保留。

联合验证命令：

```powershell
uv run --offline --no-sync --no-cache pytest tests/ai_translator tests/application/translation tests/contracts/translation tests/contracts/io tests/integration/publish tests/ui/test_project_labels.py tests/ui/test_step2_incremental_rendering.py tests/integration/gui/test_project_paged_workbench.py -m 'not llm' -q --tb=short --basetemp=.tmp-r3-final
.venv/Scripts/ruff.exe check src tests
.venv/Scripts/ruff.exe format --check src tests
git -c core.safecrlf=false diff --check
```

2,187 项通过，1 项原子发布符号链接用例因环境限制跳过，23 条警告。Ruff 两项和差异检查通过。此次验证限于受影响的功能及契约，使用测试客户端覆盖模型交互。首次格式聚焦验证使用系统临时目录时，工程创建夹具发生路径错误；改用短临时路径后，该用例随联合验证通过。
