# 从「打开工程」导入工程包

2026-12-01 · [开始中心启动 Hub，Story 06](../../../../plans/start-center-launch-hub/plan.md) · [FR28.6](../../../requirements.md)

用户收到 `.transbridge` 文件时，可以直接在「打开工程」窗口导入。此前这个位置的「选择工程文件…」打开的是本地数据库选择器，默认筛选 `project.sqlite3`。

## 变更

- [工程选择器](../../../../src/transbridge/ui/project_picker_dialog.py) 在左下角增加「导入工程包…」，空列表提示也包含工程包入口。手动定位数据库移入「更多选项」。取消文件选择会保留列表及选中行。
- [工程协调器](../../../../src/transbridge/ui/coordinators/project_coordinator.py) 将选中的包交给现有导入流程。按名称打开和手选数据库继续走本地工程打开流程。
- [工程包对话框](../../../../src/transbridge/ui/project_package_dialogs.py) 提供菜单和工程选择器共用的文件选择入口，并在导入成功后显示工程名及「稍后打开」「现在打开」两个按钮。
- [工程传输协调器](../../../../src/transbridge/ui/coordinators/project_transfer_coordinator.py) 使用导入时确定的名称展示结果，包括冲突时用户指定的副本名。「现在打开」走常规切换和保存确认，「稍后打开」保留当前工作上下文。
- [主窗口](../../../../src/transbridge/ui/main_window.py) 将导入成功信号接到[开始中心](../../../../src/transbridge/ui/shell/start_center_controller.py)的后台目录刷新，留在开始页时即可看到刚导入的工程。
- [界面回归测试](../../../../tests/ui/test_v2_project_transfer.py) 覆盖空列表导入、取消选包、导入名称、副本名称、两个完成按钮和开始页列表刷新；[存储集成测试](../../../../tests/integration/bootstrap/test_project_storage_composition.py) 改从「更多选项」验证本地数据库入口。
- [使用说明](../../../../README.md) 与 [FR28.6](../../../requirements.md) 更新了工程包和本地数据库的操作步骤。

## 验证

- `uv run --offline --no-sync --no-cache pytest tests/ui/test_v2_project_transfer.py tests/integration/bootstrap/test_project_storage_composition.py tests/ui/test_destructive_confirmation_defaults.py tests/ui/test_start_center_directory.py tests/ui/test_start_center_guided_project.py tests/ui/test_workbench_context_layout.py tests/ui/ux/test_current_user_journeys.py -q` 通过 109 项。
- `uv run --offline --no-sync --no-cache ruff check src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check src tests` 通过。
- 使用应用浅色主题离屏渲染两个实际窗口，检查列表、底部按钮和带工程名的确认文案。未运行全量 pytest。
