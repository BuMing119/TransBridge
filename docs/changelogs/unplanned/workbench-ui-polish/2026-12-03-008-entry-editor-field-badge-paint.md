# 修复词条编辑器字段徽章的文字重影

2026-12-03 · unplanned/workbench-ui-polish · 词条编辑器上下文字段表 · 008

## 修改

- 修改两个上下文字段表共用的 `ContextTableStageDelegate.paint`。原先清空样式选项中的字段文字后，基类绘制时会从模型重新取回文字，半透明徽章下仍有一层字。现在直接用控件样式绘制准备好的单元格，再单独绘制字段徽章；原文、译文继续交给控件样式绘制。[字段表委托](../../../../src/transbridge/ui/dialogue/table_delegate.py)
- 新增 `test_field_text_is_drawn_only_by_the_badge`，用 Qt 代理样式记录单元格绘制收到的文字。修复前底层收到了字段名 `INFO:NAM1`，修复后字段列为空，原文列仍收到 `Original`。[绘制回归](../../../../tests/ui/test_record_fields_view.py)

## 验证

`uv run --offline --no-sync --no-cache pytest tests/ui/test_paratranz_panel_polish.py tests/ui/test_paratranz_secondary_state.py tests/ui/test_dialogue_continuous_review.py tests/ui/test_record_fields_view.py -q --tb=short` 通过 64 项，包含新增的绘制回归及已有的明暗主题像素检查。

遗留项：无。

