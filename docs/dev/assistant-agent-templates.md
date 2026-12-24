# 桌面助手的多 Agent 调查

桌面版默认开启。使用已有的助手模型即可，无需创建模板或单独配置子 Agent。原有的七个角色预设和手动 Skill 继续可用。

1. 在本地工程里选中需要检查的词条，打开属于该工程和版本的助手会话。
2. 发送“检查选中对话的术语一致性和人物语气，分别找出问题并给出依据，先不要改译文”。主助手根据任务决定是否并行调查。简单问题仍可直接回答。没有选区时，不会自动扩大到整个工程。
3. 在请求卡中查看调查进度、依据、未覆盖范围和用量。提交后改选其他行不会改变原调查范围。可暂停或停止单项调查。
4. 如果调查卡显示“补充调查”指令，复制指令，在下一行写补充材料，再发到同一会话。已结束的调查若显示“继续调查”指令，发送该指令会基于原结果再跑一次，可能产生费用。
5. 需要修改时，在请求里明确要求修改。子 Agent 仅有读取权限。主助手可直接展示与该修改任务对应的建议，有分歧时先选一项。核对原译文、建议和依据，在确认卡上批准后才写入。任务完成后可查看本轮撤销范围，撤销仍能安全恢复的修改。
6. 不同工程独立运行。在请求的结果审查中打开“跨工程汇总”，每次勾选并确认要分享的发现，汇总只用于查看。

启动程序不会自动发起模型请求。实际调查使用当前助手服务，可能额外计费。每批最多 6 项，每项最多 12 轮、40 次查询、40,000 个 Token 和 300 秒。同一请求的调查共享 120,000 个 Token 上限。并发还受任务执行器和当前服务配置限制。重开会话不会自动重试已中断的付费调查。

## 按需选择其他模型

默认使用当前助手模型，保留名称为 `default`。要使用同一服务下的其他模型，在 TransBridge 数据目录中创建 `assistant/agents/models.toml`。将下面示例值换成该服务可用的模型名。

```toml
[models]
review = "your-review-model"
```

使用别名时沿用主助手的服务地址、凭据和并发额度。文件只允许列出模型别名和名称。别名不可用时拒绝指定它的调查。未指定别名时仍使用主模型。

## 本地模板

在数据目录中创建 `assistant/agents/templates/terms.toml`。下面示例引用已注册的 [terminology_review](../../data/skills/terminology_review.toml)，需要可用的工程术语快照。使用主模型时可以省略 `service_id`。

```toml
[meta]
name = "terms"
version = "1.0"
enabled = true

[task]
skills = ["terminology_review"]
service_id = "review"

[tools]
allowed = ["query_scoped_entries", "read_entries", "lookup_terminology"]
```

- `name` 默认取文件名去掉后缀，`version` 默认为字符串 `"1.0"`。修改模板时更新版本。设置 `enabled = false` 可禁用模板。
- `skills` 引用现有技能。模板与任务声明的技能合并去重。各技能所需的工具必须在实际授权中。
- 省略 `allowed` 时沿用已有权限，`allowed = []` 会使整个批次无法受理。列出的工具只能收窄任务申请和父请求已有的只读授权。
- `service_id` 必须引用装配方允许的服务。模板固定服务后，任务不能指定另一服务。模板和任务都未选择服务时使用原调查客户端。不要在模板里保存密钥、地址或提示词正文。

桌面版在准备有调查权限的模型回合时从后台读取本地配置。模板目录解析失败会停用自定义模板，模型文件解析失败会停用别名。修复后在下一次准备时重新加载。

## 开发者装配与回退

`build_runtime({"entrypoint": "gui"})` 自动接入桌面调查。需要临时停用时可传入 `assistant_agents_enabled=False` 作为启动设置，保留原结果回查。CLI、MCP 和未指定桌面入口的宿主不自动启用。显式提供 `assistant_agent_resources` 时优先采用宿主配置。

