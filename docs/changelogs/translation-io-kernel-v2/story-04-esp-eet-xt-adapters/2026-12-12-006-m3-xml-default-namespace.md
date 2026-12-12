# M3 · XT 与 EET 默认 XML 命名空间

2026-12-12 · [Translation I/O Kernel V2 · Story 04](../../../../plans/translation-io-kernel-v2/stories/story-04-esp-eet-xt-adapters.md)

## 问题与修复

格式探测按根元素本地名识别 XML。原先的解析与回写只查找无命名空间的标签，两份单条样例仅添加默认命名空间后都返回成功且零条。混入 `xmlns=""` 的 EET 文件还可能误读其他记录。现在记录和字段按根元素的命名空间 URI 精确匹配，合法空根继续成功返回零条。

- 新增 `src/transbridge/parser/translation_xml_names.py`。`tag_namespace` 提取 ElementTree 展开名的限定部分，`xt_string_nodes` 和 `eet_record_nodes` 统一记录查找路径。
- 修改 `src/transbridge/parser/xt/xt_parser.py`。`from_tree` 和 `_parse_params` 共享参数提取，保留本地参数名。`_iter_entries` 核对父级 Content 和 String 的命名空间。`_parse_entry` 读取同一 URI 的字段，保留正文空白和未限定的 List、id 属性。
- 修改 `src/transbridge/parser/eet_parser.py`。`_from_root`、`EET_Entry.from_xml` 和 `eet_node_local_key` 按一致的命名空间读取记录、字段和定位键。
- 修改 `src/transbridge/application/io/xml_template.py`。模板索引、原译文读取和译文及状态更新使用限定名，缺少同一 URI 的译文节点时沿用 `SOURCE_TRANSLATION_NODE_MISSING`。
- 修改 `src/transbridge/application/io/xml_translation_import.py`。`xml_translation_proposals` 按根元素校验格式并查找记录和字段，保留原有 EET 直接子节点范围及匹配规则。
- 修改 `src/transbridge/writer/xt_xml_writer.py`。旧写入入口按展开名定位原文、索引和 Dest，精确匹配与回退匹配共享记录身份。
- 修改 `src/transbridge/writer/eet_xml_writer.py`。旧写入入口按展开名查找原文、字段类型、TRADUIT 和 STATUS。缺少可写 TRADUIT 时跳过该记录，避免误改状态或计为成功。
- 新增 `tests/contracts/io/test_m3_xml_namespace.py`。覆盖单条样例、空根、UTF-16、空白、探测、发布回读、导入、旧迁移、旧写入及外部同名节点隔离。

## 验证

首轮 20 项中 15 项失败，修复后这 20 项通过。补充样例一致性、旧入口缺失目标和回退匹配后，M3 共 26 项通过。相邻回归选中 184 项，45 项未选中。沙箱内 183 项通过，1 项在项目夹具创建 SQLite 硬链接时受阻，单独在沙箱外重跑通过。共 210 项通过，出现 3 条 SWIG 类型弃用警告。8 个相关 Python 文件的 Ruff 检查和格式检查通过，定向 Git 空白检查通过。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m3-01a26972/focused tests/contracts/io/test_m3_xml_namespace.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m3-01a26972/adjacent tests/contracts/io/test_m1_xml_publication.py tests/contracts/io/test_m2_xt_whitespace.py tests/contracts/io/test_m4_xml_encoding.py tests/contracts/io/test_m5_xt_snapshot.py tests/contracts/io/test_legacy_format_adapters.py tests/contracts/io/test_migration_import.py tests/contracts/io/test_translation_import_policy.py tests/parser/test_xt_parser.py tests/parser/test_eet_parser.py tests/writer/test_xt_xml_writer.py tests/writer/test_eet_xml_writer.py tests/writer/test_original_match_legacy_xml.py -k "xml or eet or xt or source_fingerprint or real_task_cancellation or missing_or_ambiguous_locator or damaged_source or gui_and_agent_delegate or converter_leaf_import or public_adapter_exports"
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m3-01a26972/agent tests/contracts/io/test_legacy_format_adapters.py::test_agent_eet_tool_preserves_source_snapshot_in_created_slot
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/parser/translation_xml_names.py src/transbridge/parser/xt/xt_parser.py src/transbridge/parser/eet_parser.py src/transbridge/application/io/xml_template.py src/transbridge/application/io/xml_translation_import.py src/transbridge/writer/xt_xml_writer.py src/transbridge/writer/eet_xml_writer.py tests/contracts/io/test_m3_xml_namespace.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache --diff src/transbridge/parser/translation_xml_names.py src/transbridge/parser/xt/xt_parser.py src/transbridge/parser/eet_parser.py src/transbridge/application/io/xml_template.py src/transbridge/application/io/xml_translation_import.py src/transbridge/writer/xt_xml_writer.py src/transbridge/writer/eet_xml_writer.py tests/contracts/io/test_m3_xml_namespace.py
git diff --check -- src/transbridge/parser/translation_xml_names.py src/transbridge/parser/xt/xt_parser.py src/transbridge/parser/eet_parser.py src/transbridge/application/io/xml_template.py src/transbridge/application/io/xml_translation_import.py src/transbridge/writer/xt_xml_writer.py src/transbridge/writer/eet_xml_writer.py tests/contracts/io/test_m3_xml_namespace.py
```

## 兼容性与遗留

命名空间 URI 保持一致，ElementTree 输出可能使用 `ns0` 等前缀。未注册全局命名空间，未修改编解码、源快照和索引格式。此前误读为空的来源需要从原始 XML 重新导入。按分工未跑全仓测试、全仓 Ruff 或真实服务联调。M3 遗留项无。
