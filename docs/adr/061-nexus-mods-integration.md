# ADR-061　Nexus Mods 工程关联、发布与版本跟踪

2027-01-01 · **提议，S01～S28 已实现并离线验证** · [FR37 需求与验收](../requirements/nexus-mods-integration.md) · [开发计划](../../plans/nexus-mods-integration/plan.md)

## 问题与约束

同一翻译工程可使用多个原包，一个原包也能提供多个插件。用户既要用授权账号向指定文件发布，又要在账号切换、联网失败、恢复快照后知道自己实际适配和发布了哪个版本。N 网、工程 SQLite 事务与本地文件发布各自提交，任何一方都无法回滚另外两方。成功标准是目标可核对、已发生的写入不丢失、未知结果不重复提交、站点不可用时本地功能照常运行。

- 沿用 [ADR-016](016-modular-monolith-application-composition.md) 的模块化单体、[ADR-019](019-unified-task-runtime.md) 的任务管理、[ADR-021](021-ui-presentation-modularization.md) 的界面分层和 [ADR-023](023-local-project-paratranz-binding.md) 的显式工程绑定。ParaTranz 继续管理译文协作。
- [ADR-044](044-source-file-update.md) 定义多版本迁移，[ADR-054](054-project-storage-and-independent-tasks.md) 定义当前项目库和可选来源路径。工程只持有翻译事实，插件写回仍需按需验证外部输入。[ADR-046](046-purpose-aware-data-projection.md) 和 [ADR-059](059-desktop-interaction-and-logging.md) 约束诊断及恢复。
- 沿用译文身份、插件写回和 FOMOD 安装器翻译规则。桌面页面、智能助手和 [FR36 工作台 SDK](060-workbench-python-api.md) 复用同一组业务服务，CLI 和独立 MCP 保持原状。本决定补充上述 ADR。

## 选择

