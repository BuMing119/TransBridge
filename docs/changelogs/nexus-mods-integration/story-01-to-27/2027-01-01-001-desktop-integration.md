# FR37　Nexus Mods 桌面集成与离线验收

2027-01-01 · Epic `nexus-mods-integration` · [S01～S27](../../../../plans/nexus-mods-integration/plan.md) · [需求](../../../requirements/nexus-mods-integration.md) · [ADR-061 提议](../../../adr/061-nexus-mods-integration.md)

已有汉化包可直接进入发布预览。关联工程还可从原版检查、迁移走到导出、打包和发布。适配依据随工程，发布记录留在本机。没有向真实站点提交任何内容。

## 文件与原因

以下路径相对 `src/transbridge/`。每行目录下逐项列出本次新增或修改的文件。仅记录 FR37 的改动，保留先前的规划记录及同一工作区内工作台 Python API 相关修改。

### S01～S04　账号、目录、工程关联

| 目录 | 文件与变更 |
|---|---|
| `application/nexus/` | 新增 `__init__.py` 确立应用边界，`contracts.py` 区分账号、页面、链和上传版本，`catalog.py` 定义查询端口及官网链接解析，`privacy.py` 拦截凭据和签名参数 |
| `nexus/` | 新增 `__init__.py` 公开客户端，`auth.py` 提取账号及应用标识，`client.py` 限制请求目标、重试、分页与错误信息，`catalog_fields.py` 校验响应，`mods.py` 核实团队身份、页面及日志，`files.py` 读取文件与版本 |
| `config/`、`bootstrap/` | 新增 `config/nexus.py` 管理独立凭据、偏好和撤权代次。新增 `bootstrap/nexus.py` 注入传输，`bootstrap/nexus_services.py` 按任务延迟验证并组装服务。修改 `bootstrap/composition.py` 区分源码、测试和普通冻结构建 |
| `ui/settings/`、`ui/` | 新增 `settings/nexus_page.py` 验证、断开和设置目录。修改 `settings/draft.py` 隔离待保存连接，`settings/sections.py` 登记分区，`settings/center_layout.py` 放置页面，`settings_dialog.py` 处理验证、应用和退出 |
| `ui/shell/` | 新增 `nexus_actions.py` 注册独立意图。修改 `action_catalog.py` 定义动作，`menu_builder.py` 组织菜单，`intent_composition.py` 路由动作，`navigation_rail.py` 展示页面和账号，`file_desk_controller/controller.py` 刷新简易模式身份，`tool_windows.py` 注入设置，保留 ParaTranz 连接 |
| `ui/` | 修改 `main_window.py` 接入页面、意图和释放流程，`workbench/_project_bar.py` 暴露当前工程动作，`project_management_dialogs/project_properties.py` 提供关联入口，`i18n/messages.pot` 登记菜单文本。新增 `coordinators/nexus_coordinator.py` 负责按需创建页面、定位工程及按任务筛选历史 |
| `ui/nexus/` | 新增 `__init__.py` 公开视图，`widget.py` 保留分页和键盘导航，`session.py` 捕获窗口、账号及工程修订，`jobs.py` 将任务进度和结果交回原窗口。新增 `my_mods.py` 浏览目录和链接，`binding_dialog.py` 仅在明确提交时保存关联 |
| `application/projects/nexus_binding/` | 新增 `__init__.py` 公开关联 API，`models.py` 校验版本化数据和来源，`commands.py` 提交绑定与适配确认，`adaptation.py` 清理失效证据并保留其他服务 |
| `application/`、`ui/` | 修改 `projects/active_edit_rules.py` 按提供方合并回执，`projections/adapters/project.py` 投影关联。修改 `ui/app.py` 注入工程命令和只读查询，`ui/context.py` 暴露状态，`ui/project_view_binding.py` 处理变化信号 |
| `persistence/project_store/`、`ui/coordinators/` | 修改 `archive_validation.py` 验证两类绑定，`source_references.py` 排除下载授权链接，`archive.py` 仅从兼容副本移除 Nexus。修改 `project_transfer_coordinator.py` 增加旧版保存类型并复查当前工程 |

### S05～S07　确认、发送和恢复

