# 用 Python 控制运行中的翻译工作台

**草稿 · 2027-01-02 · Windows 主工作台已接入，发行环境待验收**　功能标识 `workbench-python-api`。[FR36 需求与验收](../../docs/requirements/workbench-python-api.md) 定义用户行为，[ADR-060 提议](../../docs/adr/060-workbench-python-api.md) 规定接口与会话边界。见[使用步骤](../../README.md)、[工作区脚本指南](../../src/transbridge/resources/codex/API.md)和[首次实施与验证记录](../../docs/changelogs/workbench-python-api/story-01-to-12/2027-01-01-001-workbench-sdk.md)。

**依据**　[现有需求](../../docs/requirements.md) 中 FR7.13.5、FR19、FR24、FR25、FR27、FR30、FR32、FR34 和 [FR35 桌面交互](../../docs/requirements/desktop-interaction-and-logging.md)。沿用[助手工具复用桌面功能](../assistant-shared-business-tools/plan.md)的应用能力。

## 交付目标

在 Windows 开始页或主工作台「AI 翻译」旁点一次「在 Codex 中打开」，在共享的「TransBridge 工作台」中发起新对话。正常打开时不弹面板、不自动发送消息。仅在启动失败时提供工作区路径和手动打开方式。即使没有选中词条、没有配置内置模型也能使用。 初始化一次后可在 Codex 侧直接提出工作台需求，自动发现并按需启动 TB。

用户在对话中决定要看什么、何时修改或撤销。要求先看差异时，Codex 只在对话里列出修改前后的译文。要求直接修改时，Codex 用脚本把修改应用到原工作台。程序无法验证对话意图，调用写入接口就会执行。

连接绑定发起窗口，未开工程时即可接入。支持在原对话中新建、打开或切换本地工程和翻译版本。可从空工程登记首个来源，或按需切换该版本内的文件。Codex 可读取词条、术语及相关对话，筛选、选择、定位、展示结果，修改译文和阶段，核对结果并撤销。批量翻译、校对、词典、文件读写、ParaTranz 与正式术语同步均复用桌面业务。智能助手和 Codex 也可处理指定的安装包、下载或迁移原版、打包和发布汉化。未打开的工程只列摘要。任意改配置、无人值守发布、自动长期记忆和其他平台均不在首发范围。CLI 和独立 MCP 保持原状。

## 实施进度与需求对照

已用 Windows 独立 Python 进程和合成工程验证工作区连接脚本、整份文件分页读取、工作台控制、直接写入与保留手改的撤销。已验证嵌入式解释器组装、跨版本通信、许可证收集，以及一万和十万条词条的读取。最初启动测试替换了系统 URL 处理器。第三阶段另测 Windows 深链、预填和真实管道，正式安装包待验。详见[直接操作验证记录](../../docs/changelogs/workbench-python-api/story-01-to-12/2027-01-01-003-direct-codex.md)。

| 需求 | 任务 | 验收重点 |
|---|---|---|
| FR36.1 双向启动 | S01、S03、S12、S17、S24、S25 | 保留 TB 预填，初始化后可从 Codex 项目新对话直接连接 |
| FR36.2 会话生命周期 | S02、S03、S04、S18、S24、S25 | 保持独立会话，按钮仅替换按钮会话，切换目标后旧操作立即失效 |
| FR36.3 实时状态 | S04、S05 | 启动选区、当前选区、跨页、未保存译文及草稿占用 |
| FR36.4 自定义分析 | S05、S07 | 运行脚本分组，完整返回准确目标 |
| FR36.5 工作台控制 | S06、S07 | 按实际查询返回计数，支持选择、定位、临时展示和恢复 |
| FR36.6 术语与对话 | S08 | 参考资料与修改目标分开 |
| FR36.7 直接修改 | S09、S10 | 整批应用，任一冲突则整批拒绝 |
| FR36.8 保存与撤销 | S10、S11 | 同会话核对操作，重复请求不重做，撤销保留后续修改 |
| FR36.9 发布与兼容 | S01、S02、S12 | 安装升级、数据隐私、旧脚本拒绝写入 |
| FR36.10 对话中的模组任务 | S13～S16、S23 | 两个入口的业务结果一致，预览隔离，修改目标后不能提交旧请求 |
| FR36.11 工程与标签 | S18、S23、S24 | 无工程接入与工程、版本导航、同版本主动换文件、旧引用与迟到提交失效 |
| FR36.12 翻译 | S19、S23 | 批量范围、当前供应商、独立归属、重连、停止和重合入 |
| FR36.13 文件 | S20、S23 | 首次登记、追加、词典和写回 |
| FR36.14 协作 | S21、S23 | 绑定与传输、双向术语、确认和失败核对 |
| 全部 | S22、S23 | [按助手实际业务对照](coverage.md)，双窗口合成场景和 SDK 文档 |

