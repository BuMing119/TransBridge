# M5 · XT XML 词条与快照共用一次读取

2026-12-12 · [Translation I/O Kernel V2 · Story 04](../../../../plans/translation-io-kernel-v2/stories/story-04-esp-eet-xt-adapters.md)

## 问题与修复

XT 适配器读取字节并校验根节点后，文件解析器会重新打开同一路径。若文件在两次读取之间被替换，写回模板会保留旧内容，词条和定位键却来自新文件。

- 修改 `src/transbridge/application/io/xml_adapters/xt.py`。在 `XtXmlAdapter.parse` 中只解析一次来源路径并读取一次字节，将已校验的根节点交给解析器，使用同一份字节创建快照。保留取消检查、根节点校验和 `XT_PARSE_FAILED` 诊断。
- 修改 `src/transbridge/parser/xt/xt_parser.py`。新增 `XT_XmlParser.from_tree`，复用原有参数和词条提取逻辑，保存来源路径和写回所需的树。`from_file` 保持原签名并委托该方法。
- 新增 `tests/contracts/io/test_m5_xt_snapshot.py`。读取临时文件后立即换成另一份有效 XT，核对首份内容的路径、UTF-16LE 编码与 BOM、原文、译文和定位键。另覆盖文件入口与 `XTWriter` 往返、预取消、文件缺失、根节点错误和 XML 损坏。

## 验证

修复前首次运行新增用例，1 项失败、4 项通过。快照匹配首份字节，词条却为替换文件的 `Hello, traveler.`。修复后这 5 项均通过。补充文件入口往返用例后，定向回归共 32 项通过，21 项未选中，出现 3 条 SWIG 类型弃用警告。3 个 Python 文件的 Ruff 检查和格式检查通过，定向 Git 空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m5_xt_snapshot.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m5_xt_snapshot.py tests/parser/test_xt_parser.py tests/writer/test_xt_xml_writer.py tests/contracts/io/test_legacy_format_adapters.py tests/integration/publish/test_round_trip_fidelity.py -k 'xt or missing_or_ambiguous_locator'
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/io/xml_adapters/xt.py src/transbridge/parser/xt/xt_parser.py tests/contracts/io/test_m5_xt_snapshot.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/io/xml_adapters/xt.py src/transbridge/parser/xt/xt_parser.py tests/contracts/io/test_m5_xt_snapshot.py
git diff --check -- src/transbridge/application/io/xml_adapters/xt.py src/transbridge/parser/xt/xt_parser.py tests/contracts/io/test_m5_xt_snapshot.py
```

## 范围与遗留

单次读取限定于一次 `XtXmlAdapter.parse`。上层格式探测、写前来源校验和空白处理均未改动。按分工未运行全库测试或全库 Ruff。M5 遗留项无。