| 目录 | 文件与变更 |
|---|---|
| `application/` | 修改 `preflight/operation.py` 增加独立发布操作。新增 `nexus/release_archive.py` 检查归档和受控副本，`nexus/release_plan.py` 冻结元数据、文件和工程依据，`nexus/journal.py` 定义意图、步骤和结果，`nexus/release.py` 执行与补交，`nexus/reconciliation.py` 用远端证据核实已发送步骤 |
| `nexus/` | 新增 `uploads.py` 隔离单段、分片和预签名传输，`publishing.py` 对应新增文件、追加版本、日志及页面更新。MD5 仅用于协议要求的传输校验 |
| `persistence/nexus/` | 新增 `__init__.py` 公开记录接口，`release_database.py` 定义事务及占用约束，`release_codec.py` 编解码冻结意图与进度，`release_store.py` 持久化发送前状态、回执、人工决定及任务关联 |
| `ui/nexus/` | 新增 `release_fields.py` 编辑独立选项，`release_dialog.py` 预览归档和目标，`release_review.py` 列出副作用与警告，`release_submission.py` 查重、确认并提交，`history.py` 展示原记录和可用动作，`manual_review.py` 收集人工核实依据 |
| `ui/shell/` | 修改 `task_center/panel.py` 呈现步骤及进度，`task_navigation.py` 按账号和运行 ID 定位发布记录，接入导出结果动作 |

### S08～S12　从成功回执生成成品

| 目录 | 文件与变更 |
|---|---|
| `application/mod_package/` | 新增 `__init__.py` 公开打包接口，`manifest.py` 描述归档成员，`plugin_receipts.py` 选择成功插件及配套资源，`dsd.py` 校验 JSON 与安装位置，`validation.py` 排除重名、链接及缺件，`build.py` 独立暂存、压缩、读回和交付 |
| `application/io/` | 修改 `native_write.py` 携带来源，`operation_write/publication_result.py` 记录实际投影与覆盖统计，`operation_write/workload.py` 附插件依据，`operation_write_batch.py` 逐项保留成功回执，`publish/plugin_bundle.py` 保存各产物指纹并支持长路径。修改 `json_export.py` 提供 DSD 专用回执，`plugin_transfer/workload.py` 排除另套插件时不适用的工程及覆盖统计 |
| `ui/operations/` | 修改 `write_feature.py` 传递来源与有效性检查，`write_retry.py` 检查保存状态，`runtime_adapter.py` 核实留存回执，`production.py` 组装成品动作，`facade.py` 公开动作查询，`write_actions.py` 提供打包入口并释放模态窗口 |
| `ui/` | 修改 `operations/fomod_result.py` 传递已验证归档摘要，`operations/execution_dialog.py` 提供直接交接，`tools/fomod/fomod_panel.py` 在交接后退出构建窗口。新增 `nexus/package_inputs.py` 选择文件，`nexus/package_receipt.py` 校验导出范围，`nexus/package_dialog.py` 预览、打包与交付 |
| `application/nexus/`、`persistence/nexus/` | 分别新增 `drafts.py` 定义草稿、预设及恢复约束，并在本机按身份保存。还原草稿不能继承确认 |

### S13～S22　更新检查及迁移

| 目录 | 文件与变更 |
|---|---|
| `application/nexus/` | 新增 `update_check.py` 比较同一文件链上的版本，`observations.py` 复用查询结果，`checks.py` 组织单项及批量检查，`progress.py` 按来源、翻译及方案匹配已核实的记录 |
| `persistence/` | 新增 `nexus/check_cache.py` 隔离远程观察，`project_store/nexus_reads.py` 只读取得跟踪项、方案版本和选定译文摘要，避免保存全文或因改名误判。修改 `project_store/catalog.py` 暴露查询 |
| `ui/nexus/` | 新增 `translation_model.py` 处理统计及稳定身份，`translations.py` 处理筛选、重查和定位，`changelog_dialog.py` 分开展示页面日志和文件版本 |
| `nexus/`、`application/nexus/` | 新增 `nexus/downloads.py` 限制官方临时链接及 CDN。新增 `application/nexus/downloads.py` 暂存后交付或引导官网选包，`source_mapping.py` 安全提取、检查资源并形成候选 |
| `application/projects/` | 修改 `source_commands.py` 清理失效来源，`source_update_models.py` 给预览增加适配依据，`source_update.py` 将配对和证据固化在候选工程 |
| `persistence/project_store/` | 修改 `source_updates.py` 核实事务结果中的关联，`historical_restore.py` 恢复旧来源时撤销不再成立的适配结论 |
| `ui/` | 新增 `nexus/source_flow.py` 协调工作台入口，`nexus/source_dialog.py` 下载或选包并核对版本，`nexus/source_pairs.py` 处理多来源歧义。修改 `coordinators/source_update_coordinator.py` 复用保存、预览与提交，`source_update_preview.py` 展示本次适配信息 |

### S23～S27　高级维护

