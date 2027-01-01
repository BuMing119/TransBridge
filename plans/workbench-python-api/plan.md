# 用 Python 控制运行中的翻译工作台

**草稿 · 2027-01-01 · Windows 开发版已接入，Codex 桌面与发行环境待验收**　功能标识 `workbench-python-api`。[FR36 需求与验收](../../docs/requirements/workbench-python-api.md) 定义用户行为，[ADR-060 提议](../../docs/adr/060-workbench-python-api.md) 规定接口与授权边界。见[开发版启动步骤](../../README.md)、[工作区脚本指南](../../src/transbridge/resources/codex/API.md)和[实施与验证记录](../../docs/changelogs/workbench-python-api/story-01-to-12/2027-01-01-001-workbench-sdk.md)。

**依据**　[现有需求](../../docs/requirements.md) 中 FR7.13.5、FR19、FR24、FR25、FR27、FR30、FR32、FR34 和 [FR35 桌面交互](../../docs/requirements/desktop-interaction-and-logging.md)。沿用[助手工具复用桌面功能](../assistant-shared-business-tools/plan.md)的应用能力。外部 Python 客户端有独立的连接、范围和操作记录，故单独立项。

## 交付目标

从智能助手点「在 Codex 中打开」，在对应翻译工程的专属工作区开始对话。Codex 读到本次连接的 API 说明，自己写脚本、运行并检查结果。用户在**原来的 TransBridge 窗口**看到筛选、选区和定位变化，审核译文差异，应用后可撤销。内置模型未配置也能使用。

| 里程碑 | 可现场演示的结果 | 完成条件 |
|---|---|---|
| A 连接并读取 | 「我正在翻哪个版本？读一下我选中的三句。」返回启动时选中的三行及最新已提交但尚未保存的译文 | S01～S04，真实客户端连通性有记录 |
| B 编程控制 | 「找出同一原文有至少三种非空译法的记录，全部选中并跳到第一条。」用户可以恢复原视图 | S05～S07，无专用异译工具 |
| C 协作修改 | 「结合术语润色这些句子。」本机审核后原子提交，更新工作台，能区分未保存、已保存和冲突，可撤销 | S08～S11，整条写路径通过后才启用 |
| D 可分发 | 普通 Windows 用户从安装版启动，关闭、重开、升级后仍能核对操作 | S12，真实桌面验收与回退演练通过 |

首发只操作本窗口已打开的正式本地 Project、Variant 和当前登记来源。读取其他来源、自动切工程、任意改配置、上传、覆盖导出文件、无人审核写入都不在首发范围。保留现有内置助手、CLI 和 MCP。技能、跨版本迁移、自动人物知识库、其他客户端和系统平台按后续需求立项。不会重新启用已暂时取消的 FR31 自动长期记忆。

## 开发版进度

| 任务 | 已实现和验证 | 待验条件或限制 |
|---|---|---|
| S01～S03 | 当前用户本机管道、凭据发现、授权、独立 SDK、窗口入口、专属工作区和手动命令。真实 Windows 子进程连通，自动化测试替代了系统 URL 处理器 | 用真实 Codex 桌面检查双窗口、目录信任、预填消息、拒绝及获准执行。仅在握手后显示已连接 |
| S04～S07 | 真实选区、草稿占用、工作副本、分页查询、筛选定位、临时结果和恢复。下列三个脚本已在合成数据上联验 | 临时结果需要分页来源。未分页且超过 200 行的来源须先保存并重新打开。10 万行实测见实施记录，需继续观察垃圾回收长停顿 |
| S08～S11 | 术语和同主题对话查询、逐项送审、批准子集原子提交、回执核对、部分撤销和本机历史 | 参考权限独立。同主题关联过多会明确报错。送审开关另行启用，实际修改和撤销须在原窗口确认 |
| S12 | 可选的 Windows x64 嵌入式 CPython 3.14.11 与 SDK 组装、跨版本通信、许可证收集接线和临时安装升级测试 | 尚未构建并在无系统 Python 的干净机器上完整演练。安装版入口保持关闭 |

开发时仅在 Windows 源码环境设置 `TRANSBRIDGE_WORKBENCH_API=1`。设置 `TRANSBRIDGE_CODEX=0` 可只生成连接命令，`TRANSBRIDGE_WORKBENCH_EDITS=1` 开放送审和历史。先用合成工程，切换工程、版本、来源或关闭窗口时撤权。回退时先断开授权、退出临时视图、核对在途提交和保存结果，再取消对应开关并重启。保留用户工作区和外部操作记录。

