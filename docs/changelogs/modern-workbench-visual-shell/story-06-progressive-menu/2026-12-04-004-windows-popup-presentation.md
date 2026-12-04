# 缩短 Windows 顶部菜单横移时的弹框显示延迟

2026-12-04 · modern-workbench-visual-shell · S06 渐进式顶部菜单

## 变更

- `src/transbridge/ui/shell/progressive_menu_bar.py` 在 `bind_existing_menus()` 中为 Windows 一级菜单设置无边框、无系统阴影和透明背景属性。Qt 在首次打开时创建分层弹窗，现有主题绘制不透明菜单主体和边框。原菜单树继续处理指针、快捷键和子菜单。
- `tests/ui/test_main_window_shell.py` 增加连续横移「工程 → 翻译 → ParaTranz」、左方向键返回「翻译」和 Esc 关闭的回归测试，并检查一级菜单窗口属性与词典子菜单的作用范围。

## Windows 验证

环境为 Python 3.12.12、Qt 运行时 6.10.2、150% 缩放。使用真实 MainWindow 和 11,320 条合成词条。对照组从 `ac7a83f3` 加载菜单栏实现，实验组加载工作区实现。每个实现和主题使用独立进程，在已打开的「工程」和「翻译」之间往返 16 次。通过当前弹窗投递指针移动事件，在工作台原生窗口内采样标题高亮和首行命令的像素，以各菜单稳定显示时的像素为参照。以下是事件投递至首次采到目标菜单内容的中位数及范围。

- 浅色由 42.1 ms（32.6–47.8）降至 25.6 ms（14.2–36.7）。高亮与目标菜单在同次采样出现的次数由 8/16 增至 13/16。
- 深色由 44.6 ms（34.1–55.6）降至 24.6 ms（14.0–33.4）。同次出现的次数由 5/16 增至 12/16。
- 检查了 Windows 分层窗口标志及菜单主体像素。浅色与深色主体采样的 alpha 均为 255。跨弹框切换期间的事件探针未观察到翻译表视口重绘。

屏幕采样能分辨内容出现的先后，精度受桌面刷新与采样调度影响。优化后仍有 7/32 次高亮先于新内容，最长 18.7 ms，其中 6 次明确采到旧内容。原实现两种主题合计有 1 次明确采到新高亮与旧内容，其余不同步样本中包括中间画面。此改动改善了新内容出现的时间；独立弹窗仍可能短暂保留上一帧。

## 回归验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_main_window_shell.py tests/ui/foundation/test_visual_style.py tests/ui/test_main_window_coordinators.py tests/ui/test_dictionary_settings_menu.py tests/ui/test_file_desk_reference_modes.py -q -p no:cacheprovider
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```

36 项相关测试通过，全仓 Ruff 检查、格式及差异空白检查通过。此次验证限于菜单和相关工作台交互，未运行全量 pytest。
