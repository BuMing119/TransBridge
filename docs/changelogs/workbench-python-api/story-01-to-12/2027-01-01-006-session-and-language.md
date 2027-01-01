# FR36　工作台会话取消固定时限，Codex 预填消息跟随界面语言

2027-01-01 · Epic `workbench-python-api` · S01～S03、S12 · [实施计划](../../../../plans/workbench-python-api/plan.md) · [上次记录](2027-01-01-005-workspace-prefix.md)

原先持续使用一小时也会中断。现在同一个窗口保持原工程、翻译版本和文件打开时，脚本可以反复使用同一条连接命令。工作区随附的 Markdown 指南统一使用英文，用户看到的预填说明采用 TransBridge 当前生效的界面语言。

## 修改

- 修改 `src/transbridge/application/workbench_api/scopes.py` 中的 `Grant`，去掉固定截止时间，保留主动撤销和目标核对。修改同目录 `session.py` 的握手结果，去掉 `grant_seconds`，保留单次请求、管道空闲和游标限制。
- 修改 `src/transbridge/ui/coordinators/workbench_bridge.py`，移除定时断开。关闭原窗口或工程、切换工程、文件或版本、从原窗口再次发起时，旧会话仍立即失效。
- 修改 `src/transbridge/infra/workbench_ipc/listener.py` 与 `discovery.py`，发布端不再计算或保存到期时间。修改 `src/transbridge/sdk/_credentials.py` 和 `_discovery.py`，核对本机端点和协议，读取该启动标识对应的 Windows 登录会话凭据，拒绝旧格式。修改 `scripts/probe_workbench_connection.py` 的探针调用，保留探针自身的等待上限。
- 修改 `src/transbridge/ui/shell/tool_windows.py`，将当前界面语言服务传给 `ui/coordinators/codex_launcher.py`。启动时在主线程取得提示模板，由同目录 `codex_launch.py` 填入指南路径并单独追加命令。在 `ui/i18n/messages.pot` 和 `ui/i18n/locales/zh-CN/LC_MESSAGES/transbridge.po` 登记源文。英文界面缺少可用译文时使用内置英语。
- 将 `src/transbridge/resources/codex/API.md` 的工作台、FOMOD 和 Nexus Mods 操作说明及示例改为英文，说明命令复用与失效条件。保留对用户手改指南的保护。
- 修改 `README.md`、`README_EN.md` 的启动与重连说明。同步 `docs/requirements/workbench-python-api.md` 的 FR36.1 和 FR36.2、`docs/adr/060-workbench-python-api.md` 的连接流程、`plans/workbench-python-api/plan.md` 的会话和语言验收。在 `docs/changelogs/INDEX.md` 增加本条入口。
- 修改 `tests/application/workbench_api/test_session.py` 验证跨日重连及切换后撤销。修改 `tests/integration/workbench_api/` 中的 `test_discovery.py` 验证跨进程发现、旧格式拒绝和撤销，`test_transport.py` 更新监听器用例，`test_desktop_connection.py` 模拟次日从独立进程撤销前次修改。
- 修改 `tests/ui/tools/smart_assistant/test_codex_launch.py` 验证多语言预填消息、占位符回退、指南和脚本路径。修改 `tests/integration/gui/test_external_launcher.py`，确认主窗口使用界面语言，翻译目标语言不影响预填消息。

## 验证

会话相关 40 项通过，启动和语言相关 47 项通过。含两组用例的扩展回归共 303 项通过，3 项性能慢测未选入。Ruff 检查、格式和 Git 空白检查通过。

~~~powershell
uv run --offline --no-sync --no-cache pytest `
    tests/application/workbench_api/test_session.py `
    tests/integration/workbench_api/test_discovery.py `
    tests/integration/workbench_api/test_transport.py `
    tests/integration/workbench_api/test_desktop_connection.py `
    tests/integration/gui/test_external_workbench_state.py `
    -q --tb=short -rs -p no:cacheprovider -m "not slow and not llm" --basetemp=.tmp-fr36-lifetime-check
uv run --offline --no-sync --no-cache pytest `
    tests/ui/tools/smart_assistant/test_codex_launch.py `
    tests/ui/tools/smart_assistant/test_codex_workspace.py `
    tests/integration/gui/test_external_launcher.py `
    tests/ui/foundation/test_locale_service.py `
    -q --tb=short -rs -p no:cacheprovider -m "not slow and not llm" --basetemp=.tmp-fr36-prompt-check
uv run --offline --no-sync --no-cache pytest `
    tests/ui/tools/smart_assistant/test_codex_launch.py `
    tests/ui/tools/smart_assistant/test_codex_workspace.py `
    tests/integration/gui/test_external_launcher.py `
    tests/ui/foundation/test_locale_service.py `
    tests/integration/gui/test_external_workbench_state.py `
    tests/integration/gui/test_external_navigation.py `
    tests/integration/gui/test_external_results.py `
    tests/ui/workbench/test_gui_dispatch.py `
    tests/integration/workbench_api `
    tests/application/workbench_api `
    tests/contracts/workbench_api `
    -q --tb=short -rs -p no:cacheprovider -m "not slow and not llm" --basetemp=.tmp-fr36-lifetime-regression
uv run --offline --no-sync --no-cache ruff check src tests scripts/probe_workbench_connection.py --no-cache --output-format concise
uv run --offline --no-sync --no-cache ruff format --check src tests scripts/probe_workbench_connection.py --no-cache --output-format concise
git -c core.safecrlf=false diff --check
~~~

分别用两个 Python 进程运行 `scripts/probe_workbench_connection.py --serve` 和 `--launch <本次合成标识>`，返回计数 3，退出后发现记录和合成凭据均已移除。对当前工作区的两份原版指南逐一核对后改为英文，示例均可编译，脚本及其他资料未改动。

## 兼容与限制

升级后须用新版 TransBridge 重新打开一次 Codex，取得新格式的连接命令。此次使用模拟时钟和合成工程，未实际等待一天。仓库当前仅附带中文界面资源，其他界面语言通过注入语言服务验证。未运行全仓 pytest、真实模型调用或安装包验收。
