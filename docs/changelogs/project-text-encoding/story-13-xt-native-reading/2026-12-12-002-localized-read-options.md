# H1 配套 Strings 后缀与解码语言

2026-12-12 · [project-text-encoding / S13](../../../../plans/project-text-encoding/plan.md) · [FR33.2](../../../requirements/project-text-encoding.md) · [ADR-055](../../../adr/055-project-text-encoding.md)

- 修改 `src/transbridge/parser/plugin_parser.py` 中的 `PluginParser.parse_plugin`。查找配套 Strings 时完整传递已确定的读取设置。先前显式英语解码恰好等于默认值时会省略，导致 Japanese 后缀再次决定码页，将 `20°` 误读成 `20ｰ`。
- 修改 `tests/parser/test_localized_capture_boundaries.py`，覆盖多语言并存、单独 Japanese、显式选择、缺省及解码语言与后缀不同的情况，同时核对插件词条和配套快照。

文件选择规则保持不变。未指定 `language` 时按 English 查找，只有 Japanese 文件时须明确选择 Japanese。工程源语言控制读取编码。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/parser/test_localized_capture_boundaries.py tests/parser/test_localized_resource_capture.py tests/parser/test_localized_variant_identity.py tests/parser/test_plugin_text_encoding.py tests/contracts/io/test_localized_strings_adapter.py tests/contracts/io/test_localized_hydrated_publication.py tests/application/projects/test_project_text_encoding.py tests/integration/publish/test_project_text_encoding_publish.py tests/integration/publish/test_bsa_localized_write.py -q --tb=short
```

186 项通过。使用合成插件、松散文件及 BSA 用例，未在游戏内验证。本项无遗留问题。
