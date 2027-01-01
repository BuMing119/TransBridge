# 全软件交互简化与本地排障日志立项

2026-12-25 · [desktop-interaction-and-logging](../../../../plans/desktop-interaction-and-logging/plan.md) · 设计与交接，S01～S11 待实施。

玩家不需要操作内部检查、重新执行已成功的步骤或解读异常。开发者应能从首次运行的本地记录核对完整业务内容。项目独立于智能助手首发。产品方向已确认，ADR 为提议，计划为草稿。

## 本次变更

| 文件 | 操作和原因 |
|---|---|
| [需求总表](../../../requirements.md#fr35) | 新增 FR35 入口与历史。修订 FR3.4.1、FR3.4.4、FR22.3.1 的普通反馈和日志范围，FR4.5 的失败项重试，FR26.2～3 的入口名称及 FR26.8 的自动检查和确认。 |
| [FR35](../../../requirements/desktop-interaction-and-logging.md) | 新增全桌面范围、文案例子、何时静默或提示、结果未知保护、完整本地业务记录与分享约束。 |
| [ADR-059](../../../adr/059-desktop-interaction-and-logging.md) | 新增按操作事实决定反馈和恢复的方案，区分通用日志和本地全文，定义凭据隔离、记录归属、清理与回退。 |
| [ADR-047](../../../adr/047-opt-in-categorized-project-upload.md) | 明确原有载荷限制适用于通用计时日志，保留文件 API 及零额外调用约束。 |
| [实施计划](../../../../plans/desktop-interaction-and-logging/plan.md) | 新增 11 项开发任务，写明顺序、生产入口、测试和全软件复查方法。 |
| [助手首发计划](../../../../plans/assistant-conversation-interaction/plan.md) | S03 补计划任务编号的实际入口，与共享反馈及完整调用记录分工。 |
| [开始中心计划](../../../../plans/start-center-launch-hub/plan.md) | S07 区分原交付名称和新入口验收，保留历史证据。 |
| [文档索引](../../../INDEX.md) | 登记需求、ADR、计划和本条增量。 |
| [计划索引](../../../../plans/INDEX.md) | 在草稿规划中登记独立项目。 |
| [增量索引](../../INDEX.md) | 登记本条立项记录。 |

## 验证与后续

- 使用 `git status --short`、`git diff --cached --stat -- docs plans`、`git diff --unified=0 -- docs plans` 核对改动和归属。`git diff --check -- docs plans` 通过。
- 使用 `.venv/Scripts/python.exe -B -X utf8 -` 检查新增与修改内容的相对链接、锚点、代码围栏、空白、FR35.1～7、S01～S11、源文件和测试路径。两处省略上级目录的路径已补全。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 通过。
- 仅修改文档。未运行 pytest、GUI、真实模型或联网测试。实际入口行为、认证隔离、保留初值与故障恢复需在开发后验证。未改动用户数据、程序、测试或配置。
