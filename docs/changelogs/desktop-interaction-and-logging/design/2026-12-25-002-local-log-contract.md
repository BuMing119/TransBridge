# FR35 调用还原、日志目录与会话清理

2026-12-25 · [desktop-interaction-and-logging](../../../../plans/desktop-interaction-and-logging/plan.md) · S02、S06、S08～S11 设计修订

在[首次立项](2026-12-25-001-scope-and-handoff.md)基础上修订交互与日志方案。只新增打开本机日志目录的入口，避免单独开发分享工具。明确首次运行即可追查成功与失败，补齐工程和文件记录、会话归属及清理保护。仍待开发。

## 本轮变更

| 文件 | 变更及原因 |
|---|---|
| [需求总表](../../../requirements.md#fr35) | 更新 FR35 介绍和需求历史，明确入口及常规记录范围。 |
| [FR35](../../../requirements/desktop-interaction-and-logging.md) | 改写 FR35.6～7，区分静态引用与实际动态输入、清空与删除，取消分享流程，明确目录说明、私信隔离、成功路径和暂定保留值。 |
| [ADR-059](../../../adr/059-desktop-interaction-and-logging.md) | 修订第 3～5 节，界定实际调用、命名及防冲突、日志分组与引用、在用保护、迟到写入及清理失败。ADR-042 仅为未来条件。 |
| [全软件计划](../../../../plans/desktop-interaction-and-logging/plan.md) | S02、S06 补充语言资源与 AI 窗口。S08～S10 增加模型适配器、文件和工程明细、帮助菜单、会话生命周期及清理验证。S11 补充聚焦测试命令与回退约束。 |
| [助手首发计划](../../../../plans/assistant-conversation-interaction/plan.md) | 明确 S03 负责移除聊天编号播报，FR35 S06 只核对联动，避免重复实施。 |
| [文档索引](../../../INDEX.md) | 更新项目最新增量链接。 |
| [增量索引](../../INDEX.md) | 添加本轮修订，保留原立项记录。 |

## 验证与边界

- 通过 `git status --short`、`git diff --cached --stat -- docs plans`、`git diff --unified=0 -- docs plans` 及修订前的工作区文本核对归属。原立项尚未提交，本记录仅涵盖本轮改动。`git diff --check -- docs plans` 通过。
- 用 `.venv/Scripts/python.exe -B -X utf8 -` 检查新增和变更内容的相对链接、锚点、代码围栏、空白、任务编号、源码及测试路径，并核对保留值、会话处理、日志入口和计划分工。
- `uv run --offline --no-sync --no-cache ruff check --no-cache src tests` 和 `uv run --offline --no-sync --no-cache ruff format --check --no-cache src tests` 通过。
- 本轮只修改文档，未运行 pytest、GUI、真实模型或联网测试。14 天与 5 GiB 为暂定值，需按 S10 实测。目录文件格式和组内复用方式是提议，尚未迁移或清理任何日志。
