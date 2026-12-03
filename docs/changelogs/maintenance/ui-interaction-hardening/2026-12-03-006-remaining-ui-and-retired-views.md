# 关闭剩余 UI 审查问题并删除退役界面

2026-12-03 · `maintenance/ui-interaction-hardening`

原审查共 55 组。前四批已关闭 41 组，本轮关闭其余 14 组，其中 13 组修复活跃界面，1 组删除退役实现。前批逐组状态保留在[上次清点](2026-12-03-005-batch-4-delegates-and-audit-closure.md)。

## 活跃入口

- **P0-02**　混合规则表按真实选区显示移动、删除操作。首尾边界、重置、优先级及规则持久化继续由原规则编辑器处理。 [混合规则编辑器](../../../../src/transbridge/ui/tools/ai_translator/_rule_editor_widget.py)
- **P1-08**　工程、版本与快照列表采用可省略的显示和完整提示。快照选择条随选择、清空和忙态更新，删除保留危险标记。 [工程选择](../../../../src/transbridge/ui/project_picker_dialog.py) · [版本和快照](../../../../src/transbridge/ui/project_management_dialogs.py)
- **P1-13、P2-05**　新建词条、用户资料、术语历史及项目编辑使用统一控件。说明、备注和译文可随窗口拉高，详情分栏、表面与分隔线使用主题样式。 [创建词条](../../../../src/transbridge/ui/paratranz/string_dialogs.py) · [用户资料](../../../../src/transbridge/ui/paratranz/user_dialog.py) · [项目](../../../../src/transbridge/ui/paratranz/project_dialogs.py) · [术语](../../../../src/transbridge/ui/paratranz/term_dialogs.py)
- **P1-14**　私信纯文本保留字面尖括号，富文本保留强调和段落，显示颜色服从当前主题。会话摘要可查全文，加载更早消息后保持原可见消息的像素位置。 [气泡](../../../../src/transbridge/ui/paratranz/mail_presentation.py) · [会话](../../../../src/transbridge/ui/paratranz/mails_dialog.py)
- **P1-21**　两个词条页签使用同一阶段表和单层外框。任务搜索沿用键盘选择、Escape 和完整提示，分栏布局继续保留编辑草稿。 [阶段表](../../../../src/transbridge/ui/dialogue/entry_table.py) · [正文编辑区](../../../../src/transbridge/ui/dialogue/entry_text_fields.py) · [搜索弹层](../../../../src/transbridge/ui/dialogue/quest_picker.py)
- **P1-31、P1-32、P1-33**　无选区或筛选忙碌时停用映射移除。生效术语、历史检索、动态术语及现行报告历史统一表面，支持完整阅读相关字段。 [方案映射](../../../../src/transbridge/ui/tools/terminology_profiles/manager_dialog.py) · [历史检索](../../../../src/transbridge/ui/tools/history_search/window.py) · [报告历史](../../../../src/transbridge/ui/tools/ai_translator/_report_history_dialog.py)
- **P2-02、P2-14**　侧栏复用固定的动画端点与焦点笔。菜单选中项读取 HighlightedText 和 Highlight，内置浅色、深色和模拟高对比调色板均经实际绘制验证。 [侧栏](../../../../src/transbridge/ui/shell/navigation_button.py) · [菜单](../../../../src/transbridge/ui/foundation/visual_style.py)
- **P2-04、P2-06**　术语、历史、词条导航、项目和讨论使用完整字段；列表可省略、提示可看全文，历史详情保留双击及键盘入口。五个概览徽标和导航徽标在明暗切换后均命中各自的主题样式。 [历史](../../../../src/transbridge/ui/paratranz/history_tab.py) · [导航](../../../../src/transbridge/ui/paratranz/string_detail_dialog.py) · [概览](../../../../src/transbridge/ui/paratranz/overview_tab.py)

## P2-16 退役清理

删除 `workbench/step3.py`、`project_prompt_overlay.py`、`stats_panel.py`、旧三步骤布局 demo，以及 AI 翻译工具下的 `_translation_report_dialog.py`、`_translation_batch_widget.py` 和专属的 `_report_render_worker.py`。移除专属测试、展示辅助函数和审计脚本中的旧文件名单，订正当前开发文档。直接按旧模块名导入的外部代码需要迁移。工作台使用现行统计和上传／下载／写回入口，AI 报告使用任务结果窗口；既有报告快照及 JSON、CSV、Excel 导出继续接受回归。 [工作台](../../../../src/transbridge/ui/workbench/widget.py) · [AI 任务结果](../../../../src/transbridge/ui/tools/ai_translator/task_result_dialog.py) · [报告格式](../../../dev/post_process_report.md)

## 上次未通过的两项回归

