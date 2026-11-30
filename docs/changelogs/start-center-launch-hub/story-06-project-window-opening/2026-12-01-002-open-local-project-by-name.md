# 按名称打开本地工程

记录日期为 2026-12-01，归入 [start-center-launch-hub 的 Story 06](../../../../plans/start-center-launch-hub/plan.md)。对应 [FR28.6 工程打开方式与可见进度](../../../requirements.md)。

从工作台点「打开工程…」原先会直接显示存储目录。目录名使用工程 ID，用户很难认出要打开的工程。现在默认列表展示工程名，并标出本窗口的当前工程。已有工程沿用原有存储格式。

## 实现与测试

- 新增 [ProjectPickerDialog](../../../../src/transbridge/ui/project_picker_dialog.py)，在后台读取工程目录并按名称展示。用户可以按回车或点「打开」选择工程。空目录、目录读取失败和不可用条目各有提示。「选择工程文件…」保留手动定位入口，取消后可继续在列表中选择。
- 修改 [ProjectCoordinator.open_project](../../../../src/transbridge/ui/coordinators/project_coordinator.py)，将选中的路径交给已有的 `open_project_path`，由原有切换流程处理未保存的修改。
- 更新 [工程存储集成测试](../../../../tests/integration/bootstrap/test_project_storage_composition.py)。测试创建两个本地工程，核对列表名称和当前工程标记，并分别通过键盘选名、手动选文件打开目标工程。文件选择取消时也检查列表仍然可用。

## 文档补录

- [README](../../../../README.md) 增加工作台操作步骤，[FR28.6](../../../requirements.md) 补充两个入口共用的选择器及其取消行为。
- [AGENTS.md](../../../../AGENTS.md) 记录修改授权范围。收到截图或「看看」时先只读分析，收到明确修改指令后才编辑对应文件。
- [变更日志索引](../../INDEX.md) 增加本条记录。

## 实现阶段的验证

- `uv run --offline --no-sync --no-cache pytest tests/integration/bootstrap/test_project_storage_composition.py tests/ui/test_start_center_guided_project.py tests/ui/test_workbench_context_layout.py tests/ui/test_start_center_directory.py -q` 通过 46 项测试。
- `uv run --offline --no-sync --no-cache ruff check src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check src tests` 均通过。
- 使用应用浅色主题完成 Qt 离屏渲染，检查了名称、当前工程标记、选中行和底部按钮。

本次仅补录文档。以上结果来自上轮实现验证，全量测试未运行。
