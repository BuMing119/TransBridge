# P3-1 术语反向匹配性能与 P3-2 转换测试收集

2026-12-12 · [热点治理第二轮](2026-12-10-001-responsibility-review.md) · [实施计划](../../../../plans/hotspot-modularity-governance/plan.md)

## P3-1 反向匹配

- 修改 `src/transbridge/ai_translator/literal_term_recall.py`。每次构造 `LiteralTermRecall` 时准备两组带字面空格的前后缀，按批次复用。每个术语使用元组全等、`startswith` 和 `endswith` 判断。取消逐术语重复拼接，代价是当前批次多保留两组字符串。
- 修改 `tests/ai_translator/test_term_database.py`，验证长度限制、空格边界、大小写、别名、返回顺序和逐条归属。额外用空串、短文本、Unicode、标点及空白组合进行 844,992 次新旧规则对照，结果一致。

### 离线复测

Windows、Python 3.12.12、`dev` 基线 `65e840b6`。本轮其他修复在两次测量时均已存在。每个进程使用 1 万条合成术语和 20 段文本，关闭语义检索，分别测首次调用与后续 7 次调用的中位数。下表给出 5 个进程的中位数和范围，单位为毫秒。工程模式通过测试夹具进入逐条匹配分支，未计入实际工程文件加载。

| 路径 | 优化前 | 优化后 |
| --- | --- | --- |
| 普通，首次 | 268.95（264.07–273.14） | 252.30（238.75–279.02） |
| 工程，首次 | 205.37（202.90–206.48） | 160.84（154.92–169.58） |
| 普通，缓存命中 | 50.49（49.76–51.34） | 19.91（18.81–20.41） |
| 工程，缓存命中 | 155.67（152.89–157.98） | 103.77（98.05–112.46） |

```powershell
uv run --offline --no-sync --no-cache python .agents/skills/bm-perf/scripts/benchmark_command.py --runs 5 -- .venv/Scripts/python.exe -c "from tests.ai_translator.test_term_database import _manager, _entry, _term
from transbridge.application.terminology.effective import EffectiveSnapshotStatus
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from transbridge.ai_translator.term_lookup_cache import TermLookupCache
terms = [_term(f'Place {i:05d} Gate', f'translation {i:05d}') for i in range(10000)]
entries = [_entry(str(i), f'Place {i:05d}') for i in range(20)]
for use_project in (False, True):
    manager = _manager(terms)
    manager._lookup_cache = TermLookupCache()
    manager._load_completed = True
    manager._merged_terms = terms
    fixed = SimpleNamespace(revision=1)
    manager.get_dynamic_db = lambda: fixed
    if use_project:
        manager._project_terminology_status = EffectiveSnapshotStatus.READY
    timings = []
    for _ in range(8):
        start = perf_counter()
        matched = manager.match_terms_scoped(entries, enable_semantic=False)
        timings.append((perf_counter()-start)*1000)
        assert len(matched.flat_terms) == 20
        assert list(matched.terms_by_entry.values()) == [{f'Place {i:05d} Gate': f'translation {i:05d}'} for i in range(20)]
    print('contextual',use_project,'cold',round(timings[0],2),'median ms',round(median(timings[1:]),2),'runs', [round(t,1) for t in timings[1:]])"
uv run --offline --no-sync --no-cache pytest tests/ai_translator/test_term_database.py tests/ai_translator/test_term_lookup_cache.py tests/ai_translator/test_effective_term_index.py tests/ai_translator/test_project_terminology_adapter.py tests/ai_translator/test_project_terminology_runtime.py tests/ai_translator/test_required_term_matching.py -q --tb=short
```

两次测量均完成 5 轮，相关功能测试 73 项通过。

## P3-2 转换测试收集

将 `tests/converter/tests_translation_entry_collection.py` 改名为 `tests/converter/test_translation_entry_collection.py`，使文件名符合 pytest 的默认收集规则。改名前后 15,365 字节一致，未改变测试内容和收集配置。旧文件名仅在历史记录中保留。

```powershell
uv run --offline --no-sync --no-cache pytest tests/converter --collect-only -qq
uv run --offline --no-sync --no-cache pytest tests/converter -q
$env:QT_QPA_PLATFORM='offscreen'
uv run --offline --no-sync --no-cache pytest --collect-only -qq
```

转换目录默认收集从 44 项增加到 67 项，67 项全部通过。全仓默认收集 13,577 项，其中新路径下 23 项，旧路径下 0 项。全仓数字为收集数量。两项均无遗留问题。
