# 词条批量更新、限流等待与重新登录

2026-11-30 · ParaTranz 管理页 · [OpenAPI 计划，Story 01、02](../../../../plans/paratranz-openapi-070/plan.md) · [客户端说明](../../../dev/paratranz.md)

## 用户操作

- `ui/context.py` 提供当前项目角色。`ui/paratranz/string_stage_actions.py` 按当前角色、所选词条状态和目标状态筛选 ID，仅提交当前页可修改且需要变化的词条。`string_dialogs.py` 的提交按钮固定显示「更新」。`strings_tab.py` 使用同一规则启用按钮，提交完成后只弹一次结果，未得到服务端确认的 ID 单独计数。
- `paratranz/paratranz_client.py` 支持秒数及 HTTP 日期形式的 `Retry-After`，保留取消前收到的冷却截止时间。`string_query_feedback.py` 和 `strings_tab.py` 让同一连接的词条和文件筛选查询共享冷却，后台短等，达到 5 秒时提供取消，超过 60 秒时显示可重试时间。文件筛选遇到 429 会在下次查询时重试。
- `ui/workers.py` 从异常状态码判断鉴权失败，给属于 ParaTranz 的请求记录连接身份，在本地错误信号中保留原异常。Qt 应用拥有各自的错误及状态信号总线。`shell/paratranz_auth.py`、`main_window.py` 与 `paratranz/widget.py` 协调页面和状态栏的「重新登录」入口。`shell/tool_windows.py` 在设置保存并验证当前用户后通知发起页面。词条页只向同一服务、同一账号重发原查询并恢复项目、页码和筛选。
- 项目列表、概览、文件、导出、成员、术语、历史、贡献、讨论、私信、用户资料及同步目标选择器为各自的后台请求标明连接归属。403 交给原操作处理，导出页区分读取已有包和生成新包的权限提示。

## 验证

- `test_paratranz_batch_stage_actions.py` 覆盖混选、部分成功、重复回执 ID、权限变化、重复点击与切换项目。`test_paratranz_string_query_recovery.py` 覆盖排队、取消、迟到结果、同账号恢复及跨账号隔离。`test_paratranz_auth_notice.py` 覆盖多个 401 的合并、403 分流、信号总线重建与导出失败后的控件状态。`test_typed_client.py` 使用受控 HTTP 服务及模拟时钟验证等待期限。
- `uv run --offline --no-sync --no-cache pytest` 联合运行 `tests/paratranz`、`tests/contracts/paratranz` 和 `tests/ui` 下 ParaTranz、API worker、远端选择器及后台操作相关模块，1209 项通过，1 项在线术语测试因缺少专用账号而跳过。最初使用 PowerShell 动态拼接参数时出现本地服务及工程夹具失败，同一组文件以显式路径复跑通过。
- 最终定向复验运行词条查询恢复、查询上下文、鉴权提示、批量状态和权限刷新 5 个 UI 模块，58 项通过，含真实 Qt 后台线程取消用例。`ruff check src tests`、`ruff format --check src tests` 和 `git diff --check` 通过。

角色和 API 返回值使用本地数据验证，尚未通过线上项目执行写入。
