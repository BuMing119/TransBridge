# 工作台 QA 第三批修复

2026-12-02 · maintenance/ui-workflow-chain-closure · 基线 `cd518331`

- **同名主来源**。`provisioning_sources.py` 在建项前校验主来源文件名，保留原版与迁移汉化的同名配对。`source_names.py` 从已保存及待保存的来源信息取得实际文件名，`bootstrap/persistence.py` 提供元数据读取入口。`source_commands.py` 拒绝追加同名主来源，拖放和打开文件入口展示「工程 → 更新源文件…」指引。`project_store/source_updates.py` 在读取更新预览时取得来源元数据，`projects/source_update.py` 按本批更新后的文件名检查冲突。旧工程可原名更新，批量更新可使用同批释放的名字。测试涉及 `test_provisioning.py`、`test_source_commands.py`、`test_source_update.py`、`test_batch_source_update.py`、`test_plugin_drop_workflow.py` 和 `test_open_file_workflow.py`。
- **简易模式进度统计**。`file_desk_controller.py` 按集合及修订号保存成功或失败结果、合并重复请求并忽略过期回调。`start_center_directory.py` 单独传递读取进度的失败原因。`file_desk_view.py` 显示原因与「重新统计」按钮。`test_file_desk_integration.py` 计数验证多次刷新只统计一次、手动重试、修订变化和切换来源后的迟到回调。
- **关于窗口许可文本**。`about_info.py` 区分源码、wheel 和冻结环境。`test_help_and_about.py` 覆盖同目录有 Python 许可证、两种 wheel 元数据布局及冻结版查找顺序。离线构建实际 wheel 并解包后，解析出的 LICENSE、NOTICE 均与仓库原件逐字节相同。冻结版使用模拟安装目录验证。
- **布局与进度断言**。`test_long_text_window_layout.py` 使用当前上传状态控件，在 720、850、1,200 像素宽度下验证长名称、路径和错误文本。`test_ai_task_presentation.py` 同时核对各阶段的来源计数、窗口状态和进度条，包括单来源校对 1,371 条。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest -q -o addopts= --disable-warnings --tb=short tests/application/projects tests/persistence/project_store tests/persistence/v2/test_project_provisioning_multiple_sources.py tests/application/categorized_upload/test_source_paths.py tests/application/categorized_upload/test_planning.py
uv run --offline --no-sync --no-cache pytest -q -o addopts= --disable-warnings --tb=short tests/ui/test_help_and_about.py tests/ui/test_long_text_window_layout.py tests/ui/tools/test_ai_task_presentation.py tests/ui/test_open_file_workflow.py tests/ui/test_plugin_drop_workflow.py tests/ui/test_start_center_directory.py tests/ui/test_file_desk_view.py tests/ui/test_file_desk_integration.py
uv run ruff check src tests
uv run ruff format --check src tests
git diff --check
```

应用与持久层组 468 项通过。1 项目录符号链接用例因 Windows 缺少创建符号链接权限跳过。界面组 107 项通过。第 14 项的五个用例逐一运行和五项合跑均通过。全库 Ruff 检查、格式检查及 Git 空白检查通过。未运行全仓 pytest。
