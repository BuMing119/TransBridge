# 运行中工作台的 Python SDK 接入规划

2027-01-01 · Epic `workbench-python-api` · 架构与规划 · 草稿 0/12。用户希望像操作 Blender 一样，让 Codex 编写脚本读取并控制当前工作台。此次交付实施方案，未实现 SDK、启动入口或通信服务。

## 本次增量

| 文件 | 操作与原因 |
|---|---|
| [ADR-060](../../../adr/060-workbench-python-api.md) | 新增提议。界定外部脚本、窗口、工程命令各自持有的状态，规定实例授权、视图及内容版本、修改审核、保存和撤销证据。 |
| [实施计划](../../../../plans/workbench-python-api/plan.md) | 新增三段 Python 调用示例、筛选消息样例、现有调用链与差距、S01～S12 的依赖、落点和验收。把真实 Windows 连接验证放在产品开发之前。 |
| [文档索引](../../../INDEX.md) | 增加 ADR-060 与对应实施计划入口。 |
| [计划索引](../../../../plans/INDEX.md) | 在近期实施与验收中添加本计划的草稿入口，保留原有其他工作线条目。 |
| [增量索引](../../INDEX.md) | 链接本次规划记录。 |

## 验证

在仓库现有 uv 环境执行以下两组基线测试，分别 50 项、57 项通过。范围为已有的工作台分页、草稿、词条身份、修改确认、保存回执、撤销、读取成本、MCP 和打包基础。

~~~powershell
uv run --offline --no-sync --no-cache pytest tests/integration/gui/test_project_paged_workbench.py tests/ui/test_workbench_draft_focus.py tests/ui/test_inline_edit_recovery.py tests/smart_assistant/tools/test_original_match_tool_paths.py -q
uv run --offline --no-sync --no-cache pytest tests/ui/tools/smart_assistant/test_confirmed_entry_edits.py tests/integration/bootstrap/test_project_result_receipts.py tests/application/projects/test_assistant_undo.py tests/application/projects/test_result_merge_read_cost.py tests/integration/entrypoints/test_mcp_stdio.py tests/packaging/test_package_baseline.py -q
~~~

以下静态检查通过，格式检查覆盖 3,391 个文件。首次使用 Ruff 缓存有包根目录提示，关闭 Ruff 缓存复核通过。

~~~powershell
uv run --offline --no-sync --no-cache ruff check src tests
uv run --offline --no-sync --no-cache ruff format --check src tests
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests
git diff --check
~~~

- `uv run --offline --no-sync --no-cache python -IB -c "import sys,transbridge; print(transbridge.__version__, 'PyQt6' in sys.modules)"` 输出 0.2.2.0 和 False，确认现有父包可独立导入。
- `uv run --offline --no-sync --no-cache python -B -` 通过标准输入运行一次性 Windows 探针。父进程创建随机命名管道，子解释器使用匹配凭据收发受限长度的合成 JSON。当前命令沙箱中两次连接均报 WinError 2，同样探针经批准在沙箱外返回预期合成值。没有连接真实 GUI，不能推断客户端兼容性。
- `uv run --offline --no-sync --no-cache python -IB -` 通过标准输入检查新增本地链接、编号、Story 必备段落、Python 语法、JSON 解析与行尾空白。单独执行文首示例的纯分组部分，三组合成数据结果符合预期。未执行尚不存在的 SDK。

## 遗留事项

S01～S12 均待开发。真实客户端连接、外部脚本授权与撤权、安装升级、性能及用户界面联验留在各 Story 验收。本次没有修改生产代码、测试、安装器、依赖或正式需求，未跑全量测试和真实模型调用。
