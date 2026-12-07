# 固定词典追加目标并修复警告显示时机

2026-12-07 · Epic `translation-memory` · S16 主库管理、S17 词典查询。[实施计划](../../../../plans/translation-memory/plan.md)

- `ui/settings/dictionary_page.py` 将所选主库所在的分区传给追加窗口。主库列表首次可见时才读取。隐藏期间的刷新延后执行，仍属于当前范围的后台错误会在返回词典页时提示。
- `ui/settings/dictionary_import_dialog.py` 在打开追加窗口时绑定目标库，展示库名、游戏和语言方向。提交沿用该库的目录和分区，避免语言切换导致译文写入同名的另一主库。
- `ui/tools/dictionary_lookup.py` 合并重复的读取成功回调。成功加载词典会清除上一次警告记录，之后再遇到读取错误时可以重新提示。
- `tests/ui/test_dictionary_settings_page.py` 覆盖追加期间切换目标语言，以及后台读取失败时设置页已经切走的情形。`tests/test_translation_memory_gui.py` 检查连续读取“坏、坏、好、坏”时，累计弹窗次数为 1、1、1、2。

## 验证

- `uv run --offline --no-sync --no-cache pytest -q tests/ui/test_dictionary_settings_page.py tests/test_translation_memory_gui.py` 通过 12 项。扩展运行词典、设置、搜索、FOMOD、I/O 及相关桌面工作流，共 472 项通过。
- 使用临时 Schema v3 数据库打开实际设置对话框，在外观页观察到 0 次词典警告，首次进入翻译词典页后观察到 1 次。
- `ruff check --no-cache src tests`、`ruff format --check --no-cache src tests` 和 `git diff --check` 均通过。本次验证范围为受影响用例，未运行全仓 pytest。
