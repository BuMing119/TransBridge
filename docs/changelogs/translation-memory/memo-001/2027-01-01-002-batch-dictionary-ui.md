# MEMO-001 批量存入词典的配对操作与提示

2027-01-01 · Epic `translation-memory` · [批量存入个人库](../../../requirements/dictionary-ux-overhaul.md#memo-001) · [首次交付](2027-01-01-001-batch-personal-dictionary.md)

用户可以在表格中直接选择、改换和核对文件。移除常驻操作说明，空列表显示拖放入口，选中异常行才显示对应原因。依然默认保留个人库中的译文，主库和数据库结构不变。

## 本轮变更

以下源文件路径相对于 `src/transbridge/`。

| 文件 | 变更与目的 |
| --- | --- |
| `ui/dictionary_batch/dialog.py` | 调整弹窗的游戏和语言显示、空列表、保留或覆盖选项、结果列及统计。隐藏正常配对行的详情，悬停仍能查看路径。 |
| `ui/dictionary_batch/inputs.py` | 新增原文与译文菜单。区分翻译文件、已汉化插件、Strings 文件夹和普通文件夹，提供按完整路径选择插件的菜单。 |
| `ui/dictionary_batch/file_cells.py` | 新增文件列委托，绘制可点击的浏览和下拉按钮，避免每行创建控件。 |
| `ui/dictionary_batch/model.py` | 区分缺少原文、多个匹配、文件信息冲突和无法读取等状态，显示图标、结果和简明提示。 |
| `application/projects/dictionary_batch/models.py` | 为配对结果增加候选路径和问题类型，界面无需分析提示文字。 |
| `application/projects/dictionary_batch/pairing.py` | 返回歧义文件的候选路径，保留用户手动确认，文件读取异常记入日志。 |
| `application/projects/dictionary_batch/scan.py` | 重扫时保留已有行及用户指定的 Strings 文件夹，避免将其当作普通文件夹展开。 |
| `application/projects/dictionary_batch/parse.py` | 为插件读取、空译文、匹配失败和缺失 Strings 文件提供用户可读的提示。 |
| `application/projects/dictionary_batch/service.py` | 按错误类型提供失败原因，避免在结果中展示异常字符串与内部代码。 |
| `tests/ui/test_dictionary_batch_dialog.py` | 更新菜单、覆盖选项和状态断言，新增鼠标点选同名插件、Strings 文件夹重扫与损坏文件提示验证。 |
| `tests/application/projects/test_dictionary_batch.py` | 验证 XML 解析错误保留在日志，界面仅显示修复建议。 |
| `docs/changelogs/INDEX.md` | 增加本次记录的入口。 |

## 验证和边界

- `uv run --offline --no-sync --no-cache pytest tests/ui/test_dictionary_batch_dialog.py tests/application/projects/test_dictionary_batch.py tests/application/projects/test_dictionary_batch_pairing.py tests/application/projects/test_dictionary_batch_parse.py -q --tb=short` 通过 57 项。
- 复跑[首次交付中的完整回归命令](2027-01-01-001-batch-personal-dictionary.md#验证)，390 项通过，1 项因 Windows 缺少创建目录符号链接的权限跳过。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 均通过，格式检查覆盖 3,391 个文件。
- PyQt6 离屏检查浅色和深色主题下的空列表、正常配对、缺少原文、多个匹配与结果展示。将下拉箭头换为项目图标以避免字体缺字。未在可见桌面人工点击，未运行全仓 pytest。