## 编程体验

**整文件分析。** 即使工作台有筛选条件、没有选中词条，以下脚本仍会扫描整个文件。按完整原文分组，找出至少三种不同非空译文对应的所有行。排除空白译文，保留其余文本原值。

~~~python
from collections import defaultdict

from transbridge import sdk as tb

with tb.connect() as app:
    start = app.context.snapshot()
    groups = defaultdict(lambda: defaultdict(list))
    with app.data.entries.scan(scope="source", fields=("original", "translation")) as rows:
        for row in rows:
            if row.translation.strip():
                groups[row.original][row.translation].append(row.ref)
        hits = [ref for variants in groups.values() if len(variants) >= 3
                for refs in variants.values() for ref in refs]
        view = app.ops.workbench.show_results(
            hits, title="同原文多种译法", select="all", focus="first",
            expected_view=start.view_revision,
        ).wait(timeout=10)
    print(view.count, view.selected_count, view.focused_ref)
~~~

同一原文有「甲、甲、乙、丙、空白」五条，另一原文有「丁、戊」两条时，应展示并选中前四条，焦点落在显示顺序的首条。零命中时显示空结果，没有焦点。退出脚本后仍可在原工作台查看并退出结果。

**筛选和定位。** 在现有筛选上找 Dwemer，选中前两条并定位第一条。每一步用上一步实际返回的视图修订。

~~~python
from itertools import islice

from transbridge import sdk as tb

with tb.connect() as app:
    workbench = app.ops.workbench
    view = workbench.filter(
        search_field="original", search_query="Dwemer",
        expected_view=app.context.snapshot().view_revision,
    ).wait(timeout=10)
    scope = app.context.capture_filtered(expected_view=view.view_revision)
    refs = [row.ref for row in islice(scope.entries(), 2)]
    if refs:
        selected = workbench.select(refs, mode="replace", expected_view=view.view_revision).wait(timeout=10)
        workbench.focus(refs[0], select=False, expected_view=selected.view_revision).wait(timeout=10)
~~~

**直接修改。** 用户明确要求把打开时选中词条中的「矮人遗迹」改为「锻莫遗迹」时，可执行下面的脚本。打开后即使改选了其他行，仍读取原选区的最新已提交值。要处理当前选区，省略 `at="launch"`。

~~~python
from transbridge import sdk as tb

with tb.connect() as app:
    target = app.context.capture_selection(at="launch", for_edit=True)
    changes = [
        tb.TranslationEdit(row.ref, translation=row.translation.replace("矮人遗迹", "锻莫遗迹"))
        for row in target.entries() if "矮人遗迹" in row.translation
    ]
    if changes:
        operation_id = tb.new_operation_id()
        print(operation_id, flush=True)
        op = app.ops.translation.apply(target, changes, operation_id=operation_id)
        print(op.id, op.status, op.count)
~~~

修改前完整读取目标，并保留操作 ID。响应丢失时，在同一会话用 `app.ops.history.status(operation_id)` 核对，结果不明时不要重发。用户要求撤销时，先保留新的 `undo_id`，再调用 `app.ops.history.undo(operation_id, operation_id=undo_id)`。用 `count` 和 `conflict_count` 告知用户实际撤销和因冲突保留的条数。

