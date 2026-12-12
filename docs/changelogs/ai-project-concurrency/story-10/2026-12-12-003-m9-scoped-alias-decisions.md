# M9 纠正已发布主词决定被旧别名覆盖的问题

2026-12-12 · [AI 项目并发与共享术语 S10](../../../../plans/ai-project-concurrency/plan.md) · [前次 M9 记录](2026-12-12-002-m9-exact-term-reuse.md)

独立终审发现，旧库中的 `Whiterun` 将 `White Run` 列为别名时，即使插件已经对主词 `White Run` 作出明确决定，旧别名仍能参与精确索引。前次回归仅覆盖对 `Whiterun` 本身的决定，漏掉了对别名拼写单独作出决定的情况。

## 本次纠正

- 修改 `src/transbridge/ai_translator/project_terminology_adapter.py` 的 `ProjectTerminologyAdapter.load`。复用当前快照索引对插件、项目作用域的裁决，收集已采纳或阻止回退的主词。构建有效视图时，过滤其他术语中与这些主词规范化后同名的别名，仅复制受影响记录。无决定时沿用原优先级，原始术语和其他插件不受修改。
- 扩展 `tests/ai_translator/test_m9_exact_term_reuse.py`。对照 `resolve_term` 验证插件已采纳、抑制、未解决和待复核四种情形，检查其他插件及无关别名。另测大小写敏感的全角别名、项目决定、重复批次和版本切换。
- 更新 `docs/dev/ai_translator.md` 的术语直填说明，明确主词决定优先于其他术语的别名。

## 验证

新增 5 项回归在纠正前均失败。纠正后 13 项 M9 专项和包含它们的 140 项相关回归全部通过，另有 3 条 SWIG 弃用警告。相同作用域连续两次各查询 100 条原文，术语视图只构建一次，未逐条读取快照。撤销决定后新版本恢复原别名。定向 Ruff、格式和差异检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONDONTWRITEBYTECODE='1'; uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ai_translator/test_m9_exact_term_reuse.py --tb=short
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONDONTWRITEBYTECODE='1'; uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ai_translator/test_m9_exact_term_reuse.py tests/ai_translator/test_translation_reuse.py tests/ai_translator/test_term_database.py tests/ai_translator/test_term_lookup_cache.py tests/ai_translator/test_retrieval_disabled.py tests/ai_translator/test_prepared_names.py tests/ai_translator/test_name_preparation_plan.py tests/ai_translator/test_project_terminology_adapter.py tests/ai_translator/test_effective_term_index.py tests/ai_translator/test_name_preparation_authority.py tests/integration/terminology/test_published_translation_consumption.py --tb=short --basetemp .tmp-m9-fix-7585
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py tests/ai_translator/test_m9_exact_term_reuse.py src/transbridge/ai_translator/project_terminology_adapter.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py tests/ai_translator/test_m9_exact_term_reuse.py src/transbridge/ai_translator/project_terminology_adapter.py
git diff --check -- src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py src/transbridge/ai_translator/project_terminology_adapter.py docs/dev/ai_translator.md
```

## 影响与遗留

精确直填、名称准备和使用同一有效术语视图的字面匹配均遵循上述决定。无数据或文件格式迁移。未访问真实服务，未运行全仓测试或实际项目吞吐基准。专项临时目录已清理，本项无已知遗留问题。