- 输出 Token 为零时，界面显示「自动」。OpenAI 兼容请求省略输出上限，Anthropic 翻译使用 8192。旧 UI 文案断言和对应说明已与供应商契约对齐。 [界面测试](../../../../tests/ui/tools/test_layout_stability.py) · [开发说明](../../../dev/ai_translator.md)
- 万行换肤预算为 250ms。联跑前序用例关闭后仍保留 7 棵窗口树，共 1,454 个额外控件。共享夹具在用例结束时释放所属窗口；实测时仅余目标工作台的 107 个控件。五个新进程实测为 13.53–106.74ms，中位数 23.26ms。 [生命周期夹具](../../../../tests/ui/conftest.py) · [万行换肤](../../../../tests/ui/test_workbench_theme_migration.py)

跨模块联跑还复现了 Windows 在全局换肤期间的原生访问异常。主题服务在 Qt 遍历期间临时持有顶层窗口，跳过相同样式的重复恢复；捕获故障的详情入口在模态返回后释放窗口。覆盖启动、换色、失败回滚、关闭、重复开窗及父页先销毁。 [主题服务](../../../../src/transbridge/ui/foundation/theme_service.py) · [词条详情入口](../../../../src/transbridge/ui/paratranz/strings_tab.py) · [窗口回收测试](../../../../tests/ui/test_paratranz_query_context.py)

## 验证

- 合计 158 个不同测试文件，1,551 项中 1,550 项通过，1 项超时。主题、菜单、Shell、ParaTranz、工作台、词条、工具、报告和供应商契约的功能回归均通过。
- 唯一超时的是[完整窗口树性能测试](../../../../tests/performance/test_ui_foundation_performance.py)，与 [Batch 3 的记录](2026-12-03-004-batch-3-tools-settings-and-selection.md)一致。该测试在 300 秒内执行多轮窗口构建以及 620 次交替换肤，未能产出完整性能报告。短程计时中，代表树有 1,799 个已应用样式的控件，逐个刷新样式约耗时 604–698ms，随后处理事件耗时 109–158ms。保持全部控件即时更新的简化方案仍超出总时限。以上实测独立于已通过的万行工作台 250ms 断言。
- 连续打开详情的 15 个用例逐次核对原生窗口数，每次只有当前的一个实例。历史故障顺序的 ParaTranz 组连续三轮通过，Shell 组在两个独立进程中各通过 300 项。
- 设置 `QT_SCALE_FACTOR=1.5` 和 `2`，每种缩放各通过 56 项，覆盖菜单、导航、资料与私信、阶段表、选区和规则编辑。对带固定黑字白底的测试私信，取样的前景／背景在浅色为 5.17∶1，深色为 7.88∶1。验证环境为 Windows、Qt 离屏平台及受控 API 响应。
- 全仓 Ruff 检查和格式验证通过（2,877 个 Python 文件），`git diff --check` 通过。

原有 125 个文件可依照[前批复验命令](2026-12-03-005-batch-4-delegates-and-audit-closure.md#复验命令)执行。本轮覆盖另外 33 个文件，其中新增的 ParaTranz 展示测试也与原 paraB 组同进程复验。以下为额外文件的复验命令，均从仓库根目录执行。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$groups = @(
    # ParaTranz 补充
    @'
tests/ui/test_paratranz_secondary_presentation.py
'@
    # 术语与规则
    @'
tests/ui/tools/test_profile_manager_workflows.py tests/ui/tools/test_profile_mapping_search.py
tests/ui/tools/test_history_search_interactions.py tests/ui/tools/test_history_search_window.py
tests/ui/tools/test_ai_secondary_dialog_safety.py tests/ui/tools/terminology/test_effective_browsing.py
tests/ui/tools/terminology/test_workflow_routes.py tests/ui/tools/test_mixed_rule_snapshots.py
tests/ui/tools/test_mixed_default_rules.py tests/ui/tools/test_mixed_preflight.py
tests/ui/tools/test_terminology_profile_manager.py tests/ui/tools/test_dynamic_terminology_sources.py
'@
    # 工程与任务中心
    @'
tests/ui/test_project_management_dialogs.py tests/ui/test_project_management_integration.py
tests/ui/test_v2_project_transfer.py tests/ui/test_task_center.py tests/ui/test_project_open_choice_dialog.py
'@
    # 报告与导出
    @'
tests/ui/tools/test_ai_advisory_report_ui.py tests/ui/tools/test_ai_task_history_ui.py
tests/ui/tools/test_ai_history_result_interactions.py tests/ui/tools/test_unified_task_progress.py
tests/ui/tools/test_unified_ai_execution.py tests/contracts/translation/test_postprocess_report.py
tests/contracts/translation/test_polish_report.py tests/contracts/translation/test_mixed_report.py
tests/contracts/translation/test_advisory_review_report.py
'@
    # 供应商协议与 Foundation 性能
    @'
tests/infra/test_llm_client_prompt_cache.py tests/infra/test_anthropic_structured_outputs.py
tests/ai_translator/test_translation_reporting.py tests/smart_assistant/postprocess/test_report_system.py
tests/smart_assistant/tools/test_list_quality_reports.py tests/performance/test_ui_foundation_performance.py
'@
)
foreach ($group in $groups) {
    $paths = $group.Trim() -split '\s+'
    uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --tb=short @paths
    if ($LASTEXITCODE) { break }
}
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
```