### SDK 与工作台

- `tb.connect()` 使用本次启动标识，支持显式传入 `launch_id`。通过 `app.info` 核对版本、能力、`can_edit`、字段及调用限制。旧脚本使用的建议和撤销申请方法必须报错，不得转为直接写入。
- `app.context.snapshot()` 读取当前状态。`app.events.changes_since(cursor, timeout=...)` 有界等待，事件丢失时重取快照。
- `app.data.entries.scan(scope=...)` 的查询目标分别为打开时选区 `launch`、当前选区 `selection`、当前筛选结果 `filtered` 和整个文件 `source`。按引用读取用 `read(refs)`。术语与对话分别用 `app.data.terminology.lookup(term)`、`app.data.dialogue.context(ref)`。
- `app.ops.workbench` 的视图操作返回操作引用，脚本用 `wait()` 等待。超时不自动取消。`app.ops.history.cancel(id)` 只对可取消的在途操作生效，不回滚已应用的修改。

下面是筛选示例的合成请求。窗口核对会话和视图修订，在 Qt 线程应用筛选。分页器完成加载后，脚本才能取得实际命中数和新修订。用户已改动筛选时返回 `VIEW_CHANGED`，停止后续选中与定位。

~~~json
{
  "version": [1, 0],
  "request_id": "r17",
  "grant_id": "g4",
  "operation_id": "op9",
  "method": "workbench.filter",
  "timeout_ms": 10000,
  "params": {"expected_view": 22, "search_field": "original", "search_query": "Dwemer"}
}
~~~

## 复用的调用链

| 既有路径 | 职责 |
|---|---|
| [助手装配](../../src/transbridge/ui/shell/tool_windows.py) → [助手面板](../../src/transbridge/ui/tools/smart_assistant/panel.py) → [顶部信息](../../src/transbridge/ui/tools/smart_assistant/panel_header.py) | 通过发起窗口注入入口，独立于内置模型配置。 |
| [MCP 入口](../../src/transbridge/entrypoints/mcp.py) → [headless](../../src/transbridge/entrypoints/headless.py) → [适配器](../../src/transbridge/smart_assistant/mcp/adapter.py) | 保留原有无界面入口，运行中工作副本由发起窗口提供。 |
| [AppContext](../../src/transbridge/ui/context.py) → [工作台预览](../../src/transbridge/ui/workbench/step2.py) → [真实选区](../../src/transbridge/ui/workbench/row_selection.py) | 捕获真实选区、筛选、焦点与草稿占用。 |
| [ProjectRowsCollection](../../src/transbridge/ui/project_rows.py) → [ProjectStore](../../src/transbridge/persistence/project_store/repository.py) | 按键读取工作副本，分页扫描时固定读取版本。 |
| [分页器](../../src/transbridge/ui/workbench/project_paging.py) → [驻留行](../../src/transbridge/ui/workbench/resident_rows.py) → [表格](../../src/transbridge/ui/workbench/translation_table.py) | 在原表格控制选区、焦点和临时结果。 |
| [编辑规则](../../src/transbridge/application/workbench_edits.py) → [投影核对](../../src/transbridge/ui/entry_projection.py) → [工程命令](../../src/transbridge/application/projects/gui_facade.py) → [生命周期](../../src/transbridge/application/projects/lifecycle.py) | 复用现有行比较、双修订与锁内提交。 |
| [构建](../../build.bat) → [PyInstaller](../../transbridge.spec) → [安装器](../../installer/setup.iss) | 为安装版提供独立 Python 解释器和 SDK。 |

## 实施顺序与验收

S01～S04 先走通打开和读取。S05～S07 验证分析与视图控制，S08 可并行。S09～S11 依次验证修改、保存与撤销。S12 汇总安装和真实客户端联验。

### S01 验证真实 Windows 客户端通信

