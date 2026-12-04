# 修复历史搜索、模型设置的键盘操作和面板关闭测试

2026-12-05 · unplanned/smart-assistant-ui-unification · 002

- `history_navigation.py` 将 Esc 快捷键的范围扩大到当前窗口。历史搜索展开时，即使焦点离开搜索栏，也能关闭搜索并保留阅读位置。
- `panel_header.py` 让可打开设置的模型徽章接受 Tab 焦点，显示焦点边框，并响应回车、数字键盘回车和空格。
- `test_visual_hierarchy.py` 检查 Tab 能切回徽章、三种按键各触发一次设置，以及入口禁用时不响应空格。
- `test_chat_bindings.py` 为绕过构造函数的关闭测试补齐初始焦点状态，让该用例能够执行到关闭与释放资源的断言。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant tests/ui/foundation tests/ui/test_assistant_project_navigation.py -q --tb=line` 通过 684 项，离屏环境跳过 12 项原生窗口测试。
- 设置 `QT_QPA_PLATFORM=windows` 后运行 `uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_window_native_interaction.py -q --tb=line`，上述 12 项全部通过。
- `ruff check src tests` 和 `ruff format --check src tests` 均通过。

本次三个问题均已通过回归验证。
