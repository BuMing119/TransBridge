# 修复 ParaTranz 文件跳转、词条翻页和术语搜索

2026-12-03 · paratranz-panel-ui-polish · S02 分页、S03 文件跳转与术语搜索 · 002

## 修改

- 文件页刷新后可能先于词条页看到新文件。新增 `FilesTab.file_name`，并修改 `ParaTranzWidget._open_file_strings`，让跳转同时取得被双击文件的 ID 和显示名称。[文件页](../../../../src/transbridge/ui/paratranz/files_tab.py) · [页面跳转](../../../../src/transbridge/ui/paratranz/widget.py)
- 修改 `StringsTab.filter_by_file`，移除等待下一次文件列表回调的待选 ID。`_select_file` 会把缺失文件补入下拉框，跳转随即从第 1 页查询；文件列表稍后返回时按 ID 恢复选项。`_change_page` 按已加载或正在执行的查询计算前后页，手输页码通过“查询”提交。[词条页](../../../../src/transbridge/ui/paratranz/strings_tab.py)
- 修改 `TermsTab.load_terms`，翻页沿用已提交的搜索词。用户可在输入框中起草新词，按回车后从第 1 页查询；清空已生效的搜索仍恢复全部术语。[术语页](../../../../src/transbridge/ui/paratranz/terms_tab.py)
- 扩展文件双击、词条翻页和术语搜索测试。覆盖下拉列表已经返回或仍在加载、旧词条结果晚于新结果返回、页码框中输入 8 后点击“下一页”，以及输入新关键词后直接翻页。[面板交互回归](../../../../tests/ui/test_paratranz_panel_polish.py)

## 验证

以下离屏命令覆盖本次面板修复及同期编辑器变更，64 项通过。文件与词条请求使用测试替身。

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_paratranz_panel_polish.py tests/ui/test_paratranz_secondary_state.py tests/ui/test_dialogue_continuous_review.py tests/ui/test_record_fields_view.py -q --tb=short
```

遗留项：无。

