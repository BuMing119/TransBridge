# S01 审计与跨层依赖

`scripts/audit_modularity.py` 扫描生产文件体量，复用 UI 审计并检查应用、转换、持久化、解析、写入以及助手报告的运行期 UI 引用。类型检查分支不计入运行期依赖。已有 UI 命令继续支持指定文件、目录和豁免查询。规模仅提示复审，结构命中会返回非零退出码。

UI 环按强连通分量中的实际依赖边报告。保留原私有组件访问规则，新增 `private-host-access` 标出通过命名宿主或 `self.parent()` 进入私有状态的路径，分别统计两种口径。[结果与范围](../plan.md)

报告计数使用应用层的 `report_overview`，助手无需装载桌面报告模块；桌面保留原有导入。进度字典的有限数值和类型由任务模型校验，TaskRuntime 发布任务状态。AppContext 的标签、成员权限计算有独立实现，工程身份核对和通知仍在上下文入口。

运行 `pytest tests/contracts/test_codebase_modularity_audit.py tests/contracts/ui/test_ui_modularity_audit.py tests/contracts/test_task_runtime.py tests/smart_assistant/postprocess/test_report_system.py`。审计用例覆盖类型引用、新环边、规模提示和公开宿主字段的私有访问。用两个散列种子额外核对同一目录的 CLI 输出顺序。
