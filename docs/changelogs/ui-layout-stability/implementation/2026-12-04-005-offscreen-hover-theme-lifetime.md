# 修复离屏合跑的悬停与主题刷新

**日期** 2026-12-04  
**Epic** `ui-layout-stability`  
**关联** [动态内容布局稳定](../../../../plans/ui-layout-stability/plan.md)

## 复现与变更

修复前的 `7b627505` 和本次改动前的工作区在 Windows Qt 6.10.2 离屏模式下采用同一顺序，均在悬停测试失败，并在完成 561 / 866 项后卡在 10 pt 主题用例的 `QApplication.setStyleSheet()`。两个异常文件在新进程中单独合跑时，两版各通过 6 项。

- [术语套件夹具](../../../../tests/ui/tools/terminology/conftest.py) 使用现有 `own_window` 登记测试创建的术语工作台，保留各用例关闭及等待工作的顺序，并在用例结束后销毁窗口树。53 项跨模块复测中，进入助手用例前的遗留顶层控件由 590 个降为 0 个。
- [响应式布局测试辅助](../../../../tests/ui/responsive_layout_support.py) 在全局样式遍历之外，先收集无引用窗口并处理延迟删除。应用和恢复全局样式时用现有 `retain_style_windows` 保护存活窗口。
- [助手悬停测试](../../../../tests/ui/tools/smart_assistant/test_message_chrome.py) 将 `QTest` 合成鼠标移动定向到待测 `QWindow`，并登记测试窗的销毁。保留悬停进入、移出、按钮显示与坐标不变的断言。
- [主题生命周期回归](../../../../tests/ui/foundation/test_theme_service.py) 增加应用级测试字号覆盖。回调中释放外部持有者并触发垃圾回收，检查窗口在样式应用期间存活、随后可回收。用旧辅助函数执行该断言会失败。
- [版本窗口滚动回归](../../../../tests/ui/tools/terminology/test_window_lifecycle.py) 将实际承载版本页的弹窗缩至最小高度。清理遗留窗口后，原用例调整工作台主窗的方式无法稳定制造需要滚动的场景。

## 验证

原顺序合跑完整执行了 866 项，悬停用例和 10 pt、14 pt 主题用例均通过，合跑无超时。最终结果为 864 项通过、2 项失败，另外排除 12 项。两个失败分别是术语工作流投影和助手请求释放的异步断言，各自文件复跑 17 项和 11 项均通过。

53 项跨模块复验、182 项主题、无障碍及布局回归，以及 14 项滚动、悬停和主题联合复验通过。真实窗口交互与安装包未验证。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B -X faulthandler -m pytest -p no:cacheprovider tests/ui/tools/terminology tests/ui/tools/smart_assistant -q --tb=short --show-capture=no -o faulthandler_timeout=55 -m 'not integration and not llm'
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/terminology/test_term_editing.py tests/ui/tools/terminology/test_workflow_guidance.py tests/ui/tools/terminology/test_workflow_routes.py tests/ui/tools/smart_assistant/test_message_chrome.py tests/ui/tools/smart_assistant/test_palette_surface_refresh.py -q --tb=short
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/foundation tests/ui/test_selected_layout_shift.py tests/ui/test_settings_responsive_layout.py tests/ui/tools/smart_assistant/test_message_chrome.py tests/ui/tools/smart_assistant/test_palette_surface_refresh.py tests/ui/tools/smart_assistant/test_session_sidebar_layout.py -q --tb=short
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/terminology/test_window_lifecycle.py tests/ui/tools/smart_assistant/test_message_chrome.py tests/ui/tools/smart_assistant/test_palette_surface_refresh.py -q --tb=short
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/terminology/test_workflow_routes.py -q --tb=short
uv run --no-sync --offline --no-cache pytest -p no:cacheprovider tests/ui/tools/smart_assistant/test_release_concurrency.py -q --tb=short
uv run --no-sync --offline --no-cache ruff check src tests --no-cache
uv run --no-sync --offline --no-cache ruff format --check src tests --no-cache
git -c core.safecrlf=false diff --check
```