| 目录 | 文件与变更 |
|---|---|
| `application/nexus/`、`ui/nexus/` | 新增 `batch.py` 阻止冲突并串行提交，`release_text.py` 生成模板差异与日志建议，`reminders.py` 对主动检查结果去重。新增 `batch_editor.py` 管理待提交项，`advanced.py` 接入预设、草稿、模板及迁移统计 |
| `application/tools/`、`bootstrap/` | 新增 `nexus_status.py` 限制授权的只读状态，`nexus_queries.py` 组装本机查询 |
| `smart_assistant/` | 新增 `tools/tool_nexus.py` 读取当前工程状态。修改 `tools/__init__.py` 登记工具，`tools/types/execution_context.py` 暴露请求接收时的版本，`tool_registry.py` 标记桌面限定，`mcp/adapter.py` 排除桌面工具，`prompts.py` 指向桌面操作 |

本次新增模块均低于 500 行，新增主类均不超过 30 个方法。复核了已有的 `ui/context.py`、`ui/main_window.py`、`ui/shell/intent_composition.py` 与 `ui/operations/write_feature.py`。新增内容限于公开状态、装配、意图和传值，具体规则及任务留在独立模块。

## 测试与文档

下表相对 `tests/`。新增用例使用合成凭据、归档、项目库和可替换传输。

| 目录 | 文件与验证目标 |
|---|---|
| `nexus/` | 新增 `test_client.py` 身份、重试与脱敏，`test_nexus_config.py` 凭据生命周期，`test_nexus_catalog.py` 目录和分页，`test_uploads.py` 传输边界及中断，`test_publishing.py` 发布回执，`test_nexus_downloads.py` 下载与受限回退 |
| `application/nexus/` | 新增 `test_nexus_mod_urls.py` 官网解析，`test_release_archive.py` 归档安全，`test_release_plan.py` 确认失效，`test_nexus_release.py` 逐步失败、断点核实与禁写，`test_release_batch.py` 目标冲突，`test_release_text.py` 模板与日志 |
| `application/nexus/`、`application/mod_package/` | 新增 `test_nexus_update_check.py` 版本排序和共享读取，`test_nexus_progress.py` 适配与发布判定，`test_nexus_source_mapping.py` 歧义及持久来源。新增 `test_package.py` 核实成员及字节，`test_dsd.py` 读回补丁和目录 |
| `application/projects/`、`persistence/project_store/` | 新增 `test_nexus_binding.py` 关联修订，`test_nexus_source_update.py` 多版本迁移回滚，`test_nexus_archive.py` 交换及非法数据。修改 `test_archive.py` 校验便携引用 |
| `persistence/nexus/` | 新增 `test_release_store.py` 锁与重启，`test_nexus_check_cache.py` 账号隔离，`test_nexus_scheme_revision.py` 方案变化，`test_nexus_drafts.py` 草稿恢复 |
| `integration/` | 新增 `bootstrap/test_nexus_registration.py` 模拟发行限制，`gui/test_nexus_binding_projection.py` 关联回执，`gui/test_nexus_source_migration.py` 两插件迁移，`nexus/test_publish_protocol.py` 统计 HTTP 步骤。修改 `publish/test_plugin_transfer.py` 验证外部成品不冒用工程资料 |
| `smart_assistant/` | 新增 `test_nexus_status.py` 验证当前授权、工程隔离、撤权及桌面范围 |
| `ui/nexus/` | 新增 `test_nexus_settings.py` 设置保存，`test_shell.py` 模式和导航，`test_my_mods.py` 分页与过期响应，`test_binding_dialog.py` 关联确认，`test_nexus_jobs.py` 异步回调和任务状态，`test_translations.py` 统计、筛选与提醒 |
| `ui/nexus/` | 新增 `test_desktop_release.py` 主窗口、真实测试工程和合成远端联测，`test_package_dialog.py` 导出、方案和 FOMOD 交接，`test_release_dialog.py` 预览与取消，`test_history.py` 恢复及人工核对，`test_source_flow.py` 选包至迁移，`test_advanced.py` 草稿及批次 |
| `ui/` | 新增 `test_nexus_project_package.py` 核对兼容导出。修改 `foundation/test_locale_service.py` 菜单本地化，`test_desktop_task_navigation.py` 发布结果，`test_dialogue_editor.py` 页面数量，`test_main_window_shell.py` 独立服务菜单，`test_modern_workbench_visual_shell.py` 第四页，`test_navigation_rail_visual_polish.py` 导航外观，`test_project_management_dialogs.py` 关联入口 |
| `ui/operations/` | 修改 `test_export_json_dialog.py` 及 `test_write_schemes.py` ，使用现有 `own_window` 夹具显式销毁导出窗口，避免测试进程退出时仍有未释放的 Qt 窗口 |

