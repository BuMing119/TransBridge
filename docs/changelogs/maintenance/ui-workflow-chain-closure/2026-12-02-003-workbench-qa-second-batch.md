# 工作台 QA 第二批修复

2026-12-02 · maintenance/ui-workflow-chain-closure · 基线 `cd518331`

- **连续审核**。在 `ui/dialogue/controller.py` 中先计算目标阶段，主确认和 F1 共用空译文提示，保留草稿和焦点。`ui/dialogue/editing.py` 的回退提交也用去空白后的值判空，写入时保留原始文本。`test_dialogue_continuous_review.py` 验证实际按钮和快捷键、权威工程状态、导航及首尾空白。
- **SQLite 原文缓存**。`project_store/source_reads.py` 为每个数据库路径、工程、版本和来源保留一个快照，在缓存锁内复核数据库签名。上限为 16 个快照、合计 50,000 条词条。单个超限来源按需完整读取，已有对话顺序的快照支持普通读取。`test_categorized_upload.py` 验证 1,500 条连续保存六轮、旧读取延迟返回、两种容量上限和超限旁路。
- **AI 结束提示**。`ai_translator/task_completion.py` 按账本摘要追加非零的有疑问和未采纳数。`test_mixed_completion_integrity.py` 验证一条有疑问的已应用译文和一条未采纳的候选同时出现时，弹窗标题和正文三个计数均正确。
- **最近文件与搜索**。`shell/file_desk_view.py` 对可用工程按解析后的修改时间倒序取前五项，列表和菜单共用排序结果。缺失或无效时间排在最后，相同时间保留目录顺序，无时区值按 UTC 解释。`shell/start_center_projects.py` 的搜索涵盖全部登记来源。`test_file_desk_view.py` 和 `test_start_project_search.py` 验证跨时区排序、稳定截取和按第二个 ESP 名称打开工程。
- **翻译模板**。`ui/i18n/messages.pot` 补入功能与术语帮助、关于、检查更新三个动作的状态提示。现有 `test_locale_service.py` 按动作目录逐字校验模板。

## 验证

```powershell
$targets = @(
    'tests/ui/test_dialogue_continuous_review.py'
    'tests/ui/test_dialogue_editing_flow.py'
    'tests/ui/test_dialogue_draft_focus.py'
    'tests/ui/test_dialogue_authority.py'
    'tests/ui/test_dialogue_consistency.py'
    'tests/ui/test_start_project_search.py'
    'tests/ui/test_file_desk_view.py'
    'tests/ui/tools/test_mixed_completion_integrity.py'
    'tests/ui/tools/test_task_completion_flow.py'
    'tests/ui/foundation/test_locale_service.py'
    'tests/application/projects/test_categorized_upload.py'
)
uv run --offline --no-sync --no-cache pytest -q -o addopts= --disable-warnings @targets
uv run --offline --no-sync --no-cache pytest -o addopts= tests/persistence/project_store tests/application/projects -q
uv run ruff check src tests
uv run ruff format --check src tests
git diff --check
```

定向回归 108 项通过。持久层及工程应用扩展回归 451 项通过、1 项跳过。全库 Ruff 静态检查、2,849 个文件的格式检查及 Git 空白检查通过。

额外运行 AI 任务展示测试时，`test_task_progress_moves_from_translation_to_postprocess_and_finalization` 期望进度总数为 1，实际为 1,371。在单独导出的 `cd518331` 源码与测试上复现相同断言。部分 Qt 套件组合会提前退出，调整开始中心目录与文件桌面集成套件的先后后，整组 64 项通过。未运行全仓 pytest。
