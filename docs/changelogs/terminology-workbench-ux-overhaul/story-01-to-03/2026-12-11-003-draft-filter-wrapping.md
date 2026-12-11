# 术语草稿筛选栏在窄窗口自动换行

2026-12-11 · [项目术语工作台 UX 重构](../../../../plans/terminology-workbench-ux-overhaul/plan.md) · S02 布局稳定性、S03 回归验证

## 问题与改动

“新增术语”加入单行筛选栏后，使用项目主题和 14 磅按钮字体时，草稿页最小宽度增至 610 像素。窗口无法继续收窄，底部批量操作也无法按预期折叠。

- 修改 `src/transbridge/ui/workbench/filter_flow_layout.py`。为 `FilterFlowLayout` 增加默认关闭的 `stretch_first` 选项。整行放得下时，首个控件使用剩余宽度。空间不足时按控件建议尺寸换行，保留原有控件和键盘顺序。
- 修改 `src/transbridge/ui/tools/terminology/term_filters.py`。草稿页的 `TermFilterBar` 启用上述布局，搜索框随可用空间伸展。生效术语页继续使用原有水平布局。
- 扩展 `tests/ui/test_selected_layout_shift.py`。新增 `test_draft_filters_wrap_and_return_to_one_row`，在标准和大字体配置下依次拉宽、收窄、再拉宽，检查六个控件均可见、无重叠、未超出筛选栏。原有多选操作菜单及表格位置断言保持不变。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/application/projects/test_dictionary_main_import.py tests/ui/test_selected_layout_shift.py::test_draft_filters_wrap_and_return_to_one_row tests/ui/test_selected_layout_shift.py::test_terminology_selection_keeps_table_rect -q --tb=line -p no:cacheprovider` 通过 17 项。
- 离屏 Qt 实测 14 磅按钮字体。请求宽度为 425 像素时，页面实际宽度为 469 像素，筛选栏分两行。恢复至 1,050 像素后回到单行。已检查控件截图和边界。
- `uv run --offline --no-sync --no-cache pytest tests/application/projects/test_dictionary_main_import.py tests/test_fomod_sqlite_dictionary.py tests/ui/test_dictionary_settings_page.py tests/ui/test_selected_layout_shift.py tests/ui/tools/terminology/test_effective_browsing.py -q --tb=line -p no:cacheprovider` 通过 61 项。
- 与[词典导入及 FOMOD 修复](../../translation-memory/story-14-to-18/2026-12-11-006-main-import-and-fomod-snapshot.md)共用最终联合回归和静态检查结果。1,441 项通过，8 条警告，完整命令见该记录。

## 遗留

首轮联合回归中，`tests/ui/tools/terminology/test_effective_browsing.py` 的 `test_real_window_full_search_and_refresh_preserve_page_and_filters` 连续翻页后曾读到 `Item 0400`，预期为 `Item 0500`。五文件复测及最终联合回归均通过，原因尚未确定。本次未调整分页逻辑，未重跑全仓 pytest。