## 需求与 Story 对照

| 需求 | 对应任务 | 验收重点 |
|---|---|---|
| FR36.1 打开当前工程 | S01、S03、S12 | 真实客户端连接到发起窗口，未连接时如实提示 |
| FR36.2 授权与撤权 | S02、S03、S04 | 权限独立，改选不扩权，旧授权失效 |
| FR36.3 实时状态 | S04、S05 | 启动选区与当前选区、跨页、未保存译文及草稿占用 |
| FR36.4 自定义分析 | S05、S07 | 运行脚本分组，完整返回准确目标 |
| FR36.5 工作台控制 | S06、S07 | 授权范围内的计数、选择、定位、临时展示和恢复 |
| FR36.6 术语与对话 | S08 | 参考范围与可改范围独立 |
| FR36.7 审核与应用 | S09、S10 | 用户批准的具体子集整体提交或重新核对 |
| FR36.8 保存与撤销 | S10、S11 | 断线核对、重复请求和有冲突时的部分撤销 |
| FR36.9 发布与兼容 | S01、S02、S12 | 安装升级、数据隐私和关闭后的原有功能 |

## 编程体验

下面用一段可作为契约测试输入的脚本定义目标。用户已授权当前来源读取和视图控制。分组只比较原文完整字符串，同一译法重复出现不增加种类，排除空白译文，保留其余文本原值。领域筛选规则由脚本自行决定。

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

示例固定数据为同一原文的「甲、甲、乙、丙、空白」和另一原文的「丁、戊」。应展示并选中前四条，焦点在结果显示顺序的首条。零命中显示空结果，没有焦点。脚本结束后保留工作台结果及退出按钮。大量数据可由脚本分块处理，SDK 分页取值，结果引用分片提交后一次安装。服务端不认识“三种译法”这个条件。

如果用户只想「在现有筛选上找 Dwemer，选中前两条并定位第一条」，可以直接调用工作台操作。每个完成结果都带回实际视图修订。这里假定用户已授予当前来源读取和视图控制。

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

第三个脚本为启动时选中的词条提出修改，假定用户已允许送审。即使连接前改选了其他行，脚本仍读取启动选区的最新已提交值。若要处理当前选区，省略 `at="launch"`，超出授权时须先由用户扩权。SDK 不调用内置模型。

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
        op = app.ops.translation.propose(target, changes, operation_id=operation_id)
        print(op.id, op.status)
~~~

这里是演示批量替换的固定样例，不代表通用译名规范。真实调用先保留操作 ID，超时后用原 ID 核对，禁止生成新 ID 重发。外部脚本可退出，审核由 GUI 继续持有。已断开授权的历史只在原工程本机核对。

### SDK 最小公开面

| 对象 | 首发方法与结果 | 边界 |
|---|---|---|
| `tb.connect()` | 读取本次启动器传入的明确绑定，返回可关闭的连接。也允许显式 `launch_id` | 缺少标识、凭据、连接许可或版本不兼容均拒绝，禁止猜测窗口 |
| `app.info` | 协议和应用版本、能力、限制 | 先发现可用项，禁止把不存在的能力显示为空数据 |
| `app.context` | `snapshot()`、`capture_selection()`、`capture_filtered()` | `capture_selection()` 取当前选区，`capture_selection(at="launch")` 取启动选区。状态按可读范围返回计数和行引用，详细字段分页读取 |
| `app.data.entries` | `scan(scope=..., fields=...)`、`read(refs)` | 授权范围可比查询目标大，反向禁止。跨页保持读取版本，引用绑定范围 |
| `app.data.terminology`、`app.data.dialogue` | `lookup(term)`、`context(ref)` | 限已准许的有效术语和对话关系，标注省略、未知或无可用关系 |
| `app.ops.workbench` | `filter()`、`select()`、`focus()`、`show_results()`、`restore_view()` | 返回操作引用，`wait()` 在外部等待，回读实际结果。超时不等于已取消 |
| `app.ops.translation`、`app.ops.history` | `propose()`、`status(id)`、`cancel(id)`、`request_undo(id)` | 没有远程批准接口，不能用脚本直接确认自己的建议 |
| `app.events` | `changes_since(cursor, timeout=...)` | 有界等待，返回失效类别和新游标，缺页时重新读取 |