- 已用 Windows、仓库 Python 3.12.12 和两个独立解释器完成合成计数 3 与窗口子进程联验。早期 AF_PIPE 探测返回 WinError 2。命令沙箱访问管道或凭据出现 WinError 5，在沙箱外复测通过。已检查 Codex 26.1218.14179.0 的协议注册，URL 处理器测试使用替身。
- 仍需从真实 Codex 工作区运行 `scripts/probe_workbench_connection.py`，对照普通终端，记录系统、客户端版本、沙箱策略、访问受限和允许执行的结果。用合成工程测试双窗口、错误凭据、半连接、无响应对端和退出中断，确认所有等待有上限。

### S02 绑定发起窗口和会话

- 标准库 SDK 通过仅限本机当前用户的 Windows 命名管道通信，双向认证并限制 JSON 消息长度。拒绝不兼容版本、未知方法、非法参数和重复字段。凭据及翻译正文不得写入诊断日志。
- 会话不设固定时限。模拟长时间使用、空闲及最小化，确认命令仍可复用。手动切换文件、工程或版本以及关闭工程时保留命令，作废此前操作的目标。关闭窗口撤销全部会话，再次点击入口仅撤销该按钮的原命令。核对发现记录仅含本机端点和协议版本，凭据随会话撤销。验证多次连接不泄露线程和句柄，关闭时释放等待与后台任务。
- 同一会话一次只接入一个脚本。脚本退出释放行引用、捕获范围及游标。新脚本可用本次启动命令重连，按操作 ID 查询本会话的结果。

### S03 从当前工作台打开 Codex

- 验证工作台按钮一次点击唤起 Codex。打开成功后，工作台不增加操作面板。切换 TransBridge 界面语言后，核对预填消息随之变化，工作区随附的 Markdown 文档始终使用英文。用户没发送指令时，不触发模型调用或工程更改。启动文本不含译文、凭据或数据库路径。
- 验证所有窗口均打开系统“文档”下的 `TransBridge\Codex\TransBridge 工作台`，核对预填中的实时目标和工程资料目录。
- 验证原工作区和改写过的说明始终保留。首次复制需核对目录身份，重开时不覆盖已有脚本和资料。
- 检查真实 Codex 对新目录的信任提示、预填内容、用户未发送首条消息及脚本执行受限场景。覆盖两个实例、未开工程、助手绑定别处、内置模型未设置、空选区、含中文空格及特殊字符的路径、键盘操作和窄窗缩放。
- 模拟缺少协议处理器，核对失败提示中的工作区路径和手动启动命令。脚本通过 `"<解释器>" -I -m transbridge.sdk --launch <本次标识> <脚本路径>` 在外部运行。

### S04 核对实时状态和真实选区

启动时跨页选中三行，另有十条标记。脚本连接前修改其中一条译文并改选五行。启动选区应返回原三行和最新已提交但未保存的值，当前选区应返回新五行。未提交的草稿只报告占用。另测空选区、空筛选、筛选未就绪、事件丢失和整窗关闭。

### S05 分页读取与自定义分析

在有筛选但未选中任何行时运行第一个脚本，应覆盖整个文件。按完整词条身份读取，验证同文不同身份、标签、删除行、过期游标、超长行和中途退出。分页期间内容变化返回 `READ_STALE`，脚本丢弃该轮汇总后重新扫描。后台分批读取，首批返回不等待全量加载。

### S06 筛选、选中与定位

运行第二个脚本，确认定位第一条后仍选中两条。另测筛选命中四条、只选中其中三条，分别应读到四条和三条。选择包含非法引用时保留原选区。屏外定位不清除筛选，不打断输入法组合、恢复中的草稿或对话编辑。用户改动筛选或排序后，旧操作不能抢回焦点。

### S07 在原工作台展示并恢复结果

分页工作台用 `show_results` 分片接收引用，校验完整后一次展示。测试四条、零条、重复及歧义引用、分片中断和迟到的旧查询。脚本退出后，用户仍能退出结果并恢复原筛选、排序、选区和焦点。脚本调用 `restore_view` 不得覆盖用户后续操作。未分页且超过 200 行的来源须先保存并重新打开才能展示临时结果。

