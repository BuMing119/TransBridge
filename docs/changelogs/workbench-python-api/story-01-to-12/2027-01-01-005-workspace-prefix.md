# FR36　Codex 项目和文件夹使用 TransBridge 前缀

2027-01-01 · Epic `workbench-python-api` · S03、S12 · [实施计划](../../../../plans/workbench-python-api/plan.md) · [上次记录](2027-01-01-004-project-names.md)

用户在 Codex 侧栏和文件夹信任提示中可以直接辨认由 TransBridge 打开的工程。工作区采用 `TransBridge-项目名`，TransBridge 内的工程名保持不变。

## 修改

- 修改 `src/transbridge/ui/coordinators/codex_workspace.py`。`_available` 统一添加一次前缀，重名时从 ` (2)` 开始编号。`_existing` 在持有工作区锁时核对登记信息和目录身份，将旧目录原地改名，由 `_remember` 保存对应关系。改名后写入中断时，下次打开按目录身份找回原目录。若系统拒绝改名，保留原记录并提示解除占用后重试。
- 修改 `tests/ui/tools/smart_assistant/test_codex_workspace.py`，验证改名后原目录身份和资料不变、重名避让、不重复添加前缀、拒绝接管同名目录、改名中断恢复与占用后重试。
- 修改同目录 `test_codex_launch.py`，检查启动链接和手动打开提示中的目录。修改 `tests/integration/gui/test_external_launcher.py` 和 `tests/integration/workbench_api/test_desktop_connection.py`，核对发起窗口的工程名和独立 SDK 进程的工作目录。
- 更新 `README.md`、`README_EN.md` 的项目名、迁移示例及保持工作台运行的说明。同步 `docs/requirements/workbench-python-api.md` 的 FR36.1、`docs/adr/060-workbench-python-api.md` 的启动流程和 `plans/workbench-python-api/plan.md` 的 S03 验收条件。在 `docs/changelogs/INDEX.md` 添加本条记录。

## 验证

聚焦测试 31 项通过。扩展回归含上述用例，260 项通过，3 项未选入。Ruff 检查、格式检查和 Git 空白检查通过。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_codex_workspace.py tests/ui/tools/smart_assistant/test_codex_launch.py tests/integration/gui/test_external_launcher.py tests/integration/workbench_api/test_desktop_connection.py -q --tb=short -rs -p no:cacheprovider -m "not slow and not llm" --basetemp=.tmp-tb-name-recheck
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_codex_workspace.py tests/ui/tools/smart_assistant/test_codex_launch.py tests/integration/gui/test_external_launcher.py tests/integration/workbench_api tests/application/workbench_api tests/contracts/workbench_api -q --tb=short -rs -p no:cacheprovider -m "not slow and not llm" --basetemp=.tmp-tb-name-workbench
uv run --offline --no-sync --no-cache ruff check src tests --no-cache --output-format concise
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache --output-format concise
git -c core.safecrlf=false diff --check
~~~

本机已登记的一个工作区因 Windows 拒绝原地改名，单独复制到新目录并逐文件比对，保留原目录。已复核 TransBridge 重新打开的路径、Codex 保存的项目名称与路径，以及原对话的项目归属。运行中的桌面端仍返回旧目录，已打开对话的工作目录未切换。未强制关闭客户端，未验证客户端重启后的状态、全仓 pytest 或安装包。