### 一次调用如何穿过两个进程

以第二段脚本的筛选为例。SDK 把已校验的参数编码成一个请求，窗口侧再次校验权限和参数。下列值为合成示例，认证已在握手完成。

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

1. 连接端把 grant_id 与握手身份核对，限定操作归属。服务端解析 method 到显式处理器，不按字符串反射 Qt 方法。视图命令由 SDK 预分配操作 ID，重试不重复施加筛选。
2. 在目标窗口的 Qt 线程核对视图 22 和草稿占用，应用筛选。分页器仍在计算时返回操作引用。SDK 的 wait 只在调用脚本里等待，服务端使用短时状态查询或有界等待，不持有工程锁。
3. 只有对应查询实际装入后才返回完成结果，例如 `{"operation_id":"op9","status":"completed","view_revision":23,"count":12}`。若用户先改了条件，返回 VIEW_CHANGED 和当前修订，停止后续选中与定位。每次视图变更成功后，下一步都使用上一步回读的修订。
4. 区分操作和连接。脚本本地等待超时可按 ID 查询，服务器已过期的排队请求不能迟到执行。一次查询连不上时引导检查当前授权，不静默切换目标。

## 实施前的调用链与差距

下文生产模块相对 `src/transbridge/`，测试相对 `tests/`。标为“新增”的路径是实施落点。代码导航以符号为准。

| 已有路径 | 应复用的行为与缺口 |
|---|---|
| [助手装配](../../src/transbridge/ui/shell/tool_windows.py) → [助手面板](../../src/transbridge/ui/tools/smart_assistant/panel.py) → [顶部信息](../../src/transbridge/ui/tools/smart_assistant/panel_header.py) | 窗口延迟创建面板，导航回调已可注入。外部入口需要独立于内置模型的就绪判断。 |
| [MCP 入口](../../src/transbridge/entrypoints/mcp.py) → [headless](../../src/transbridge/entrypoints/headless.py) → [适配器](../../src/transbridge/smart_assistant/mcp/adapter.py) | 正式绑定仅列出 capabilities 和 project-context。旧注册表兼容入口没有当前窗口，不能靠传 project-id 获得活工作副本。 |
| [AppContext](../../src/transbridge/ui/context.py) → [工作台预览](../../src/transbridge/ui/workbench/step2.py) → [真实选区](../../src/transbridge/ui/workbench/row_selection.py) | 已有项目身份、选区和筛选。selected_entry_ids 兼容标记范围，真实选区用 selected_row_entry_keys。需要补齐焦点、草稿、变化游标和就绪信号的窄接口。 |
| [ProjectRowsCollection](../../src/transbridge/ui/project_rows.py) → [ProjectStore](../../src/transbridge/persistence/project_store/repository.py) | freeze_agent_reader 适合按键取值。freeze_entries 返回的读取器不传 keys 会物化全量。query_rows 合并工作副本与标签，需另行保证跨页读版本和撤权。 |
| [分页器](../../src/transbridge/ui/workbench/project_paging.py) → [驻留行](../../src/transbridge/ui/workbench/resident_rows.py) → [表格](../../src/transbridge/ui/workbench/translation_table.py) | 当前查询键含集合、修订、筛选和排序。缺少任意键集的临时结果视图。locate_entry 会清除筛选，select_rows 只增减选择。 |
| [编辑规则](../../src/transbridge/application/workbench_edits.py) → [投影核对](../../src/transbridge/ui/entry_projection.py) → [工程命令](../../src/transbridge/application/projects/gui_facade.py) → [生命周期](../../src/transbridge/application/projects/lifecycle.py) | 已有真实行比较、双修订与锁内提交。批量入口须补上 GUI 可编辑性检查，新增外部归属、去重与撤销记录。 |
| [构建](../../build.bat) → [PyInstaller](../../transbridge.spec) → [安装器](../../installer/setup.iss) | 现有构建产生无控制台 GUI，不能假设安装目录自带可运行脚本的 Python 或独立 MCP 程序。 |

## 实施顺序

先用合成工程走通 S01，再稳定协议。S02 → S03 → S04 交付读取，S04 → S05 → S06 → S07 交付脚本控制。S08 与 S05～S07 可以并行。S09 → S10 → S11 串行锁定写入语义，S12 汇总联验。每项在合并前执行本项测试及其影响到的既有回归。写入、外部启动、SDK 服务分别设开关。

