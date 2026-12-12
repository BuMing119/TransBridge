# T2 至 T4 界面回归、会话保存和主题性能诊断

- 日期为 2026-12-12，归入 `maintenance/regression-suite`。
- 本轮在 `dev` 的 `65e840b6` 及已有未提交修改上逐项处理。保留 [T1 的路径边界与写入租约](../../project-storage-redesign/story-01-to-10/2026-12-12-002-windows-archive-lease.md) 和[既有主题性能验收方式](2026-11-09-002-advisory-theme-performance.md)。

## T2 界面交互

- **T2-1** 修改 `tests/ui/test_desktop_task_navigation.py`。通过可见的“更多…”菜单打开结果和恢复记录，检查选中指定任务、打开独立历史窗口并列出两条记录。隐藏的内部按钮不再作为用户入口。
- **T2-2** 修改 `tests/ui/test_worker_shutdown_registry.py`。按[术语工作台 S01](../../../../plans/terminology-workbench-ux-overhaul/plan.md) 验证浏览时入口可用、连续开关五次及退出均不读取来源。新增独立场景，点击打开提取弹窗后用合成快照验证预检和提取模式切换。
- **T2-3** 修改 `tests/ui/tools/test_layout_stability.py`。通过 `host_widget` 检查单张输入卡片和左右边距，验证长文本增长到上限后可滚动、发送按钮尺寸和横向位置稳定。移除对旧父子关系和 96 像素宽度的依赖。
- **T2-4** 修改 `src/transbridge/ui/tools/terminology_profiles/manager_layout.py`。14pt 下长短名称都会把第一行撑到 741 像素，加两侧边距后达到 769 像素。将“新建空白…”和另一种创建方式放在同一行，键盘顺序随布局调整，实测最小宽度降至 686 像素。
- 修改 `tests/ui/tools/test_narrow_terminology_surfaces.py`。保留 760×560、14pt、浅色到深色再回浅色、完整名称提示和编辑、取消、保存断言，增加方案选择及操作控件的可见性和边界检查。

## T3 智能助手回执和会话文件

- 修改 `src/transbridge/ui/tools/smart_assistant/request_binding.py`。后台操作可能在注册回调前完成，`release()` 在提交回调前解除原轮次状态，保证即时成功能唤醒、即时失败能报错。
- 修改 `tests/ui/tools/smart_assistant/test_release_concurrency.py`。先确认初始会话已正常恢复，再分别验证即时和迟到的成功、失败回执。旧轮次清理自身等待项，不能停止替换后的轮次。
- 修改 `src/transbridge/persistence/v2/filesystem.py`。Windows 下侧栏读快照的句柄会阻碍原子替换，导致初始化失败。按会话文件的规范路径在进程内协调读取、发布和删除。长路径在实际文件操作时使用扩展形式，解析目录联接后仍检查根目录边界。
- 修改 `src/transbridge/persistence/v2/repository/json_repository.py`。只在读出快照字节及删除记录时进入同一文件的临界区。读取不申请写租约，校验和目录恢复不持有该文件锁。
- 新增 `tests/persistence/v2/test_session_snapshot_publication.py`。用事件控制读句柄和发布顺序，验证旧读完整、保存或删除随后可见、快照不等待根写事务、外部占用仍报告原异常。
- 新增 `tests/persistence/v2/test_long_session_paths.py`。验证普通及扩展长路径下的会话保存、目录重建、消息分段重开和联接越界拒绝。沿用现有存储格式，无需迁移。

## T4 主题性能测试

- 修改 `tests/performance/test_ui_foundation_performance.py`。在子进程输出阶段、累计秒数、轮次和已测指标。热切换计时区间不输出进度。超时时保留失败并筛出阶段记录，避免把整个子进程源码当作失败信息。
- 新增 `tests/performance/test_ui_foundation_profile_timeout.py`。模拟无输出、文本输出和含无效字节的输出，核对诊断不受 Qt 其他消息干扰。
- 整体时限仍为 300 秒。保留 20 次热切换、500 次生命周期预热、100 次实测及原有硬检查。主题切换和心跳 P95 目标分别为 250 和 200 毫秒，沿用超标告警。
- 更新 `docs/changelogs/INDEX.md`，仅新增本条记录的入口。