### S08 查询有效术语和关联对话

选中三条，另查两句同主题对话。两句参考可读，本批修改目标仍为原三条。缺失说话人或关系时明确返回未知，不能按表格位置推断剧情。覆盖关联过多、跨主题、无术语、同名异作用域和切换术语方案。离线且无内置模型配置时也能查询。

### S09 按对话要求直接修改

- 对照两类指令。「先列出差异」时 Codex 只在对话展示差异。「按这个规则修改」时调用 `translation.apply` 直接应用传入的一批修改。
- 用 `capture_selection(for_edit=True)` 捕获目标，完整读取后再修改。改选不改变已捕获的行。验证对非目标行、重复引用、非法阶段和超限输入的拒绝。空白规范化、清空译文及阶段联动遵循原工作台规则，无实际变化返回 `unchanged`。
- 读取后用户修改了 30 条目标中的两条，提交时整批拒绝，另外 28 条也保持原值。遇到草稿占用、不可编辑、修订变化或视图投影不一致也不部分写入。保留用户输入和光标。

### S10 整批提交与核对保存结果

- 写入前登记会话、操作 ID、请求和原值。按实际键复核目标与修订，锁内再检查会话，通过既有工程命令一次更新工作副本。相同 ID 和内容最多执行一次，同 ID 不同内容报错。旧方法调用应失败且工程不变。
- `staged` 表示已应用到工作台，保存后按工程回执区分 `saved`、`save_failed` 和 `superseded`。覆盖保存前再次修改、刷新失败、提交后响应丢失与重启后的回执核对。没有充分证据时返回 `unknown`，禁止自动重放。重启不恢复旧会话。

### S11 直接撤销有依据且未被改动的行

应用 28 条后手动修改一条。同会话调用 `history.undo`，应直接撤销其余 27 条，返回 `count=27`、`conflict_count=1`。缺少提交依据或后来变动的行须保留。若待撤销的 27 条在最后提交前又发生冲突，整批逆向修改失败。测试同 ID 重试、无关条目变化、回执缺失和错误会话。按键读取，单行修改和撤销不加载整个文件。

### S12 打包、真实客户端验收与回退

- `build.bat` 在 PyInstaller 生成后、许可证收集前调用 `installer/workbench_sdk.py`，将 Windows x64 嵌入式 CPython 3.14.11、标准库和 SDK 装入 `_internal/automation/`。离线构建用 `TRANSBRIDGE_WORKBENCH_PYTHON_ZIP` 指定同一官方归档。归档或隔离校验失败时终止构建。
- 在无系统 Python、uv 和内置模型配置的干净 Windows 环境，用含中文和空格的路径安装正式包。用合成工程演练打开、读取、分析、视图恢复、直接修改、保存与撤销。另测无 Codex、目录未受信任、两个实例、进程退出、升级及卸载。记录版本、安装体积、许可提示、脚本、屏幕结果和回执，评估更新成本。
- 发布前回归内置助手、CLI 和 MCP。若通信隔离、写入、恢复、交互或安装许可不达标，暂停发布，结束会话，退出临时视图并核对在途提交及保存结果。保留用户工作区和已有操作记录。

### S13 共用后台任务和双入口

- 工作台通过 `app.ops.tasks` 发现、启动、查询和取消任务。内置助手使用原有工具与确认流程。验证参数、操作 ID、跨会话隔离、撤权、关闭和取消关闭。

### S14 归档与增量翻译

- 复用[增量翻译流水线](../fomod-incremental-translation/plan.md)。在两个入口用合成安装包验证旧译继承、插件配对、人工改译、重试、打包及目标被替换。检查 Codex 解包、对比、筛选与压缩。

### S15 Nexus 原版和工程

- 对照 [FR37](../nexus-mods-integration/plan.md) 验证本机记录与联网结果、页面和版本选择、下载、关联及多版本迁移。迁移刷新撤销原命令后由工作台显示结果与备份位置。