### S01 在真实 Windows 客户端验证跨进程连接

**依赖**　无。先验证风险最高的启动和通信，不依赖完整 SDK。

- **落点与做法**　新增 `scripts/probe_workbench_connection.py` 和 `tests/integration/workbench_api/test_transport.py`，仅传合成挑战与计数。分别启动普通权限的桌面端和从 Codex 工作区调用的外部 Python，记录系统、客户端版本、沙箱策略、必要批准、请求结果及退出时长。先对照普通终端，再测真实客户端的默认策略、拒绝及获准路径。不得读取真实工程。
- **本次已有证据**　Windows、仓库 Python 3.12.12、两个独立解释器。初探 AF_PIPE 在当前命令沙箱内返回 WinError 2。为限制本机用户和支持中止等待，开发版改用可取消的 Windows 命名管道、当前用户访问控制、拒绝远程连接、标准库双向认证和限长 JSON 字节帧。沙箱内访问管道或凭据时遇到 WinError 5，经批准在沙箱外完成合成计数 3 和真实窗口与子进程联验。应用不会自行申请放宽权限。
- **验收**　真实客户端可预测地连中指定实例，错误凭据、半连接、无响应对端、双窗口、禁止访问与退出中断均有界。验证本机限制及用户隔离。若无法满足 ADR-060，记录不支持的环境并用候选适配器重新验证。未通过前不承诺一键连接，不开放生产数据。

### S02 只暴露获准的工作台能力

**依赖**　S01 通过的传输。先用无 UI 假端口完成双进程握手与只读状态往返。

- **落点与做法**　新增 `sdk/` 的协议声明、连接和异常，`infra/workbench_ipc/` 的发现、认证、传输适配器，`application/workbench_api/` 的授权、调度及窄端口，`ui/coordinators/workbench_bridge.py` 负责窗口生命周期。在 `ui/app.py`、`ui/main_window.py` 的装配与关闭路径接线。SDK 仅依赖标准库，保留 `transbridge.__init__` 无 GUI 的导入行为。
- **实现约束**　每次授权有独立生命周期。协议主版本、请求 ID、方法白名单和参数类型先验，非法、非有限值、超限、重复字段和未知方法拒绝。IO 线程不得直接访问 Qt。用已有 queued 调度模式传递本地命令和结果，补齐异常、取消、超时返回。关闭先禁止新请求，撤销未提交命令，释放等待与 Worker，再释放窗口和运行时。
- **验收**　新增 `tests/contracts/workbench_api/test_protocol.py`，覆盖双端版本、错误映射、撤权后排队命令、恶意字段、凭据不入日志、原文中 token 字样保真。多次连接不泄露线程和句柄。回归 `packaging/test_package_baseline.py`、`integration/entrypoints/test_mcp_stdio.py`。

### S03 从助手打开正确的工程工作区

**依赖**　S02。S01 的手动启动改成可重用的产品入口。

- **落点与做法**　经 `ui/shell/tool_windows.py`、`ui/shell/assistant_navigation.py` 向 `ui/tools/smart_assistant/panel_header.py` 注入入口。新增 `ui/coordinators/codex_launch.py`、`resources/codex/`、`sdk/__main__.py`。以 `config/storage_location.py` 的用户本地目录为定位起点，按安全工程 ID 建专属工作区。软件维护的说明、SDK 示例与用户的 scripts、knowledge 分开，升级遇到用户改写的文件保留原件。翻译数据和数据库路径不进入启动文本。
- **启动契约**　首次告知数据范围、脚本权限和断开方式。按 ADR-060 绑定，预填可复制的调用方式 `"<解释器>" -I -m transbridge.sdk --launch <本次标识> <脚本路径>`。开发环境用已安装项目的 uv 解释器，发布环境见 S12。脚本由 Codex 在外部进程运行，GUI 不接收和运行脚本。静态指南说明先读取能力，按需查询，发生冲突重新读取。工作区不放全局授权或可变的当前会话指针。
- **验收**　新增 `tests/ui/tools/smart_assistant/test_codex_launch.py`。覆盖内置模型未设置、未开项目、助手绑定别处、同名工程、路径含中文空格与 URL 特殊字符、无协议处理器、用户没有发送首条消息、旧窗口和再次点击。区分等待连接、已连接、已断开；握手后才显示已连接。失败时提供重试、工作区路径及手动启动说明。可键盘访问，缩放和窄窗不遮挡现有操作。

