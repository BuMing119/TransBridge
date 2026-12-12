# M2 补充 · XT 原文和译文保留回车字符引用

2026-12-12 · [文件解析](../../../../plans/file-parsing/plan.md) · [Story 05 · XT XML 解析](../../../../plans/file-parsing/stories/story-05-xt-parser.md) · [首尾空白修复](2026-12-12-001-m2-xt-whitespace.md)

## 复现与修复

XT 的 `&#13;` 和 `&#13;&#10;` 解析后分别是 CR 和 CRLF。ElementTree 写出裸回车，再次解析时 XML 换行规范化会改变正文。原样发布因此返回 `FIDELITY_MISMATCH`，旧版写出和工程快照重建也会丢失回车。

- 新增 [writer/translation_xml.py](../../../../src/transbridge/writer/translation_xml.py)。`serialize_xml_fragment` 先让 ElementTree 转义文本，再将 Unicode 字符串中的回车写为 `&#13;`。字面文本 `&amp;#13;` 保持原意。`serialize_translation_xml` 沿用 M1 的 UTF-16 声明、字节序和 BOM 规则，最后按目标编码写出，避免跨 UTF-16 码元替换字节。
- 修改 [application/io/xml_template.py](../../../../src/transbridge/application/io/xml_template.py) 的 `TranslationXmlTemplate.write_to` 和 [writer/xt_xml_writer.py](../../../../src/transbridge/writer/xt_xml_writer.py) 的 `XTWriter.write`，共用文档序列化函数。发布使用快照编码，旧版 XT 入口仍写 UTF-8。沿用 M3 的命名空间定位规则。
- 修改 [application/projects/translation_templates.py](../../../../src/transbridge/application/projects/translation_templates.py)。`extract_xml_records` 和 `rebuild_xml` 复用片段序列化函数。旧工程中的 XML 片段可能含裸回车，重建时在解析片段前先恢复引用，直到不再支持这类旧记录。对 CP1252 无法直接表示的字符按 XML 字符引用写出，避免工程重开时发生 `UnicodeEncodeError`。
- 扩充 [test_m2_xt_whitespace.py](../../../../tests/contracts/io/test_m2_xt_whitespace.py)。新增 16 项回归，覆盖未编辑和编辑后发布、旧版 XT 写出、新旧工程记录、UTF-16 大小端及有无 BOM、CP1252、跨码元字节组合、字面转义和其他命名空间的同名节点。

## 验证

第一批 14 项在修复前全部失败，含 10 项发布校验失败。修复后全部通过。临时工程复测发现 CP1252 无法重建已转义的中文与表情，追加的 2 项在补齐字符引用编码前均失败。

最终 XML 定向回归 146 项通过，4 项未选中，含 M2 全部 24 项。首次运行时 FAISS 加载曾输出 Windows 异常信息，进程退出码为 0，独立重跑未再出现。工程创建和重开回归另有 11 项通过。两组各报告 3 条 SWIG 类型弃用警告。5 份 Python 文件的 Ruff 检查和格式检查通过，Git 空白检查通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m2_xt_whitespace.py -k cr_references
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m2_xt_whitespace.py -k "cr_references and cp1252"
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m2_xt_whitespace.py tests/contracts/io/test_m1_xml_publication.py tests/contracts/io/test_m3_xml_namespace.py tests/contracts/io/test_m4_xml_encoding.py tests/contracts/io/test_m5_xt_snapshot.py tests/parser/test_xt_parser.py tests/writer/test_xt_xml_writer.py tests/integration/publish/test_round_trip_fidelity.py -k 'xt or xml'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/persistence/project_store/test_exchange_fidelity.py::test_reopened_xml_exports_duplicate_text_in_order_and_preserves_native_fields tests/persistence/v2/test_project_provisioning_xml.py::test_xml_migration_creates_and_reopens_with_preserved_translation
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/writer/translation_xml.py src/transbridge/application/io/xml_template.py src/transbridge/application/projects/translation_templates.py src/transbridge/writer/xt_xml_writer.py tests/contracts/io/test_m2_xt_whitespace.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/writer/translation_xml.py src/transbridge/application/io/xml_template.py src/transbridge/application/projects/translation_templates.py src/transbridge/writer/xt_xml_writer.py tests/contracts/io/test_m2_xt_whitespace.py
git --no-optional-locks diff --check -- src/transbridge/writer/translation_xml.py src/transbridge/application/io/xml_template.py src/transbridge/application/projects/translation_templates.py src/transbridge/writer/xt_xml_writer.py tests/contracts/io/test_m2_xt_whitespace.py
```

另用 `uv run --offline --no-sync --no-cache python -B -` 在独立临时目录运行 `_reopen_after_edits` 与 `_publish`。删除临时原件后，重开工程并核验来源快照和发布文件。UTF-8、带 BOM 的 UTF-16LE、无 BOM 的 UTF-16BE 和 CP1252 均逐字符通过。沙箱拒绝临时数据库硬链接，涉及建项的检查在授权环境下完成。

## 兼容性与遗留

无需迁移。保留的是 XML 解析出的正文字符，已在历史数据中转成 LF 的回车无法推断还原。按分工未跑全库测试或全库 Ruff。M2 补充遗留项无。