### S16 汉化包与远程结果

- 仅收录选定的成品文件，复用 FOMOD 审校证据。离线模拟发布预览、单次确认、失败和结果核实，检查未确认、账号变化、同名替换及未知结果时不会自动重发。真实发布联验须另选明确授权的测试目标。

## 第三阶段　由 Codex 控制工作台

S17 和 S18 提供入口和会话边界。S19～S21 共用窗口队列和冻结的来源身份，可以分别实现。S22 在全部业务接通后统一验收。

### S17 主界面入口与共享工作区

- [x] 移动 `ui/workbench/workflow_actions_view.py` 中的入口并移除助手重复按钮，复用主窗口的 Bridge 和 Launcher。用中英文、空工程、键盘与窄窗口验证可达性。
- [x] 调整 `ui/coordinators/codex_*` 的目录分配、无损复制和按窗口预填，核对旧目录、重名、重命名、重复打开和手动降级。

### S18 同版本来源和本地工作

- [x] 在 `application/workbench_api` 与 `ui/coordinators/workbench_*` 分离启动身份与来源代次。验证空工程、A→B→A、编辑占用、迟到合入、旧游标、重连与手动切换。
- [x] 通过 `desktop_actions/project.py` 和既有工作台命令分页列工程、文件，查询状态、统计及标签，按精确目标增减标签。验证空选区、歧义和跨页。

### S19 翻译、质量与历史

- [x] `desktop_actions/translation*` 共用桌面翻译设置和执行器。预览与启动使用同一范围，核对普通、混合、润色与严格校对。兼容助手原有调用者。
- [x] 在 `application/tasks`、`desktop_actions/reports.py` 和任务存储适配处保护归属与提交证据。验证暂停、继续、停止、重连、手改保留、不重算、报告定位及双窗口并发。

### S20 导入、词典和导出

- [x] `desktop_actions/sources.py` 复用解析、登记及追加，`dictionary.py` 调用词典流程，`export.py` 复用原格式写回与 JSON 导出。用空工程和分页工程验证格式、撤销连接、路径、备份、显式覆盖和部分失败。

### S21 ParaTranz 与正式术语

- [x] `desktop_actions/paratranz.py`、`transfer/` 和 `term_sync.py` 接到项目、传输和同步服务。模拟查询、切账号、预览失效、确认、传输和重试，核对入站仅写草稿。禁止真实发布。

### S22 联合验收与回退

- [x] 更新英文工作区指南及中英文入口说明。用真实主窗口、模拟模型和两份含重复编号的文件核对套词典、翻译未译对话、严格校对、选中问题行。分开记录 Windows 实际深链、命名管道、模拟业务和模型实测。
- [x] 完成相关回归、Ruff、差异检查和[本阶段记录](../../docs/changelogs/workbench-python-api/story-17-to-22/2027-01-02-001-desktop-actions.md)。回退时结束本次会话，保留共享目录、每个工程的旧工作区、工程存储和已保存的成果，按原入口重新连接。无须更改文件格式、模型配置或 Codex 全局设置。

### S23　补齐助手业务差异

- [x] 经确认配套修改 API 供应商、服务地址和模型。防止未获同意的服务凭据复用，检验旧配置修订、统一设置和模拟请求。
- [x] 两个入口共用 Excel 目录查询。任务级报告保持连接隔离，补充保存失败的候选及冲突、应用回执查询。
- [x] 在原来源按核对时的版本修订明确采用候选。回归无确认、占用、重试冲突、重复合入和后续手改。
- [x] 按已捕获的活跃任务及修订批量控制。按用户意图分别验证单项、全部、异窗隔离和部分失败。
- [x] 核对原文标记、替代插件登记、归档明细和输出、迁移结果、整批术语审核。保留智能助手原有功能。
- [x] 检查助手、SDK 和业务对照表，完成相关回归及[增量记录](../../docs/changelogs/workbench-python-api/story-23/2027-01-02-001-assistant-parity.md)。

