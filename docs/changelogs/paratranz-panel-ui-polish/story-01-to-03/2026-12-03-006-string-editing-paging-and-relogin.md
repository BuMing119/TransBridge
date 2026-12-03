# 修复词条草稿撤销、筛选分页和重新登录后的查询恢复

2026-12-03 · paratranz-panel-ui-polish / story-01-to-03

## 词条详情和列表

- 「代入原文」现在是一笔可撤销的编辑，按一次 Ctrl+Z 即可恢复未保存的译文。筛选后若当前词条仍被选中，徽章会显示编辑器里的待保存状态。「复制 Key」会完整保留键名两端的空白。[详情弹窗](../../../../src/transbridge/ui/paratranz/string_detail_dialog.py) · [编辑与导航回归测试](../../../../tests/ui/test_string_detail_navigation.py)
- 表头菜单关闭后，Qt 会释放菜单及关联动作。用回车切换列或用 Esc 关闭菜单后再次打开，菜单会反映当前列的可见性。[表头菜单](../../../../src/transbridge/ui/paratranz/_strings_common.py) · [菜单生命周期测试](../../../../tests/ui/test_paratranz_panel_polish.py)

## 筛选和分页

- 文件或状态筛选变化时，分页栏会清除前一次查询的页数上限并回到第 1 页。用户随后输入的新页码可以直接查询。异步刷新文件列表会保留用户正在编辑的筛选和页码。[分页栏](../../../../src/transbridge/ui/paratranz/_ui_primitives.py) · [词条页](../../../../src/transbridge/ui/paratranz/strings_tab.py)
- 新增后台分页读取函数。服务端总页数缩小后，读取函数采用响应中的有效页码，或重新请求有效末页。服务端确认没有词条时，页码回到 1。「上一页」「下一页」、查询状态和详情导航使用实际加载的页码。[分页读取](../../../../src/transbridge/ui/paratranz/string_page_query.py) · [筛选和延迟响应测试](../../../../tests/ui/test_paratranz_query_context.py)

## 登录恢复

- 同账号重新验证期间，左侧列表推迟自动打开绑定项目。验证完成后，词条页优先恢复原项目、文件、状态筛选和页码，列表随后选中对应项目。期间手动选择的项目优先。[项目列表](../../../../src/transbridge/ui/paratranz/project_panel.py) · [面板](../../../../src/transbridge/ui/paratranz/widget.py) · [不同完成顺序的回归测试](../../../../tests/ui/test_paratranz_string_query_recovery.py)
- 登录协调器跟踪当前验证请求。取消设置、验证失败或切换账号后会恢复默认选项，旧请求的延迟回调不会结束新请求。设置窗口分别通知验证成功与验证结束。[登录协调器](../../../../src/transbridge/ui/shell/paratranz_auth.py) · [设置窗口](../../../../src/transbridge/ui/shell/tool_windows.py) · [取消和失败路径测试](../../../../tests/ui/test_paratranz_auth_notice.py)

## 验证

在 Windows 上使用仓库的 Python 3.12.12 环境。Qt 使用 `offscreen`，应用数据和 pytest 临时文件写入本次 QA 专用目录。

```powershell
$qa = (New-Item -ItemType Directory -Path ('.tmp-paratranz-fixes-' + [guid]::NewGuid().ToString('N'))).FullName
$env:LOCALAPPDATA = (New-Item -ItemType Directory -Path (Join-Path $qa 'local')).FullName
$env:QT_QPA_PLATFORM = 'offscreen'
$uiSuites = @(rg --files tests/ui -g 'test_paratranz_*.py' | Sort-Object)
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp "$qa/ui" @uiSuites tests/ui/test_string_detail_navigation.py tests/ui/foundation/test_visual_style.py tests/ui/test_worker_shutdown_registry.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/ux/test_current_user_journeys.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider -m 'not integration and not llm' --basetemp "$qa/api" tests/paratranz tests/contracts/paratranz
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check HEAD
```

界面及相邻工作流 441 项通过，覆盖 125%、150%、200% 缩放。接口和契约 824 项通过，排除了 1 项需要真实 ParaTranz 账号的在线契约测试。最终针对改动的 7 个测试文件复跑 115 项，全部通过。Ruff 静态检查、2,863 个 Python 文件的格式检查及 Git 差异空白检查均通过。