| 方案 | 可复用部分 | 长期代价 |
|---|---|---|
| 给 ParaTranz 上传增加站点开关 | 账号、目录、进度交互相似 | 现有上传以词条、云端文件差异与协作权限为中心。成品归档、版本链和多步写入恢复会侵入同步逻辑 |
| 交给外部脚本或 GitHub Action | [官方上传工具](https://github.com/Nexus-Mods/upload-action)能更新已有文件 | 需要额外环境，无法直接核实窗口所选来源、译名方案、待保存状态和发布结果 |
| **独立 Nexus 应用服务和适配器** | 工程命令、导出结果、归档、预检、凭据、任务和诊断 | 增加远程协议适配与持久发布记录。可独立关闭写入，保留查询、打包和本地编辑 |

选择第三种。将离线打包与远程发布拆成两个可单独完成的操作。用户可以只上传既有成品，也可以在断网后继续准备压缩包。

助手的 `get_nexus_status` 继续只查本地记录。显式联网检查、下载、关联、迁移、打包、发布及结果核实通过 [桌面模组任务](../../src/transbridge/application/mod_tasks/) 调用。两个对话入口都先展示发布目标、账号、版本、成品及页面改动，确认后使用固定预览。程序校验参数和预览，无法独立核实 Codex 对话。当前由对话指定的本地成品按外部包处理，不能据此推进工程译文的发布进度。

## 模块与公开契约

下列新增目录均相对 `src/transbridge/`。浏览、检查和预览均无远程写入，工程关联只能通过显式工程命令改变。

| 计划归属 | 输入与返回 | 职责 |
|---|---|---|
| `ui/nexus/`、`ui/coordinators/nexus_coordinator.py` | 窗口意图、版本化视图数据、进度、结果动作 | 组合独立页面、关联选择器和发布窗口。仅接受当前账号、窗口和请求代次的查询结果 |
| `application/projects/nexus_binding/` | 工程身份、预期修订、已确认的来源与目标 → 提交结果 | 校验并替换指定的工程关联，保留其他服务。使用 [commit_project_update](../../src/transbridge/application/projects/lifecycle.py) 提交 |
| `application/nexus/` | 类型化目录查询、版本证据、发布计划及执行记录 → 状态、差异、逐步结果 | 持有远程用例、判定规则和可替换端口。纯函数比较版本和决定下一项允许操作 |
| `application/mod_package/` | 明确选中的导出产物、包内路径、目标与覆盖策略 → 已验证成品清单 | 负责成员选择、布局、校验和发布。通过归档端口复用 [fileops](../../src/transbridge/fileops/archive/__init__.py)，不依赖账号 |
| `nexus/`、`config/nexus.py` | 官方接口参数与独立服务凭据 → 规范化响应或有原因的错误 | 隔离 HTTP、认证、分页、上传协议和版本差异。复用已有 requests、配置仓库与系统凭据能力 |
| `persistence/nexus/`、现有 `project_store/` | 按身份读写记录、提交或冲突 | 分开存放本机缓存、发布记录与随工程保存的关联 |
| `bootstrap/nexus.py`、`nexus_services.py`、`nexus_queries.py` | 显式注入端口和服务 | 接入现有 [装配入口](../../src/transbridge/bootstrap/composition.py)，构造时不联网 |

应用层不导入 Qt、具体 HTTP 客户端或具体视图。UI 只传入当前操作需要的能力和不可变数据。主窗口、AppContext 和工程生命周期服务只保留现有边界所需的接线。沿用 [操作计划](../../src/transbridge/ui/operations/facade.py) 的预检和确认，新增独立的 Nexus 发布类型，避免复用 ParaTranz 的上传分支。短查询可用现有异步协调器，批量检查、传输和打包交给 TaskRuntime。任务归属包含窗口、账号代次及适用的工程和翻译版本。

## 数据归属与一致性

| 数据 | 唯一写入口与寿命 | 必要字段与约束 |
|---|---|---|
| 工程关联 | 工程命令写入可选 `remote_bindings.nexus`，由项目库管理 | 格式版本、原版跟踪项、汉化目标、明确选择的默认映射。目标含游戏域、页面编号、API Mod ID、文件链 ID 和用于核对的账号 ID。名称仅展示 |
| 来源适配依据 | 初始确认及来源更新事务 | 跟踪项关联一个或多个稳定 `source_id`，逐项记录该来源内容身份、原版文件链及版本 ID、版本文字与确认依据。缺任一必要来源就不能标记整个原包已适配 |
| 远程观察 | 本机可清空的缓存，按服务、账号、对象和查询范围隔离 | 版本明细、展示名、检查时间、失败状态。失效后允许带时间展示，禁止据此放行写入 |
| 发布草稿与记录 | 本机独立 SQLite 存储。每次尝试关联同一逻辑发布 ID 和新的任务运行 ID | 草稿可改。确认后冻结目标、选项、成品证据、来源集合、翻译版本及方案、步骤、服务回执和时间。外部成品可无工程。清除缓存、删除任务或工程不重放发布 |
| 偏好与授权 | ConfigRepository 和独立的 CredentialRef | 配置只保存普通偏好及凭据引用。密钥进入[系统凭据存储](../../src/transbridge/config/paratranz_credentials/contract.py)，不可用时报告限制，不回退明文 |

**身份。** 从官网页面解析游戏域和游戏内编号，调用查询获得 API 身份。分清页面编号、API Mod ID、文件链 ID、版本 ID 和下载所用的游戏内版本编号。以服务返回值为准，不自行算 ID，不按名称绑定。选择目标时校验文件确属该页面。允许同一来源组合对应不同目标，首版每份确认只指向一个文件。添加文件时尚无链 ID，成功后记录返回值，只有用户明确保存时才能成为默认目标。

**工程提交。** [工程设置](../../src/transbridge/persistence/project_store/records.py) 已支持保存 remote_bindings，[ParaTranz 命令](../../src/transbridge/application/projects/remote_binding.py) 保留同级键。新增独立解析和校验，扩展工程变更回执、投影和 UI 绑定。验证工程身份、代次和预期修订。未保存的新增来源先完成保存再关联，避免生成悬空引用。解除一种服务或刷新目录不能改变另一种服务。

**适配与恢复。** 通过 [来源预览](../../src/transbridge/application/projects/source_update.py) 将本批配对、原版证据和预期修订一起冻结。确认后形成同一份候选工程，在 [commit_batch](../../src/transbridge/persistence/project_store/source_updates.py) 的事务内更新来源、所有翻译版本、恢复点和适配依据。单个来源移除或手动替换时，清除失效关联或将不匹配的依据标为待核实。[历史快照](../../src/transbridge/persistence/project_store/history.py) 仅保存来源设置等必要信息。恢复时依当前来源身份重验，缺证据则返回未确认，不恢复账户、目标权限或远程历史。已提交后界面刷新失败只重读。

**更新判定。** 轻量目录查询仅读关联和比较所需字段，不打开或激活每个工程。分别计算原版变化、待发布和检查异常。仅在同一链上可证实所选版本的后继时报告升级。比较实际发布过的来源内容、翻译版本、相关译文修订和译名方案，单纯改名、浏览或改绑定不推断译文变动。无法精确区分时显示待核实。未经确认的外部成品、其他账号记录和网页上的同名版本均不作为当前工程已发布的证据。

## 成品与发布的边界

1. **收集。** [插件发布](../../src/transbridge/application/io/publish/plugin_bundle.py)、[批量导出](../../src/transbridge/application/io/operation_write_batch.py) 与 [FOMOD 结果](../../src/transbridge/ui/operations/fomod_result.py) 都返回产物引用。引用也可能来自部分完成的结果。仅对明确成功的成员建立清单，列出所属来源、方案、实际文件、相对路径和必要依赖。保留已有保真及编码检查。FOMOD 沿用原安装包，检查时用生成记录中的文件指纹核对待发布副本。只有一个经核实的成品且审校已完成时，才可经用户确认带入[翻译统计和分类提示](../../src/transbridge/application/nexus/fomod.py)。这些信息参与本机发布确认并随发布记录保存，不外发审校明细，不写入工程进度。缺少审校功能的旧版成品仍可作为普通归档使用，原有确认记录无需迁移。
2. **构建。** [现有 pack](../../src/transbridge/fileops/archive/packing.py) 会遍历输入目录。只向其传入按清单创建的独立暂存目录，检查重复、路径越界、链接、缺件及归档预算。验证输出成员与确认清单一致后发布至成品目录，保护旧目标。外部包同样检查，不将工程包识别为游戏包。
3. **确认。** 以不可变请求绑定用户、游戏、目标及预期远程状态、成品、元数据、工程修订、翻译版本修订、译名方案修订和勾选的副作用。工程修订可能在保存译文时保持不变，上传与创建版本前必须核对已保存的翻译版本。选定来源的内容和译文用 SHA-256 摘要比较，以便跨重启核对且不在发布记录复制全文。成品按摘要验证受控副本，防止同名文件在预览后被替换。输入变化使未执行的确认失效。已发出的操作继续归属于原记录。
4. **执行。** 在本机以持久唯一约束协调多个窗口。更新时锁定同一远程文件链，添加时锁定同一页面和拟建文件，涉及页面字段或日志时按页面串行。执行前再次查询权限与预期目标。写入与检查之间仍可能发生站外并发修改，不能承诺服务端原子比较或全局恰好一次。发生冲突立即停止后续写入并核实。

## 官方接口与待验证项

2027-01-01 复核 [Nexus Mods v3 官方文档](https://api-docs.nexusmods.com/)及 [OpenAPI 定义](https://api.nexusmods.com/openapi.yaml)。除账号验证外，下列路径省略 `/v3`。多项管理接口标为 Experimental。「已证实」仅指公开定义及本地合成响应吻合。没有使用真实账号，服务端实际行为待联调。

| 操作 | 文档列出的接口 | 客户端约束 |
|---|---|---|
| 账号身份 | `GET /v1/users/validate` | 已证实[官方客户端](https://github.com/Nexus-Mods/node-nexus-api/blob/master/src/Nexus.ts)及[返回类型](https://github.com/Nexus-Mods/node-nexus-api/blob/master/src/types.ts)使用 v1 身份。只取 `user_id`、`name`，不保存完整响应。正式授权流程未知 |
| 页面与团队目录 | `GET /games/{game_domain}/mods/{game_scoped_id}`、`GET /team-mods`、只读 `POST /mods/batch` | 已证实目录分页和角色字段，批量查询取得简介。写入受限，要求游戏 1704、已发布页面、上传者 ID 与当前账号一致且目录角色为 owner。协作者的具体权限未知，暂只读 |
| 文件与版本 | `GET /mods/{id}/files`、`GET /mod-files/{id}/versions` | 已证实链 ID、版本 ID 和位置字段。非团队可见性和实际重排语义未知，排序冲突或同版重发时要求核实 |
| 上传 | `POST /uploads` 或 `POST /uploads/multipart`，再 `POST /uploads/{id}/finalise`、`GET /uploads/{id}` | 已证实分片、校验和 available 状态。仅允许匹配的 HTTPS S3 地址和 uploads.nexusmods.com，生产签名主机及可用压缩格式待验 |
| 发布 | `POST /mod-files`、`POST /mod-files/{id}/versions` | 已证实添加返回链 ID，须回读页面文件和唯一首次版本。追加核对返回的链和版本 ID。远程显示名、版号限制按定义预检。实际回执可见延时及并发行为未知 |
| 附加内容 | `GET/POST /mods/{id}/changelogs`、`PATCH /mods/{id}` | 已证实同版日志再次提交会追加，页面只发勾选字段。实际文本规范化未知，不能唯一比对时保留待核实 |
| 原版下载 | `GET /games/{game_domain}/mod-file-versions/{game_scoped_id}/download-link` | 受限。只取当前授权可得的临时链接。请求可能计入下载，不自动重放。仅接受 HTTPS 的 nexus-cdn.com 子域或 cf-files.nexusmods.com。其他主机、需网页授权等情况转官网选包 |

单段上传按协议提交 MD5，并按签名要求发送对应的 Content-MD5 和 Content-Disposition。该摘要仅用于协议所要求的传输校验。超过 100 MiB 使用分片，按返回地址传输、收集分片 ETag、完成对象后再结束会话。预签名传输与 API 认证分离，禁止向存储或下载主机转发账号认证头。接口、凭据与网络重定向只允许明确的服务用途，不请求用户粘贴的任意地址。

按[应用注册政策](https://help.nexusmods.com/article/114-api-acceptable-use-policy)标识应用名称和版本。个人密钥仅限个人或测试使用。普通冻结构建阻止验证个人密钥和使用已有授权联网，仅源码或显式设置 `nexus_personal_testing=True` 的测试构建可用。公开发行须先完成应用注册及正式授权验收。文档未列出完整建页接口，建页留在官网。

## 失败、取消与核实

本地发布记录先保存不可变意图，每次远端写入前落下「准备发送」记录，响应后立即保存结果。持久化不可用时停止新的远端写入。进程重启后按原意图核实未结束的步骤，不能将任务超时、退出或取消解读为服务端未提交。

| 中断位置 | 恢复证据与允许动作 |
|---|---|
| 请求尚未发出，或服务明确拒绝 | 修正输入或权限后重检，仅重试确定未提交的步骤。网络读取限次退避，尊重限流提示 |
| 数据已传，未创建文件版本 | 用已知上传 ID 核实会话。能确认可用时复用，无法继续时重新准备传输，不能据此认定文件已发布 |
| 创建文件或版本响应丢失 | 查询原目标及版本列表，使用可唯一对应本次请求的远程证据。只有名称、版本字符串或时间相符时保留「待核实」，提供网页核对，禁止自动重发 |
| 文件成功，日志或页面失败 | 保留文件版本 ID 与链接。附加动作独立记账。只读比对原有日志、待追加内容或页面字段。不能确认时交由用户核实，确定失败才可补交 |
| 远程成功，本地回执或视图失败 | 只修复本地记录或刷新视图。未查清的原操作继续阻止同目标重复提交，不自动删除或回退远程文件 |

对外复用 OperationResult 的完成、部分完成、失败和取消语义。步骤「待核实」单独存储与展示，不伪造任务成功或可重试。人工核对入口允许关联已找到的版本，或明确记录确认未提交的依据后重新预检。两种决定均保留操作者、时间和原记录，不能用关闭窗口解除限制。诊断保留操作 ID、目标、阶段、服务错误和原始原因，认证头、签名链接及下载授权参数在日志和持久化之前隔离。

## 迁移与回退

- 旧工程无 Nexus 字段可直接打开。只在显式保存关联时写入版本化数据，不改旧工程目录或自动升级全部数据库。
- [便携包校验](../../src/transbridge/persistence/project_store/archive_validation.py) 允许 ParaTranz 和 Nexus 单独存在或并存，逐字段验证。未知提供方、额外敏感字段和无效引用拒绝导入。导入关联只作候选，副本改用新工程身份，不继承本机发布记录和确认。
- 旧版读取器可能拒绝带 Nexus 关联的包。提供导出时仅从副本移除 Nexus 关联的兼容选项，原工程与 ParaTranz 不受影响。此选项用于仍需旧版交换的场景，待受支持版本全部识别该字段后复审。
- 服务变化时在 `build_runtime` 的设置中指定 `nexus_writes_enabled=False`，阻止新发布和补交，保留已授权的只读核实、记录、离线打包和原有本地功能。回退不删除已知远程结果，不修改线上版本。