## 验证

使用仓库现有 uv 环境和合成数据，以下四组共 775 项通过。重复的压力测试和独立性能复测另计。

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
# 界面与交互，136 项通过
uv run --offline --no-sync --no-cache pytest `
    tests/ui/tools/test_narrow_terminology_surfaces.py `
    tests/ui/test_worker_shutdown_registry.py `
    tests/ui/test_desktop_task_navigation.py `
    tests/ui/tools/test_layout_stability.py `
    tests/ui/tools/test_terminology_profile_manager.py `
    tests/ui/tools/terminology/test_window_lifecycle.py `
    tests/ui/tools/terminology/test_workbench_simplification.py `
    tests/ui/tools/terminology/test_task_first_workbench.py `
    tests/ui/tools/terminology/test_workflow_guidance.py `
    tests/ui/tools/terminology/test_extraction_mode_restore.py `
    tests/ui/tools/terminology/test_llm_extraction_workflow.py `
    tests/ui/tools/smart_assistant/test_composer_design.py `
    -q --tb=short -o faulthandler_timeout=55

# 会话、确认与附件，116 项通过
uv run --offline --no-sync --no-cache pytest `
    tests/ui/tools/smart_assistant/test_release_concurrency.py `
    tests/ui/tools/smart_assistant/test_request_lifecycle_panel.py `
    tests/ui/tools/smart_assistant/test_session_initial_restore.py `
    tests/ui/tools/smart_assistant/test_request_control_binding.py `
    tests/ui/tools/smart_assistant/test_confirmation_lifecycle.py `
    tests/persistence/test_session_request_storage.py `
    tests/persistence/test_assistant_transcript_store.py `
    -q --tb=short -o faulthandler_timeout=55

# 持久化和会话服务，512 项通过
uv run --offline --no-sync --no-cache pytest `
    tests/persistence/v2 `
    tests/persistence/test_long_database_paths.py `
    tests/application/sessions `
    -q --tb=short

# 主题性能与超时诊断，11 项通过
uv run --offline --no-sync --no-cache pytest `
    tests/performance/test_ui_foundation_performance.py `
    tests/performance/test_ui_foundation_profile_timeout.py `
    -q -s --tb=short

# 默认收集 13,592 项
uv run --offline --no-sync --no-cache pytest --collect-only -q
```

- 另外将 `tests/ui/tools/smart_assistant/test_release_concurrency.py` 重复传入 10 次，使用 `--keep-duplicates -q --tb=short`。普通 Windows 临时目录和默认沙盒长路径下各通过 130 项，单独记录重复验证。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 通过，格式检查覆盖 3,183 个文件。`git -c core.safecrlf=false diff --check` 通过。
- 沙盒限制临时工程硬链接，部分既有测试直接使用普通路径操作长文件名，确认任务启动等待也有两项超时。另有 FAISS 导入报告 Windows 句柄异常。受影响的分组及默认收集已在正常 Windows 环境复测通过。150% 缩放下的方案窗口和输入卡片均单独复测通过。

## 性能结果与遗留

独立执行 `uv run --offline --no-sync --no-cache pytest tests/performance/test_ui_foundation_performance.py::test_final_gui_foundation_profile_enforces_budgets_with_advisory_theme_switch -q -s --tb=short`，在其他回归结束后取得最后一组数据。下表耗时为各次 pytest 总用时，300 秒上限仅约束性能子进程。

| 场景 | 总用时 | 切换 P95 | 心跳 P95 |
| --- | ---: | ---: | ---: |
| 修改前单项 | 213.38 秒 | 286.3 毫秒 | 284.0 毫秒 |
| 修改后性能组，期间也运行了其他测试 | 277.89 秒 | 921.3 毫秒 | 926.1 毫秒 |
| 修改后独立单项 | 281.94 秒 | 272.7 毫秒 | 271.0 毫秒 |

本轮未复现历史超时。两项 P95 均有告警，独立复测的生命周期 RSS 增量为 0。离屏结果受运行条件影响，无法据此确认历史超时的根因或认定性能改善。未修改主题刷新实现。

本轮执行相关分组和全仓收集，未执行全仓测试、原生可见窗口人工验收、真实模型调用或远端写入。未访问用户词典。
