# FOMOD 增量汉化与成品审校

2027-01-01 · Epic `fomod-incremental-translation` · [S01～S12 计划](../../../../plans/fomod-incremental-translation/plan.md)

两个回归样本决定了这次调整的重点。旧中文插件的译文存在于显示正文里，不能当作双语表的空译文跳过。安装器里的选项会重排，旧版节点下标无法证明新版选项仍然安装同一个文件。

## 文件与行为

以下生产文件相对 `src/transbridge/`。同一文件涉及其他工作时，仅记录本次 FOMOD 改动。

### S01、S07、S09　安装界面

- 新增 `fomod/xml_matching.py`，限定可翻译的显示字段，用安装行为定位选项，将重复身份标成歧义。修改 `fomod/xml_fidelity.py`，移除跨版本按位置复用，保留新版快照的精确补丁和回读验证。
- 新增 `fomod/xml_candidates.py`，分别对照名称和描述，准备图片预览并在决定齐全后应用补丁。新增 `fomod/xml_translation.py`，按组提供相邻选项、文件和已有术语，按字段 ID 接收模型结果，逐项检查标记和文件名。
- 修改 `fomod/stages/xml.py`，传入本轮审校上下文，仅插件模式跳过界面翻译，仅分析关闭 AI。

### S02～S06、S08　输入、候选和写回

- 修改 `application/fomod/models.py` 的运行规格与结果，加入可选旧原包、审校参数及成果。修改 `application/fomod/manifest.py`，带旧原包时写 v2 并记录该输入的摘要，旧清单继续按 v1 读取。
- 修改 `application/fomod/runtime.py` 的预检和任务执行，检查第三份输入、允许分析省略输出位置，管理临时工作区。两条入口共用清理逻辑，已完成的成果在清理异常时仍可用。
- 修改 `fomod/stages/extract.py` 和 `discover.py`，分开解压和发现旧原包根目录。修改 `diff.py`，有原包时优先比较原版文件。修改 `migration_plan.py`，输出本次插件配对清单。
- 新增 `fomod/plugin_pairing.py`，按路径、安装信息和记录证据一对一配对，改名或歧义交给用户。新增 `fomod/plugin_migration.py`，读取旧译的显示正文，逐条比对原文与记录归属。手动改名只允许映射插件自身的记录。
- 新增 `application/fomod/review.py` 的 ReviewSession，统一持有候选、决定、重试范围和待写操作。修改 `application/fomod/translation.py` 增加人工来源。新增 `fomod/plugin_decisions.py`，复用词典和 AI 草稿，通过现有候选提交和严格写回路径落盘。新增 `fomod/translation_failure.py`，区分超时、服务不可用和未知异常。
- 修改 `application/fomod/pipeline.py`，核对输入版本、语言及范围，XML 阶段后应用插件写回，过滤后返回分析或待审结果，避免提前打包。修改 `fomod/stages/translation.py`，按范围启用插件翻译并保留旧端口调用方式。
- 修改 `fomod/pipeline.py` 和 `fomod/pipeline_result.py`，兼容入口使用同一份配对和审校结果，保留旧调用参数及统计。新增 `application/fomod/coverage.py`，分别统计插件、界面、待确认和未译，失败计入未译。

### S10、S12　桌面与输出

- 修改 `ui/tools/fomod/form_view.py` 增加旧原包、审校和历史入口。修改 `fomod_panel.py` 接入仅分析、查看结果、继续运行和明确入库。将兼容入口后台任务从面板移至新增的 `pipeline_worker.py`。
- 在 `ui/tools/fomod/` 新增 `review_dialog.py` 组织选择、筛选和重试，`review_editor.py` 编辑单项和批量决定，`review_table.py` 投影结果，`installer_preview.py` 展示安装树和图片。
- 修改 `ui/operations/production.py` 连接预检、运行、成果存取与回执。修改 `execution_dialog.py`，用户启动且预检干净时直接运行，已有输出仍需确认。修改 `fomod_result.py` 投影覆盖与实际发布证据，修改 `execution_result.py` 显示覆盖和诊断。
- 修改 `fileops/filter_rules.py` 增加范围规则。新增 `fomod/output_references.py` 生成输出清单，核对引用并说明需要原包的资源。修改 `fomod/stages/filter.py` 产出预览，修改 `build.py` 按清单组装，修改 `fingerprint.py` 接收已发现的文件列表，修改 `fomod/builder.py` 复用已核实的过滤决定，保留独立内容检查。