### S04 获取实时状态、真实选区和未保存工作副本

**依赖**　S02、S03。完成第一条实际翻译场景。

- **落点与做法**　新增 `ui/workbench/external_control/state_reader.py`、`state_observer.py`、`application/workbench_api/scopes.py` 和 `sdk/context.py`。扩展 `ui/workbench/contracts.py` 的窄接口。捕获 active_version_identity、project_open_generation、active_key、来源登记及命名空间、双修订、collection_revision、dirty、筛选、排序、焦点和选区就绪度。按需取统计，禁止在状态查询中遍历所有词条。
- **读取**　Qt 线程在启动时确认选区完整并固定选区键。大选区绑定不可变的查询结果与选中区间，后台分批展开。每次捕获按 `at` 选择启动时或当前的键，核对授权后冻结本次读取器。Worker 按键读取，核对存储令牌、工作副本和授权。草稿只报告占用，已提交但未保存的值可读。筛选未就绪返回 pending 或有界等待，禁止用可视首屏替代完整选区。
- **实时性**　监听项目安装与可编辑性、版本、来源、投影修订、筛选和标签变化。通过公开信号补充选区、焦点、排序、查询完成和草稿变化；dirty_changed 单独不足以标识每次内容变化。合并高频通知。读取时总是复核真实状态，事件队列溢出要求重取快照。
- **验收**　新增 `tests/integration/gui/test_external_workbench_state.py`，回归 `integration/gui/test_project_paged_workbench.py` 与 `ui/test_workbench_draft_focus.py`。启动时跨页选中三行，另有十条标记。首次连接前更新其中一条译文并改选另外五行，读取启动选区得到原三行和新译文，读取未授权的五行返回 SCOPE_DENIED。另测空选区、空筛选、草稿、切走再切回、事件丢失和整窗关闭。

### S05 让脚本分批扫描授权数据

**依赖**　S04。自定义算法在独立 Python 进程中运行。

- **落点与做法**　新增 `sdk/entries.py` 和 `application/workbench_api/queries.py`。选区走完整键批读，当前筛选走已完成的同一视图及排序，当前来源经单独授权走 `ui/project_rows.py` 的 query_rows 读取路径。为后台迭代明确冻结来源、令牌、读取顺序、权威覆盖和待保存状态，不跨线程传活动集合或可变行。沿用 `persistence/project_store/repository.py` 的 iter_entries 逐页读取，不用 visible_rows、全量 tuple 或直接查库。
- **协议**　每次扫描固定读取版本，服务端发短引用，按字段白名单传值，保留完整身份及必要修订供校验。流式读取只保存有上限的引用索引，超限返回细分范围建议。页面中途发生内容变化则明确失效，脚本丢弃该轮汇总后重新扫描。选区改变不改变既有读范围。关闭扫描释放游标，已安装视图另持键集。空值、零行和失效须可区分。
- **验收**　新增 `tests/integration/workbench_api/test_entry_scan.py`，回归 `smart_assistant/tools/test_original_match_tool_paths.py`。覆盖同键不同原文、同文不同身份、墓碑、标签、跨页、过期游标、撤权、主动取消、超长单条与断连。断言 Worker 分批读取，有首批输出后才请求后续页，GUI 不阻塞。

### S06 直接筛选、选中与定位

**依赖**　S04、S05。视图授权独立于写入权限，改变可见行不能自动获得读取权限。

- **落点与做法**　新增 `ui/workbench/external_control/navigation.py`、`sdk/workbench.py`。复用 `application/workbench_filters.py` 的 updated_filter_state，经 AppContext.filter_state 发信号。在 `ui/workbench/row_selection.py`、`translation_table.py` 补充先验证整组键，再以单次 ClearAndSelect 精确替换行选区的公开操作。保留现有增减选择。区分空集合明确清空和非法输入。
- **完成语义**　when_filtered_entries_ready 返回真须立即继续，返回假则注册同一查询的完成回调。过期回调可能被丢弃，协调器必须另有超时、关闭及视图变更终态。先查完整键位置，再用分页 locate 或表格 focus_row 的保留选区模式，回读当前行。找不到报告 ENTRY_OUTSIDE_FILTER，不隐式清筛选。用户后续改变筛选或排序时取消旧回调。向脚本回报的命中数、选中数和焦点引用与 `snapshot()` 一样只覆盖可读范围，局部授权时标明范围。
- **验收**　新增 `tests/integration/gui/test_external_navigation.py`。筛选结果装入后再计数。四行命中、只授权其中三行时，脚本得到 3，授权整个来源时得到 4。另测屏幕外精确定位、保留多选、单个非法键不清原选区。输入法组合、恢复草稿和对话编辑占用时，不抢焦点或触发隐式提交。回归 `ui/test_workbench_draft_focus.py`、`ui/test_dialogue_draft_focus.py`。

