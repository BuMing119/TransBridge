# M1 · 无 BOM 且无声明的 UTF-16 XML 保真

2026-12-12 · [Translation I/O Kernel V2 · Story 04](../../../../plans/translation-io-kernel-v2/stories/story-04-esp-eet-xt-adapters.md) · 补充 [M1 发布回读](2026-12-12-003-m1-utf16-xml-publication.md)

- 修改 `src/transbridge/application/io/xml_adapters/translation_xml.py` 的 `_xml_encoding`。此前按 `<?` 识别无 BOM 的 UTF-16，省略声明时快照误记为 UTF-8。现在根据首个 `<` 或 XML 空白字符与零字节的顺序区分 LE、BE，保留 BOM 的优先级。
- 扩充 `tests/contracts/io/test_m1_xml_publication.py`。核对 XT、EET 输入快照与发布字节，补测无声明、有前导空白以及 UTF-8 对照，覆盖修改和未修改译文。

修复前 16 项失败、32 项通过。修复后 M1 的 48 项和 M4、M5 的 22 项全部通过。定向 Ruff、格式和差异空白检查通过。按分工未跑全仓检查。遗留项无。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m1_xml_publication.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/contracts/io/test_m1_xml_publication.py tests/contracts/io/test_m4_xml_encoding.py tests/contracts/io/test_m5_xt_snapshot.py
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/application/io/xml_adapters/translation_xml.py tests/contracts/io/test_m1_xml_publication.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/application/io/xml_adapters/translation_xml.py tests/contracts/io/test_m1_xml_publication.py
git diff --check -- src/transbridge/application/io/xml_adapters/translation_xml.py tests/contracts/io/test_m1_xml_publication.py
```
