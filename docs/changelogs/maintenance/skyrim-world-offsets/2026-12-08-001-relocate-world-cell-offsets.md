# Skyrim 插件写回时更新世界空间的 CELL 索引

2026-12-08 · maintenance / skyrim-world-offsets

翻译内嵌文本或重新压缩记录都可能移动外部单元。原写入器保留了旧的 `WRLD.OFST` 字节，发布校验只比较文本，导致输出可以通过校验却在游戏中指向错误位置。

## 改动

- 新增 `src/transbridge/parser/plugin/world_offsets.py`。按源文件的记录边界和所属世界空间确定已有表项对应的 CELL FormID，再根据输出中的实际位置回填相对 WRLD 起点的偏移。保留网格、空槽、扩展长度和记录压缩标志。有世界边界时校验单元坐标。对于回填后压缩长度改变的 WRLD，使用长度固定的 DEFLATE 存储块，再计算受影响的偏移。
- 更新 `src/transbridge/parser/plugin/binary_io.py`。序列化顶层 WRLD 组时执行重定位。源索引无效会中止重写，原本没有索引的世界空间继续使用原有结构。
- 更新 `src/transbridge/application/io/publish/plugin_fidelity.py`。发布前读取暂存插件，比较源与成品的索引表大小和每个非零槽位的 CELL 身份。独立回读发现不一致时返回 `WORLD_INDEX_MISMATCH`。
- 更新 `src/transbridge/application/io/plugin_write.py` 和 `src/transbridge/writer/plugin_writer.py`。同时写插件本体和 Strings 时先生成插件字节，避免索引错误导致配套文件提前替换。纯外部 Strings 写回保持原插件字节。
- 新增 `tests/integration/publish/test_world_offsets.py` 的 13 个用例，覆盖嵌套组、多世界、压缩、超长表、重复保存、损坏源索引、暂存产物索引丢失或错位，以及 Strings 写回。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/parser tests/writer tests/contracts/io tests/integration/publish tests/application/fomod/test_plugin_publishing.py -q -rs`：1,505 项通过，3 项跳过。其中 2 项缺少可选 EET 语料，1 项缺少 Windows 符号链接权限。
- `.venv/Scripts/ruff.exe check --no-cache src tests` 和 `.venv/Scripts/ruff.exe format --check --no-cache src tests` 均通过。
- 本地只读抽查 80 个游戏插件，解析了 116 张表、76,322 个非零槽位。另对其中 23 个带索引的插件进行内存重写，用独立的二进制读取逻辑逐槽比较输出与输入。45 个世界空间的 813 个非零槽位全部指向原 CELL，空槽也一致。
- 在一次单独的测试进程中绕过重定位和索引校验，4 个写回用例和 3 个产物损坏用例均按预期失败。

## 兼容性与验证边界

已有翻译项目无需迁移。曾由旧版导出且已有错位的插件，应从未损坏的源插件重新应用译文并导出。本次验证覆盖文件结构、索引语义和发布行为，未进行游戏内加载测试。
