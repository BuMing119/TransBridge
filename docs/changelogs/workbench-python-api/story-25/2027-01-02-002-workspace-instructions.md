# 在工作区提供精简的 TransBridge 使用说明

2027-01-02 · Epic `workbench-python-api` · [S25](../../../../plans/workbench-python-api/plan.md) · [FR36](../../../requirements/workbench-python-api.md) · [ADR-060](../../../adr/060-workbench-python-api.md)

用户确认精简稿后，将英文版作为工作台默认说明。范围限本次指南和更新机制，不修改开发仓库根目录的 AGENTS.md。

- 新增 [AGENTS.template.md](../../../../src/transbridge/resources/codex/AGENTS.template.md)，介绍 TB 的用途、工程与翻译版本、来源和词条、词典和术语、内置批量任务、用户授权及资料目录。连接方式沿用 S25，接口细节留在 API.md。
- 修改 [codex_guides.py](../../../../src/transbridge/ui/coordinators/codex_guides.py)，由 `install_instructions` 读取模板。历史默认文件按完整内容识别，覆盖 S17、S24、S25 的默认组合，保留原换行方式。手改文件保持原样。同步 ADR-060 的更新规则。
- 修改 [transbridge.spec](../../../../transbridge.spec) 的资源清单及 [打包基线测试](../../../../tests/packaging/test_package_baseline.py)，校验桌面包声明了说明模板、SDK 文档与检查脚本。
- 更新 [启动测试](../../../../tests/ui/tools/smart_assistant/test_codex_launch.py) 和 [工作区测试](../../../../tests/ui/tools/smart_assistant/test_codex_workspace.py)，覆盖默认内容、重复打开、历史换行与同长度手改，以及仅预置说明后再从工作台初始化。
- 本机使用 `project_workspace(None)` 登记系统文档目录下的 `TransBridge\Codex\TransBridge 工作台`，通过 `install_instructions` 写入 AGENTS.md。回读与模板一致。没有创建连接、开启自动发现或修改 Codex 全局设置。

## 验证

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/packaging/test_package_baseline.py tests/contracts/workbench_api/test_guide.py tests/ui/tools/smart_assistant/test_codex_launch.py tests/ui/tools/smart_assistant/test_codex_workspace.py -q --tb=short -p no:cacheprovider -o addopts= -rs
uv run --offline --no-sync --no-cache ruff check src tests --no-cache
uv run --offline --no-sync --no-cache ruff format --check src tests --no-cache
git diff --check
~~~

首轮 77 项通过，补充预置说明回归后 78 项通过。Ruff 检查和格式检查通过，Git 差异检查通过。未重建安装包或启动真实 Codex 对话。首次从 TB 点击「在 Codex 中打开」后才会补齐本机连接指南并完成初始化。
