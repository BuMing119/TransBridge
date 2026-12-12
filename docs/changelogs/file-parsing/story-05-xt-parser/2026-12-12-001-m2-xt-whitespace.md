# M2 · XT XML 保留原文与译文的首尾空白

2026-12-12 · [文件解析](../../../../plans/file-parsing/plan.md) · [Story 05 · XT XML 解析](../../../../plans/file-parsing/stories/story-05-xt-parser.md)

## 问题与修复

XT 解析器对所有字段调用 `strip()`，导致带空白的原文在译文导入时无法精确匹配。未编辑的词条也会把裁剪后的译文写回 XML。往返校验会用同一个解析器读取输出，因而可能在译文已改变时仍报告成功。

- 修改 [xt_parser.py](../../../../src/transbridge/parser/xt/xt_parser.py)。让 `XT_XmlParser.from_tree` 和 `_iter_entries` 共用 `_parse_entry`，保留 `Source`、`Dest` 的 XML 文本。空节点或缺失节点仍返回空字符串。保留 M5 的树解析入口、参数和标识字段清理、列表编号及索引转换。
- 新增 [test_m2_xt_whitespace.py](../../../../tests/contracts/io/test_m2_xt_whitespace.py)。覆盖文件与流式读取、XT 对 XT 译文导入、旧版迁移和未编辑发布。发布后通过 ElementTree 独立检查两个文本节点，涵盖普通空格、全角空格、制表符、换行和纯空白译文。

## 验证

修复前新增用例 5 项失败，2 项通过。修复后这 7 项通过。补充纯空白译文发布用例后，M2 的 8 项全部通过，计入定向回归的 72 项通过，另有 52 项未选中。两份 Python 文件的 Ruff 检查和格式检查通过，解析器的 Git 空白检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m2_xt_whitespace.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m2_xt_whitespace.py tests/contracts/io/test_m5_xt_snapshot.py tests/parser/test_xt_parser.py tests/writer/test_xt_xml_writer.py tests/contracts/io/test_m1_xml_publication.py tests/contracts/io/test_translation_import_policy.py tests/integration/publish/test_round_trip_fidelity.py -k 'xt'
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/parser/xt/xt_parser.py tests/contracts/io/test_m2_xt_whitespace.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/parser/xt/xt_parser.py tests/contracts/io/test_m2_xt_whitespace.py
git --no-optional-locks diff --check -- src/transbridge/parser/xt/xt_parser.py
```

## 兼容性与遗留

只有空白的 `Dest` 会保留为非空字符串，沿用适配器现有规则计为已翻译。无需迁移，历史数据中已裁剪的空白不会自动恢复。按分工未跑全库测试或全库 Ruff。M2 遗留项无。
