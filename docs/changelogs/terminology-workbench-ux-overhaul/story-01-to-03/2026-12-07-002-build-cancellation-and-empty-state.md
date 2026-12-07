# 修复术语提取的停止目标、按钮启用时机和空项目首屏主按钮

2026-12-07 · [术语工作台 UX 重构 S01–S03](../../../../plans/terminology-workbench-ux-overhaul/plan.md)

## 变更

- `window.py` 分别跟踪提取进度卡和提取弹窗当前显示的任务。点击“停止”时按对应的运行 ID 查找任务引用。若进度早于提交确认，收到匹配的确认即启用按钮。其他提取任务的结束通知也不会收起当前卡片。
- `workflow_controller.py` 移除了进度卡到通用停止操作的连接，两个停止入口现由窗口统一绑定。
- `empty_onboarding.py` 将进度卡的停止按钮初始化为禁用。空项目的中央提取入口使用普通按钮样式，工具栏继续突出显示“提取术语…”。
- `test_task_cancellation_routing.py` 覆盖提取与报告交错上报、提交确认先于或晚于进度、其他提取任务结束，以及当前提取结束后收到迟到确认。
- `test_workflow_routes.py` 在空项目加载完成后枚举主窗口内所有可见按钮，验证工具栏提取入口是唯一主按钮。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/ui/tools/terminology/test_task_cancellation_routing.py tests/ui/tools/terminology/test_workflow_routes.py::test_first_use_explains_empty_result_and_hides_inapplicable_paging -q`：6 项通过。新增或扩展的断言已在修复前分别复现三个问题。
- `uv run --offline --no-sync --no-cache ruff check src tests`、`uv run --offline --no-sync --no-cache ruff format --check src tests` 均通过。
- `uv run --offline --no-sync --no-cache pytest tests/ui/tools/terminology tests/ui/foundation -q`：489 项通过，3 条 SWIG 类型弃用警告。
- `git -c core.safecrlf=false diff --check HEAD` 通过。

本次验证覆盖术语工作台和共享 UI 基础层。三个复现问题均已修复，无待办项。