### S11　历史与词典

- 新增 `application/fomod/history.py` 定义历史摘要和可信双语记录。修改 `persistence/task_store/__init__.py` 提供访问入口，新增 `persistence/task_store/fomod_results.py` 按所有者和运行保存版本化结果，复用现有任务库。无需迁移项目或词典。
- 修改 `ui/shell/task_navigation.py` 打开 FOMOD 历史。新增 `ui/tools/fomod/history_view.py` 只读回看，新增 `history_picker.py` 在新任务选择匹配游戏和语言的历史。新增 `fomod/personal_dictionary.py`，按用户明确请求将精确定位的可信插件记录写入个人库，不覆盖已有词条。

## 回归与结果

以下测试相对 `tests/`。

- 新增 `application/fomod/test_incremental_translation.py`，覆盖双包、三包、手动改名、部分重试、清理异常和入库。双包批量采用后，两个 ESP 解包均读到“铁剑”。5000 条中改动 3 条，自动继承 4997 条，余下 3 条待确认。
- 新增 `application/fomod/test_plugin_pairing.py` 检查配对和三方输入，`test_xml_option_matching.py` 检查重排后图文与安装行为，`test_xml_context_translation.py` 检查分组、响应校验和取消，`test_output_ranges.py` 检查输出范围与资源依赖。修改 `test_fomod_xml_resource_fidelity.py`，命名空间回归提供明确的原文基线。
- 修改 `ui/operations/test_fomod_execution_feedback.py` 验证桌面分析、发布回执与历史，修改 `ui/tools/test_fomod_form_flow.py` 对齐入口行为。新增 `ui/tools/test_fomod_review.py` 验证审校交互，`ui/tools/test_fomod_history.py` 验证回看，`persistence/task_store/test_fomod_results.py` 验证持久化和隔离。
- 新增 `performance/test_fomod_large_archive.py`。360 个文件中保留 60 个同名插件，正式过滤和组装遍历由 4 次降为 2 次，仅分析 1 次。校验读取量保持不变，多轮耗时有波动，未证实稳定提速。

Windows 沙箱内的长临时路径及硬链接限制影响了首轮任务库测试。在普通本机临时目录重新执行最终联合回归，316 项通过。以下 Ruff 两项全库检查均通过。

```powershell
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/application/fomod `
    tests/test_fomod.py tests/test_fomod_archive_policy.py tests/test_fomod_pipeline.py tests/test_fomod_sqlite_dictionary.py tests/test_fomod_staging_publish.py tests/test_fomod_tm_provenance.py tests/test_fomod_typed_pipeline.py tests/test_fomod_xml_resource_fidelity.py `
    tests/ui/operations/test_fomod_execution_feedback.py tests/ui/test_fomod_journey.py tests/ui/tools/test_fomod_form_flow.py tests/ui/tools/test_fomod_theme_migration.py tests/ui/tools/test_fomod_history.py tests/ui/tools/test_fomod_review.py `
    tests/performance/test_fomod_large_archive.py tests/persistence/task_store/test_fomod_results.py tests/test_key_migrator.py tests/ui/test_task_center.py `
    tests/persistence/task_store/test_independent_lifecycle.py tests/test_fileops.py tests/ai_translator/test_reasoning_routing.py tests/ui/test_desktop_task_navigation.py
uv run --offline --no-sync --no-cache ruff check --no-cache src tests --output-format concise
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
```

更新 `plans/fomod-incremental-translation/plan.md` 和 `plans/INDEX.md` 的实施状态，`docs/changelogs/INDEX.md` 增加本记录入口。

## 遗留项

- 未使用真实 MOD 样包在 MO2 中安装，未请求在线模型。模型回归使用离线替身，XML、插件与归档走实际读写路径。
- 保持完整解压。优化只覆盖已实测的重复遍历。重启后历史用于查看和新任务引用，不自动重放旧任务。
