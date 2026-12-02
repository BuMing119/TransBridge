# 修正阅读顺序测试中助手首次填写译文的状态预期

2026-12-03 · paratranz-categorized-upload · S28 纯插件对话阅读布局 · 006

## 修改

修改 `test_query_edit_and_navigation_keep_identity_after_reading_sort`。它用稳定标识编辑一条显示位置已经改变的词条。旧断言要求所有词条都保留原状态，导致目标首次填入非空译文时在阶段检查处失败，后续导航断言无法执行。[排序与导航测试](../../../../tests/ui/test_dialogue_order_assistant.py) · [用例最初归属](2026-10-30-003-dialogue-order-performance.md)

现在先确认目标为 `STAGE_UNTRANSLATED`，写入后分别核对目标的译文和 `STAGE_TRANSLATED`，以及其他词条原有的译文和状态。用例继续校验来源顺序、原文、上下文、元数据，以及导航后选中的词条身份和显示行。本次仅修改测试，预期依据为工作台与助手共用的编辑规则。[编辑规则记录](../../assistant-shared-business-tools/story-02/2026-11-22-002-workbench-entry-edits.md)

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/ui/test_dialogue_order_assistant.py tests/smart_assistant/test_workbench_edit_parity.py -q --tb=short`：6 项通过，包含排序后定位和桌面、助手编辑一致性检查。
- `uv run --offline --no-sync --no-cache pytest tests/ui -q -k 'paratranz or dialogue or record_fields' --tb=short`：修正前 566 项通过、此用例失败；修正后 567 项全部通过。
- `uv run --offline --no-sync --no-cache ruff check src tests`、`uv run --offline --no-sync --no-cache ruff format --check src tests` 和 `git diff --check -- tests/ui/test_dialogue_order_assistant.py` 均通过。

遗留项：无。