### S24　连接窗口并在同一对话中管理工程及翻译版本

- [x] 在开始页、工作台及 `codex_launch` 支持空窗口和有工程窗口，启动时仅给出当前上下文。复核中英文提示与独立的工程资料目录。
- [x] 在 `application/workbench_api`、SDK 与 `ui/coordinators/workbench_*` 分离窗口授权和业务目标。核对手动切换、关闭工程、重复请求、任务取消及旧命令失效。
- [x] 在 `desktop_actions` 和 Qt 协调器接入创建、打开、版本目录、创建版本与切换。复用异步保存和工程安装。验证脏工程、编辑占用、无效目标和失败后继续。
- [x] 在真实 Qt 主窗口用同一 SDK 连接完成空窗口到工程、版本往返及旧任务误写测试。核对指南与双语说明，跑相关回归并完成[增量记录](../../docs/changelogs/workbench-python-api/story-24/2027-01-02-001-window-session.md)。回退时撤销会话，保留已经创建和保存的本地工程与资料目录。

### S25　从 Codex 工作台自动启动和连接 TB

- [x] 在 `codex_launch` 和 `codex_workspace` 登记首次初始化和固定指南，核对默认说明升级、手改保留、目录替换及按钮兼容性。
- [x] 使用 `infra/workbench_ipc` 和 `sdk` 增加受限窗口发现、选窗、自动启动与并发保护。验证未初始化、单窗、多窗、同名、超时和重启。
- [x] 连接 `ui/app.py`、`workbench_bridge` 和结果视图。每个会话独立维护授权，验证同窗任务、视图、撤销、旧目标和关闭清理。
- [x] 独立进程和合成工作台验收，回归原有按钮及脚本。同步英文指南和双语说明，完成[增量记录](../../docs/changelogs/workbench-python-api/story-25/2027-01-02-001-auto-connect.md)。回退时停用自动发现并保留按钮及用户资料。

### S26　自动处理内部状态，只向用户确认业务选择

- [x] 审查工作台按钮、工作区和选窗。按工程、版本与文件定位，验证重名、加载、无关窗口忙、丢失申请答复、空闲监听恢复及用户资料保护。
- [x] 审查选区、筛选、读取、工程和版本切换。只在安全读取或尚未开始的阶段等待，保留原目标和人工输入。验证切换、保存、取消和编辑冲突。
- [x] 审查任务、译文与撤销回执，覆盖翻译和质量报告、词典、标签、导入导出、归档、FOMOD、Nexus、ParaTranz 与术语同步。失联后按原授权查回，不重放操作。
- [x] 联合回归窗口、SDK、原助手业务和远端模拟，更新中英文说明与[增量记录](../../docs/changelogs/workbench-python-api/story-26/2027-01-02-001-automatic-recovery.md)。回退时关闭新会话和监听，保留工作区、用户修改、已保存成果及远端操作证据。

## 接口限制与验证方法

- 每页默认 50、最多 200 条，消息体上限 1 MiB，单次直接选择和单批修改各至多 200 条。单行超限明确报错，不截断原文、译文或身份。管道空闲 120 秒关闭，游标空闲 60 秒失效，均不结束工作台会话。每连接最多 8 个活动游标、10 万个行引用。实际额度以 `app.info.limits` 为准。
- 用一万和十万条合成来源测首次与热查询、屏外选区、重复连接及取消。记录 P50/P95、峰值内存、SQL 读取量和 Qt 事件延迟，单独记录冷启动与分页等待。热状态查询 P95 目标 100 ms，单次新增主线程工作目标 8 ms 以内。十万行实测见首次实施记录，仍需跟踪垃圾回收长停顿。
- 按任务先跑聚焦测试，再跑 `uv run ruff check src tests` 和 `uv run ruff format --check src tests`。双进程和外部系统用 `integration`，长基准用 `slow`，只有实际调用模型的用例用 `llm`。普通回归不需模型账户。
