# M9 精确术语命中的别名与大小写直填

2026-12-12 · [AI 项目并发与共享术语 S10](../../../../plans/ai-project-concurrency/plan.md) · 已有译文复用

术语召回按主术语汇总命中。直填曾用输入原文读取汇总结果，导致别名、大小写和空白变体再次进入翻译请求。主术语与另一术语的别名重叠时，还可能误取同批其他条目的译文。

## 变更

- 修改 `src/transbridge/ai_translator/term_database.py` 中的 `TermDatabaseManager`。新增 `exact_translations`，每个作用域批量复用已有精确索引，调用 `ExactTermLookup.translation_for` 并按实际输入拼写返回译文。更正 `exact_match` 的说明，保留其主术语键和优先级。
- 修改 `src/transbridge/ai_translator/translator/reuse.py` 中的 `select_translation_reuse`。提前复用与批次执行都按输入原文查译文、按条目身份接纳。受保护标记冲突时跳过直填。仅提供原文键 `exact_match` 的旧注入实现仍可使用。
- 新增 `tests/ai_translator/test_m9_exact_term_reuse.py`。用本地原生 JSON、ParaTranz JSON、CSV 和 Excel 配置真实术语库，使用模拟模型验证整批零请求、混合批次请求内容和写回结果。覆盖重复原文、同键不同原文、别名优先级、大小写敏感、插件覆盖、未裁决冲突和占位符差异。
- 修改 `docs/dev/ai_translator.md` 的术语查询接口表、动态术语可见性和直填说明，区分两种返回键。

## 验证

修复前 7 项回归失败，另补的占位符用例单跑也失败。四种格式均仅直填 6 条中的 1 条。修复后 8 项专项全部通过，四种格式均直填全部 6 条，无翻译模型请求。

相关回归首次使用沙箱默认临时路径，120 项通过，3 项未找到预期的校对检查点。将同一组测试的临时路径缩短后，123 项全部通过，另有 3 条 SWIG 弃用警告。定向 Ruff 和格式检查通过，独立临时目录已清理。

```powershell
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONDONTWRITEBYTECODE='1'; uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ai_translator/test_m9_exact_term_reuse.py --tb=short
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONDONTWRITEBYTECODE='1'; uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ai_translator/test_m9_exact_term_reuse.py tests/ai_translator/test_translation_reuse.py tests/ai_translator/test_term_database.py tests/ai_translator/test_term_lookup_cache.py tests/ai_translator/test_retrieval_disabled.py tests/ai_translator/test_prepared_names.py tests/ai_translator/test_name_preparation_plan.py tests/ai_translator/test_project_terminology_adapter.py --tb=short --basetemp .tmp-m9-7585-qa
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py tests/ai_translator/test_m9_exact_term_reuse.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py tests/ai_translator/test_m9_exact_term_reuse.py
git diff --check -- src/transbridge/ai_translator/term_database.py src/transbridge/ai_translator/translator/reuse.py docs/dev/ai_translator.md
```

## 兼容与遗留

沿用现有精确查询规则，无数据或格式迁移。未运行全仓测试或访问真实服务。M9 范围内无已知遗留项。