### S07 任意脚本结果在原工作台展示并恢复

**依赖**　S05、S06。执行文首异译脚本，无须新增特定分析方法。

- **落点与做法**　新增 `ui/workbench/external_control/result_view.py` 管理临时结果和恢复信息。扩展 `ui/workbench/project_paging.py` 的查询身份、默认查询快捷路径及 table_range，在 `resident_rows.py` 中按明确键集生成同一表格的结果。入参按批暂存和校验，全部成功才发布。去重依完整身份，零个键保持零行。首版按工作台排序展示，选择全部命中项并定位显示顺序第一行，不污染标签、翻译范围、持久筛选或工程 dirty。
- **交互**　显示结果标题、条数和「退出结果」。进入时暂存原筛选、排序、选区、焦点和滚动锚点，让命中项不受旧筛选遮挡。用户在结果内筛选时只能缩小键集。脚本要求恢复时核对视图归属，用户已接管则拒绝覆盖。用户主动退出可恢复原视图，缺失行明确报告。来源变化时丢弃旧视图，内容变化时标注分析结果过期，不自动重跑脚本。
- **验收**　新增 `tests/integration/gui/test_external_results.py`，覆盖示例四条、零条、重复及歧义键、大批分片中断、旧查询迟到、选择后脚本退出和恢复。检查默认查询不绕过结果限定，数据命令仍按真实工作台选区取值。回归 `integration/gui/test_project_paged_workbench.py`。

### S08 为脚本提供术语和对话证据

**依赖**　S04。可与 S05～S07 并行。

- **落点与做法**　新增 `application/workbench_api/references.py` 与 SDK 对应只读对象。复用 `application/assistant_agents/scope.py` 的范围检查、`application/translation/terminology_run_snapshot.py` 的已冻结有效术语和 `application/dialogue/` 的明确关联。需要共享时提取无会话依赖的查询层。保留内部 QUERY_NAMES 的专用权限，不对外转发 Agent 工具名。
- **边界**　选区只读时不得查询其他行。用户另授当前来源上下文后，可读关联行但不得扩大可改范围。现有 AgentScope.dialogue 只查获准的同主题关联，标明关系类型与证据。表格相邻行不代表剧情前后，缺失说话人或关系返回未知。术语方案切换使旧快照失效。
- **验收**　新增 `tests/application/workbench_api/test_references.py`。授权读取同主题上下文后，三条目标和两句参考对话都可读，送审范围仍为三条。另测跨主题、无关系、无术语、同名异作用域及撤权时的数据来源与缺失原因。无内置模型配置、离线可执行。

### S09 在本机接收可逐项审核的译文建议

**依赖**　S04、S05。此项仅送审，S10～S11 完成前不开放正式写入。

- **落点与做法**　新增 `application/workbench_api/proposals.py`、`ui/workbench/external_control/edit_review.py`、`sdk/translation.py`。捕获启动选区或当前选区时，`for_edit=True` 只允许读取已获准送审的目标，并在读取时保存限定条数的 before。用 `application/workbench_edits.py` 的 translation_edit、stage_edit、changed_entry_states 生成真实差异，展示规范化空白、「（无译文）」清空及隐含阶段调整。拒绝未知字段、重复目标、越界引用、非法阶段；无变化直接报告 unchanged。
- **审核**　复用 `ui/tools/smart_assistant/change_preview_view.py` 的表格展示，独立持有外部操作而非构造内置助手对话。结合 `ui/workbench/inline_edit.py` 和 `ui/dialogue/controller.py` 新增无副作用的占用查询。当前行、草稿、恢复中的失败编辑和权威投影不一致分别说明。展示原文、读取时译文、当前值、建议值、阶段与可选原因。可定位、选子集、拒绝及取消。把 awaiting_review 立即返回脚本。
- **验收**　新增 `tests/ui/workbench/test_external_review.py`。30 条提议中两条被人改动，冲突两条，正常 28 条可选。拒绝、超限、零差异、重复提议及撤权均不改工程。验证两种选区的送审目标在改选后保持不变，参考行不能送审，长文本和占位符完整可核。回归 `ui/tools/smart_assistant/test_change_review.py` 与 `test_confirmed_entry_edits.py`。

