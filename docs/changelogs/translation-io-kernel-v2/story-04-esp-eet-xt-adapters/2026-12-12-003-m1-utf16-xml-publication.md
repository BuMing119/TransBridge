# M1 · XT 与 EET 的 UTF-16 XML 发布回读

2026-12-12 · [Translation I/O Kernel V2 · Story 04](../../../../plans/translation-io-kernel-v2/stories/story-04-esp-eet-xt-adapters.md)

## 问题与修复

ElementTree 将源快照的 Python 编码名 `utf-16-le` 或 `utf-16-be` 写进 XML 声明。发布时 Expat 拒绝该声明，暂存文件在结构校验阶段报 `STRUCTURE_VALIDATION_FAILED`，即使译文未修改也无法发布。

- 修改 `src/transbridge/application/io/xml_template.py`。在 `TranslationXmlTemplate.write_to` 中按快照字节序分别编码声明和正文。带 BOM 时保留原 BOM 并声明 `UTF-16`，无 BOM 时通过 `_UTF16_XML_NAMES` 声明 `UTF-16LE` 或 `UTF-16BE`。其他编码沿用已有序列化逻辑。读入端与发布校验规则保持原样。
- 新增 `tests/contracts/io/test_m1_xml_publication.py`。通过 `PublishCoordinator` 和 `FormatRoundTripValidator` 发布 XT、EET 夹具，覆盖 LE、BE、有无 BOM 及译文改动与否。检查输出字节前缀、XML 声明、回读编码、词条身份、原文与译文，并以 UTF-8 有无 BOM 和 CP1252 作为对照。

## 验证

修复前新增测试中 16 项 UTF-16 用例在发布结构校验阶段失败，12 项对照通过。修复后新增 28 项、既有合同测试 11 项、XML 发布集成测试 8 项全部通过，共 47 项。既有合同测试报告 3 条 SWIG 类型弃用警告。两个 Python 文件的 Ruff 检查、格式检查和模板差异空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m1_xml_publication.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider `
    tests/contracts/io/test_legacy_format_adapters.py::test_xml_adapter_real_parse_modify_write_reparse_chain `
    tests/contracts/io/test_legacy_format_adapters.py::test_eet_utf8_bom_is_preserved_on_staged_write `
    tests/contracts/io/test_legacy_format_adapters.py::test_xml_write_rejects_entry_from_another_source_namespace `
    tests/contracts/io/test_write_recovery.py::test_locked_empty_xml_keeps_source_translation_and_status_through_publication `
    tests/contracts/io/test_hydrated_write_operation.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/integration/publish/test_round_trip_fidelity.py -k 'not paratranz'
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/io/xml_template.py tests/contracts/io/test_m1_xml_publication.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/io/xml_template.py tests/contracts/io/test_m1_xml_publication.py
git diff --check -- src/transbridge/application/io/xml_template.py
```

## 范围与遗留

按分工只运行定向测试和 Ruff，未运行全仓检查或外部编辑器联调。M1 遗留项无。
