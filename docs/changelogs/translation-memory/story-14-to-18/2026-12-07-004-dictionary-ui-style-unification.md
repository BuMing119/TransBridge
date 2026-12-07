# 词典与历史搜索系统 UI 风格统一

2026-12-07 · Epic `translation-memory` · S14–S18 UI 收口 · [实施计划](../../../../plans/translation-memory/plan.md#词典-ux-模式重构计划s14s18已实现)

将词典与历史搜索窗口、当前词典视图、全部历史与术语视图、翻译词典设置页及主库导入弹窗全面对齐 TransBridge 现有的调色板与扁平控件体系，消除原生 `QTabWidget` 外框、双层底栏、`QGroupBox` 嵌套与英文调试文本。

## 变更明细

- **共享扁平栏与分区样式**（`src/transbridge/ui/foundation/control_visual_style.py`）：
  - 新增调色板驱动的 `QFrame#tbDialogHeaderBar`、`QFrame#tbDialogFooterBar`、`QFrame[tbSectionDivider="true"]`、`QLabel[tbSectionHeading="true"]` 与 `QFrame[tbEmptySurface="true"]` 样式规则，自动适配浅色与深色主题。
- **统一搜索窗口外壳收口**（`src/transbridge/ui/tools/history_search/window.py`）：
  - 以顶部胶囊分段控制栏（`shellModeSelector` + `QButtonGroup` + 当前范围徽标）配合 `QStackedWidget`（保持 `self.tabs` 接口兼容）替换裸 `QTabWidget`。
  - 合并内外两层操作按钮：将状态提示、诊断按钮、主动作「复制译文」与「关闭」统一放置在单行 `tbDialogFooterBar` 中。
- **当前词典视图与软空态**（`src/transbridge/ui/tools/dictionary_lookup.py`）：
  - 增加 `show_footer` 开关适配统一窗壳与独立兼容弹窗；计数标签接入 `tbCountBadge`，「复制译文」设为 `SemanticState.PRIMARY`。
  - 新增 `QStackedWidget` 空态页（区分“当前范围尚未存入词典词条”“未找到匹配的词条”及“无法读取词典”提示）。
- **历史搜索视图中文化与可读来源**（`src/transbridge/ui/tools/history_search/history_view.py`、新增 `src/transbridge/ui/tools/history_search/presentation.py`）：
  - 拆分出 `presentation.py` 承载后台查询/探测任务与展示格式化，`history_view.py` 保持 435 行。
  - 搜索栏右上新增 `tbCountBadge` 计数；表格精简为 5 列（移除空「范围」列）；将英文阶段标记（`TRANSLATED`、`QUESTIONABLE` 等）统一映射为中文阶段词；「来源详情」隐藏内部 `project_id`/`entry_key` 杂项，仅展示可读来源摘要。
- **词典设置页与导入弹窗扁平化**（`src/transbridge/ui/settings/page_common.py`、`src/transbridge/ui/settings/dictionary_page.py`、`src/transbridge/ui/settings/dictionary_import_dialog.py`）：
  - 在 `page_common.py` 新增共享 `section_heading`、`section_divider`、`readonly_info_field`，去除 `DictionarySettingsPage` 与 `MainLibraryImportDialog` 全部 6 处 `QGroupBox` 套框。
  - 范围与目录改用只读可复制输入框；「删除主库…」设为 `SemanticState.ERROR` 并右置分离；导入弹窗底部按钮统一为 `QDialogButtonBox`。

## 回归测试与验证

- **更新与补充 UI 断言**：
  - `tests/ui/tools/test_history_search_window.py`：验证 5 列表格、中文阶段标签（「已翻译」）、可读来源详情、胶囊切换 `shellModeSelector` 与合并底栏 `tbDialogFooterBar`。
  - `tests/test_translation_memory_gui.py`：验证空库切换软空态页签与提示文案。
  - `tests/ui/test_dictionary_settings_page.py`：验证扁平结构（无 `QGroupBox`）、只读可复制存储目录输入框与红色危险态删除按钮。
- **17 个 UI / 词典 / 历史搜索测试模块（沙箱内，`QT_QPA_PLATFORM=offscreen`）**：`.\.venv\Scripts\python.exe -m pytest ...` **197 passed**（36.21s），覆盖键盘 Tab 导航（浅/深色）、长文本自适应、完整用户旅程、菜单与本地化测试。
- **静态检查、格式检查与空白检查**：
  - `.\.venv\Scripts\ruff.exe check src tests`：`All checks passed!`
  - `.\.venv\Scripts\ruff.exe format --check src tests`：`2893 files already formatted`
  - `git -c core.safecrlf=false diff --check`：通过（退出码 0）。
- **未运行项**：未重跑与本轮视觉改造无关的后端导入/FOMOD/硬链接套件及全仓 `pytest`（此前全量词典修复复验已在 `002` 中通过）。

## 遗留项

无（未执行 `git commit` 与 `git push`）。
