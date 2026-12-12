# M4 · XT 与 EET 的 XML 未知编码诊断

2026-12-12 · [Translation I/O Kernel V2 · Story 04](../../../../plans/translation-io-kernel-v2/stories/story-04-esp-eet-xt-adapters.md) · [Story 01 格式目录](../../../../plans/translation-io-kernel-v2/stories/story-01-io-contracts-format-catalog.md)

## 问题与修复

XML 声明使用未知编码时，ElementTree 会抛出 `LookupError`。自动探测、显式选择格式后的解析和译文导入都可能中断。当前运行环境对 GBK 等不支持的多字节编码还会抛出 `ValueError`。

- 修改 `src/transbridge/application/io/catalog.py`。在 `_xml_root` 的前缀探测中处理这两种编码异常。无法读取根节点时不提供 XML 格式证据，保留原有显式提示和冲突判断。
- 新增 `src/transbridge/application/io/xml_parsing.py`。在 `parse_xml_root` 的 `ET.fromstring` 调用处将 `LookupError` 转为 `ET.ParseError` 的子类 `UnknownXmlEncodingError`，保留原始异常链。该范围避开后续词条处理中的键和索引查找。
- 修改 `src/transbridge/application/io/xml_adapters/translation_xml.py`。`xml_probe` 复用根节点解析并处理 `ValueError`。不可读的文档返回 `UNSUPPORTED`，默认目录无其他证据和提示时返回 `FORMAT_UNSUPPORTED`。
- 修改 `src/transbridge/application/io/xml_adapters/xt.py`。仅将 `XtXmlAdapter.parse` 的根节点读取接入共享解析，保留 M5 的 `from_tree` 和既有 `XT_PARSE_FAILED` 诊断。
- 修改 `src/transbridge/application/io/xml_adapters/eet.py`。`EetXmlAdapter.parse_bytes` 通过共享解析将未知编码纳入 `EET_PARSE_FAILED`。两种格式解析失败均不返回词条或快照。
- 修改 `src/transbridge/application/io/xml_translation_import.py`。`xml_translation_proposals` 复用相同的根节点解析，使显式选择 XML 格式的导入走既有 `IMPORT_XML_INVALID` 错误路径。
- 新增 `tests/contracts/io/test_m4_xml_encoding.py`。使用两种格式的现有夹具验证正常 UTF-8、未知编码、GBK、非法声明、自动探测、显式格式选择及译文导入。

## 验证

首轮 12 项用例中 8 项失败。修复探测后，剩余 4 项在两种格式的解析和导入中复现 `LookupError`。最终 M4 独立用例 16 项全部通过。包含这 16 项的定向回归共 69 项通过，72 项未选中，出现 3 条 SWIG 类型弃用警告。7 个 Python 文件的 Ruff 检查和格式检查通过，定向 Git 空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m4_xml_encoding.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m4_xml_encoding.py tests/contracts/io/test_catalog.py tests/contracts/io/test_m5_xt_snapshot.py tests/contracts/io/test_legacy_format_adapters.py tests/contracts/io/test_open_translation_file.py tests/contracts/io/test_translation_import_policy.py -k 'xml or test_catalog or test_m5_xt_snapshot or damaged_source or eet_utf8_bom or gui_and_agent_delegate'
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/io/catalog.py src/transbridge/application/io/xml_parsing.py src/transbridge/application/io/xml_adapters/translation_xml.py src/transbridge/application/io/xml_adapters/xt.py src/transbridge/application/io/xml_adapters/eet.py src/transbridge/application/io/xml_translation_import.py tests/contracts/io/test_m4_xml_encoding.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/io/catalog.py src/transbridge/application/io/xml_parsing.py src/transbridge/application/io/xml_adapters/translation_xml.py src/transbridge/application/io/xml_adapters/xt.py src/transbridge/application/io/xml_adapters/eet.py src/transbridge/application/io/xml_translation_import.py tests/contracts/io/test_m4_xml_encoding.py
git diff --check -- src/transbridge/application/io/catalog.py src/transbridge/application/io/xml_parsing.py src/transbridge/application/io/xml_adapters/translation_xml.py src/transbridge/application/io/xml_adapters/xt.py src/transbridge/application/io/xml_adapters/eet.py src/transbridge/application/io/xml_translation_import.py tests/contracts/io/test_m4_xml_encoding.py
```

## 范围与遗留

保留原有诊断码和格式提示语义，无需迁移。未增加编码支持或猜测编码。按分工未运行全仓测试、全仓 Ruff 或真实服务联调。M4 遗留项无。
