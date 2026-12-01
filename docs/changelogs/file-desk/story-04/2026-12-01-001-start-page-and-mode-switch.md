# 标准开始页与常驻模式切换

2026-12-01 · [文件工作台 S04](../../../../plans/file-desk/plan.md)

标准模式在有当前工程时提供「继续翻译」，首次使用时提供「从文件新建工程」。窗口顶栏负责在标准页面与文件翻译页之间切换。已有工程的数据格式和应用接口保持兼容。

## 开始页

- `ui/shell/start_center_landing.py` 重排当前工程、工程目录、新建和工具四处入口，移除旧的简易模式任务按钮。恢复失败、未保存修改和可继续的任务仍从这里访问。
- `ui/shell/start_center_projects.py` 把「打开已有工程」移到目录标题旁。目录项保留打开方式选择、不可用原因及删除操作，完整路径收在提示中。
- `ui/shell/start_center.py` 的视图状态增加当前来源摘要。`start_center_controller.py` 在返回开始页时重新读取当前工程和目录，保留正在编辑的建项表单。`ui/projection_types.py` 的 `active_source_name` 为两个模式解析同一个文件名。

## 模式与文件

- `ui/shell/workspace_mode_switch.py` 提供互斥的模式按钮。`navigation_rail.py` 的页面容器记住标准页面，原有账号控件移至共享顶栏。`progressive_menu_bar.py` 根据模式显示标准菜单，并在窄窗口收紧顶栏。
- `ui/main_window.py` 在普通启动时恢复模式偏好，显式工程和导入参数仍走原有启动路径。`ui/shell/file_desk_controller.py` 连接账号、顶栏、错误提示和文件页，使用工作区既有的 `last_session` 保存模式。首次启动和未知偏好均使用标准模式。
- `ui/shell/file_desk_view.py` 以「文件翻译」开头，移除页面内部的第二套模式与账号控件。源文件、参考文件和项目选择排在动作之前。`ui/foundation/control_visual_style.py`、`visual_style.py`、`task_visual_style.py` 分别调整顶栏、开始页和文件页的主题样式。
- `ui/workbench/translation_references.py` 按窗口、工程版本和文件保存本次会话的参考选择。`ui/shell/file_desk_actions.py` 与 `ui/coordinators/parse_coordinator.py` 复用选择和格式提示。显式拖入的文件优先，取消导入保留原选择。
- [FR28](../../../requirements.md#fr28开始中心启动-hub) 和 S04 计划同步记录了以上交互。

## 验证

- `test_file_desk_integration.py`、`test_file_desk_reference_modes.py` 和 `test_file_desk_view.py` 覆盖真实主窗口中的模式重启、恢复错误、返回原页、后台打开、绑定、参考文件双向预填及文件页布局。
- `test_start_center_guided_project.py`、`test_start_center_window_isolation.py`、`test_start_center_primary_contrast.py`、`test_start_center_responsive_layout.py` 和 `test_layout_stability.py` 验证首要操作、当前工程去重、多窗口、键盘焦点、主题及响应式布局。
- 定向使用 `uv run --offline --no-sync --no-cache pytest -q` 运行上述用例及建项、打开、迁移、菜单、协作、无障碍和工程传输回归，共 366 项通过。单独复验参考文件往返 1 项通过。全仓 `ruff check src tests`、`ruff format --check src tests` 和 `git diff --check` 通过。
- 用隔离工程库和示例插件打开真实 Qt 主窗口，核对首次使用、三个本地工程、同一 ESP 及参考 XML 的模式往返。在 1220×740 截取两种模式；在 930×620 验证明暗主题及模式返回。协作测试使用离线替身，本轮未进行在线同步、全量 pytest 或安装包发布。