示例中的 `resources` 是原有的调查资源字典，包含可信的 `scope_for`、`grants_for`、`client_factory`、`window` 和共享的 `outbound`。装配方负责从已有服务配置取得 `LLMConfig`，不得从模型参数中构造服务配置。

```python
from pathlib import Path

from transbridge.bootstrap.composition import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.smart_assistant.agents import AgentModels, AgentTemplates


def build_review_runtime(resources: dict, directory: Path, review_config: LLMConfig):
    templates = AgentTemplates(directory)
    models = AgentModels({"review": review_config})
    options = dict(resources, enabled=True, templates=templates, models=models)
    runtime = build_runtime(use_cases={"assistant_agent_resources": options})
    return runtime, templates, models
```

可独立省略 `templates` 或 `models` 以关闭对应扩展。若只启用模板，请同时省略模板中的 `service_id`。指定的服务未配置、不可用或窗口不足时，整批拒绝，不会自动改用默认模型。实际请求同时受共享出站预算和所选服务的 `max_concurrent` 限制。

## 各项功能

桌面默认开启下列各项。自行提供 `options` 的宿主则需按需添加对应的布尔选项。

| 选项 | 启用后的行为 |
|---|---|
| `edits_enabled` | 在有修改要求的请求中，先查看原文、译文和调查依据。有分歧时选择一条建议。选择只记录偏好。确认卡提交前再次检查原值，一批中有任何一条过期就停止整批。成功后可在本轮撤销。 |
| `messaging_enabled` | 主助手可将当前请求中的用户原文片段补充给指定调查。也可复制进度窗口的“补充调查 运行标识”，在下一行填写材料后发到本会话。进度窗口区分等待、已送达和未送达。变更目标、权限或选区仍需修订请求。 |
| `resume_enabled` | 请求尚未结束且调查有结果时，进度窗口显示可复制的“继续调查 运行标识”。用户发送这条指令后才可基于原材料开始新尝试，可能再次计费。暂停中的任务用“继续”按钮恢复。 |
| `projects_enabled` | 每个工程、版本和请求分别绑定读取授权。跨工程汇总页先显示来源，勾选后点“确认授权并汇总”才读取内容。切页、关闭或撤权即清空，汇总内容仅供查看。 |

桌面版自动从原请求绑定工程选区。自定义宿主启用多工程时，移除示例中的 `scope_for` 和 `grants_for`，在获得每个工程的授权后分别绑定资源。下面的 `context` 是目标会话的请求上下文，工作台、有效术语、只读工具和权限检查均来自该工程。模型不能指定本地路径。

```python
projects = runtime.use_cases.resolve("assistant_agent_projects")
projects.authorize(
    context, request_id, workbench=project_context, terminology=effective_snapshot_provider,
    tools=approved_queries, current=is_project_and_permission_current,
)
```

权限失效时调用 `projects.revoke(context, request_id)`，关闭工程时调用 `projects.close_project(context)`。重开后重新授权。示例与两工程并行测试见[工程装配用例](../../tests/bootstrap/test_assistant_agent_projects.py)。

## 自定义宿主手动重载

编辑文件后，在后台调用 `templates.reload()`。若有重名、非法字段或格式错误，目录更新失败，保留上一次成功加载的目录。可以用 `templates.catalog()` 检查可用模板。

服务配置更新后调用 `models.reload({"review": updated_config})`，传入完整的服务映射。用 `models.catalog()` 查看当前可用的服务标识。重载后，新调查按新配置计算窗口并记录配置版本。旧运行不会切换客户端。服务变更或撤销、模板禁用以及收窄授权后不再允许的请求，会在下一次检查时停止。

离线用例见 [模板测试](../../tests/smart_assistant/agents/test_agent_templates.py) 和 [模型及并发测试](../../tests/smart_assistant/agents/test_agent_models.py)。