更新 [需求总表](../../../requirements.md#fr37)、[FR37](../../../requirements/nexus-mods-integration.md)、[ADR-061](../../../adr/061-nexus-mods-integration.md) 及[开发计划](../../../../plans/nexus-mods-integration/plan.md)中的当前实施状态、接口证据和逐项验收结果。同步[文档索引](../../../INDEX.md)、[待办](../../../MEMO.md)、[计划索引](../../../../plans/INDEX.md)和[增量索引](../../INDEX.md)的 FR37 条目。

## 验证

最终下列前三条命令依次通过 547、101、257 项，共 905 项。第四条按出现过异常的顺序连续三次通过 48 项。另以 150% 离屏复跑六个界面模块，53 项通过。复跑不累计。Ruff 检查和格式检查通过，Git 空白检查通过。各项最终退出码为 0。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/nexus tests/application/nexus tests/application/mod_package tests/application/projects/test_nexus_binding.py tests/application/projects/test_nexus_source_update.py tests/integration/gui/test_nexus_binding_projection.py tests/integration/nexus tests/persistence/nexus tests/persistence/project_store/test_nexus_archive.py tests/smart_assistant/test_nexus_status.py tests/application/projects/test_remote_binding.py tests/persistence/project_store/test_archive.py tests/paratranz/test_credentials_security.py tests/application/test_preflight_boundaries.py tests/contracts/tasks/test_operation_task_adapter.py tests/integration/bootstrap/test_task_runtime_wiring.py tests/integration/publish/test_plugin_write_reuse.py tests/test_fomod_archive_policy.py tests/test_fomod_staging_publish.py tests/application/projects/test_batch_source_update.py tests/integration/gui/test_nexus_source_migration.py tests/integration/bootstrap/test_nexus_registration.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/nexus tests/ui/test_nexus_project_package.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/ui/operations/test_write_schemes.py tests/ui/test_start_center_directory.py tests/ui/test_source_update.py tests/ui/test_v2_project_transfer.py tests/ui/foundation/test_locale_service.py tests/ui/test_desktop_task_navigation.py tests/ui/test_dialogue_editor.py tests/ui/test_main_window_shell.py tests/ui/test_modern_workbench_visual_shell.py tests/ui/test_navigation_rail_visual_polish.py tests/ui/test_project_management_dialogs.py tests/ui/test_file_desk_integration.py tests/ui/operations/test_export_json_dialog.py tests/integration/publish/test_plugin_transfer.py -q --tb=short
uv run --offline --no-sync --no-cache pytest tests/integration/publish/test_plugin_write_reuse.py tests/ui/operations/test_write_schemes.py tests/ui/operations/test_export_json_dialog.py -q --tb=short
$env:QT_QPA_PLATFORM='offscreen'
$env:QT_SCALE_FACTOR='1.5'
uv run --offline --no-sync --no-cache pytest tests/ui/nexus/test_release_dialog.py tests/ui/nexus/test_history.py tests/ui/nexus/test_advanced.py tests/ui/nexus/test_nexus_jobs.py tests/ui/nexus/test_package_dialog.py tests/ui/nexus/test_my_mods.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
~~~

联测中曾出现只保存译文而工程修订未变的情况。现在同时检查翻译版本修订和选定译文。已写入发送意图但尚未发出请求时，修订冲突明确记为未发送。Qt 导出测试曾在全部用例执行后异常退出，改为显式释放测试窗口后复跑正常。窄屏、缩放、键盘和主题使用离屏验证。

## 未执行或待确认

- 未运行全仓 pytest，未在真实显示器、正式安装包或游戏中验收。未调用真实 Nexus 账号、ParaTranz 或模型服务。访问的公开文档见 ADR-061。
- 真实目录与权限、临时链接和上传主机、版本及日志回执仍待指定测试账号和目标验证。真实写入需另获明确授权。个人密钥仅限源码及指定测试构建，公开发行待注册和正式登录验收。
- S28 依赖的[增量 FOMOD 审校](../../../../plans/fomod-incremental-translation/plan.md)尚未交付。已有 FOMOD 成品可直接进入发布预览。

## 补充兼容性验证

统一设置、任务中心、配置仓库和 MCP stdio 另通过 101 项，退出码 0。与三组主要回归合计 1,006 项。分任务的额外回归中，因 Windows 环境无创建符号链接权限而跳过的用例未计入。现有工程库禁止创建重名工程，同名隔离使用独立工程实例验证。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/ui/test_ui_settings_dialog.py tests/ui/test_settings_responsive_layout.py tests/ui/test_settings_keyboard_navigation.py tests/ui/test_settings_component_presentation.py tests/ui/test_settings_connection_feedback.py tests/ui/test_task_result_settings.py tests/ui/test_task_center.py tests/ui/test_storage_settings.py tests/contracts/config/test_unified_repository.py tests/contracts/tasks/test_task_center_actions.py tests/integration/entrypoints/test_mcp_stdio.py -q --tb=short
~~~