### S10 确认后一次提交，能核对丢失响应

**依赖**　S09。先以合成工程测试写入，无自动批准通道。

- **落点与做法**　新增 `application/workbench_api/commit.py`、`operations.py` 与 `persistence/workbench_operations/` 的专属记录适配。私有数据目录中为每次授权和客户端操作 ID 建唯一记录，分配全局唯一的工程操作 ID。登记规范请求、原始键和值、批准子集、预期后值和状态。采用事务及直接比较，禁止先查再无条件执行。记录失败不进入提交，记录正文不写诊断日志。审批、取消和重复调用按同一状态所有者串行裁决。
- **提交路径**　通过 `ui/project_view_binding.py` 的 edit_rejection 和草稿端口确认可编辑。按目标键批读，用 EntryProjectionUpdate.matches 核对 before 与实际行、权威状态。屏外行按键解析，不能仅查可见行。再以最新 expected_variant_ref、expected_project_revision、expected_variant_revision 调用 GuiProjectCommandFacade.replace_entry_states，附 operation_id、application_outcomes 和 persist=False。单条也走此路径。通过 commit_mutation 在生命周期锁内做最后一次轻量授权和取消检查，锁内禁止等待 Qt、用户或存储。修订竞态退回审核。
- **回执**　`application/projects/variant_edit_commit.py` → commit_active_variant → 既有投影与保存。通过 result_is_staged、result_receipt 和 `persistence/project_store/receipts.py` 逐项核对。保存前被再次修改可能是 discarded-or-superseded。响应丢失只查状态，禁止重交。投影刷新失败与提交失败分开报告。重启先关联原工程回执，无法确定则进入 unknown，需人工核对。
- **验收**　新增 `tests/integration/workbench_api/test_commit.py`。注入并发同请求、同 ID 异内容、用户确认后又改一条、切工程、锁前撤权、已提交响应丢失、保存失败和重启。批准 28 条时只允许一次提交这 28 条或整批退回。回归 `integration/bootstrap/test_project_result_receipts.py`、`application/projects/test_durable_variant.py`。

### S11 外部操作历史与可恢复撤销

**依赖**　S10。S09～S11 联验后才开放用户写路径。

- **落点与做法**　新增 `application/workbench_api/history.py`、`ui/workbench/external_control/operation_history.py`。在现有 `application/projects/assistant_undo.py` 的工程规则基础上共享逆向校验。现有 capture_variant_undo 和 build_variant_inverse 需要遍历全量，先补针对明确变更键的稀疏读取和差量更新，复用 `persistence/v2/deferred_variant_rows.py` 的 get_many，验证内置助手行为一致。不伪造 `application/assistant_requests/round_undo.py` 要求的真实对话轮次。
- **恢复**　以实际提交前后的值和修订记录回执，待核对时仅展示状态。外部历史逐项比对提交后快照，列明冲突及缺少依据的项。用户在原工程确认可撤销范围后，仅对该范围构造逆向命令，整批复验并原子提交，沿用保存和幂等记录。撤销回执写入失败时保留“已提交”事实并提示不可自动撤销。操作历史可查看归属、变更数、实际撤销数、保留原因及保存结果，用户清理前提示撤销影响，未结算证据不得由日志轮转删除。
- **验收**　新增 `tests/integration/workbench_api/test_operation_recovery.py`。应用 28 条后手动修改一条，用户确认后只撤销其余 27 条，历史显示撤销 27 条、保留 1 条。若确认范围内有一条在执行前再次变化，27 条均不撤销。另测跨重启核对、重复撤销、只改无关条目、撤销证据缺失和错误窗口。用读取计数证明改一条和撤销一条不会全量加载。回归 `application/projects/test_assistant_undo.py`、`application/projects/test_result_merge_read_cost.py`。

### S12 打包、真实客户端验收与回退

**依赖**　S01～S11。S01 同期先验证解释器启动及许可可行性，最终再做完整安装与升级。

- **落点与做法**　扩展根目录 `build.bat`、`installer/collect_licenses.py`，核对 `transbridge.spec`、`installer/setup.iss`。在 PyInstaller 生成后、许可证收集前组装受管理的 `_internal/automation/`。选择有正式 Windows 可嵌入包、满足仓库 Python 最低版本且经协议测试的受支持版本，固定来源与架构，随包提供标准库、SDK、最小父包和版本元数据。用专用 ._pth 定位，禁止复制开发虚拟环境、启动时联网装依赖或加载工作区同名 SDK。开发与安装版共用一份 SDK 源码。升级前处理解释器占用，保留用户脚本和资料。
- **验收**　新增 `tests/packaging/test_workbench_sdk.py`。在无系统 Python、uv 和内置模型配置的干净 Windows 环境，用带中文与空格的真实安装路径演练 A～C。实测用户未信任、无 Codex、两实例、断开、服务退出、安装升级和卸载。记录版本、许可提示、脚本、屏幕结果与回执，使用合成文本。回归 `packaging/test_installer_upgrade.py` 的显式启用场景及 CLI、MCP、内置助手现有用例。
- **退出条件**　正式接入须同时满足传输限制、工作区授权、断连恢复、UI 可用性和安装包许可要求。若发布版运行时未就绪，只保留已通过的开发环境能力，安装版入口关闭。更新 README、帮助与 API 示例时同步标明已验收的平台和版本。

## 联合验收与失效处理

| 触发 | 对客户端和工作台的可观察结果 |
|---|---|
| 打开链接但未发送首条指令 | 显示等待连接，到期释放。无模型调用、无工程更改 |
| 读取期间切换工程、版本、来源，或销毁后重新打开同一工程 | BINDING_EXPIRED，旧范围失效，不能读到新窗口内容 |
| 筛选正在准备或用户输入了新查询 | QUERY_PENDING 或 VIEW_CHANGED。原操作结束，不抢回焦点 |
| 脚本正在分析，用户改选其他行 | 已捕获范围保持原键。主动覆盖新视图须重新获取预期视图修订 |
| 全量遍历到一半修改译文 | READ_STALE，拒绝继续混读，已读取的数据不会自动刷新 |
| 权限只读、脚本试图通过改变选区扩大范围 | SCOPE_DENIED。视图控制不改变数据授权 |
| 草稿未提交、目标已被修改 | ENTRY_EDITING 或 ENTRY_CONFLICT，保留输入、光标及候选文本 |
| 待审核时脚本退出、同一授权重新接入 | 原窗口仍可处理，按操作 ID 取状态；显式撤权则终止未提交请求 |
| 已提交，数据库保存失败或在保存前又被修改 | 分别报告 staged、save_failed、superseded，不能把重试保存解释成重做编辑 |
| 响应丢失，无法证明提交结果 | unknown，只核对，禁止自动重放。已确认成功的操作返回原结果 |

**开发版限制与性能目标。** 每页默认 50、最多 200 条，消息体上限 1 MiB，单次直接选择和单批送审各至多 200 条。大量命中用 `show_results` 分片提交。授权最长 60 分钟，管道空闲 120 秒断开，游标空闲 60 秒失效，每连接最多 8 个活动游标、10 万个行引用。实际额度以握手返回的 `app.info.limits` 为准。单行超限明确报错，不截断身份、原文或译文后继续提交。用一万和十万条合成来源测首次与热查询、首屏外选区、重复连接及取消，记录 P50/P95、峰值内存、SQL 读取量和 Qt 事件延迟。热状态查询 P95 目标 100 ms，单次新增主线程工作目标 8 ms 以内，独立记录冷启动、分页等待和用户确认。超标先定位阻塞点再开放能力。

**执行与回退。** 开发按 Story 先跑上列聚焦测试，再跑 `uv run ruff check src tests`、`uv run ruff format --check src tests`。双进程和外部系统用 integration，长基准用 slow，只有实际调用模型的用例用 llm。普通回归不需模型账户。若写入验证失败，保留只读与已验收的导航；若传输或授权验证失败，关闭外部入口并执行 ADR-060 的退出步骤。不得修改内置助手行为来补偿。

**仍需验证的取舍。** 实际 Codex 客户端允许的连接与解释器路径由 S01 决定。S12 确定发行包版本、体积及更新成本。首发假设提交译文逐批由用户确认，只读上下文默认限用户授予的范围。无人值守写入与跨工程访问没有隐含授权。
