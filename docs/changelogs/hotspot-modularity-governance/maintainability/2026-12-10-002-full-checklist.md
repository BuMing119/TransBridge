# 原热点治理清单复核与验收

2026-12-10 至 2026-12-11 · FR34 / S01–S12。逐项结果和保留条件见[完整清单](../../../../plans/hotspot-modularity-governance/plan.md)。

## 行为变化

- 任务保持暂停时单独发出停止信号，翻译和后处理可以退出；已准入的模型请求仍等待其底层线程及请求预算释放。回归曾复现线程必须先恢复才能停止。翻译启动只生成一次任务计划。
- 图循环最后一次迭代写下检查点、顶层尚未接纳结果时恢复，可以继续调度下游；提前退出的循环也不会额外执行一次。结果与检查点按同一运行状态发布，避免并行保存时混入另一个分支尚未稳定的写入。已有 V2 记录继续可恢复。
- 术语语义索引的身份、构建和查询共享同一所有者。两个并发回归覆盖首次构建期间的语义搜索及重建期间的混合搜索。
- 术语同步不再把错误项目或不稳定快照当成未知远端写入已成功的证据；保留原未知结果且不重发。每次核对只建立一份远端索引。
- 导出租约的签发、所有者校验和单次消费使用同一登记表，工程生命周期继续持锁；原生和 DSD 集合入口保留重复键、修订、错误信息和输出格式。
- 开始页项目选择对话框的销毁通知改为 QObject 槽，旧对话框的延迟销毁不会清掉新对话框。对应的搜索、打开及窗口隔离用例 33 项通过。

## 清单与审计

原计划记录 43 处组件私有访问。按原版本规则重算，Git 基线为 15 个文件中的 46 次命中，当前为 0。运行期 UI 导入环、UI 引用基础设施及跨功能私有导入均为 0。仅类型引用不进入运行期依赖图。三个内置主题的编译输出与原输出相同。

扩展规则识别原检测式未覆盖的 `self.window._field`、`self.view._field` 等访问。在同一规则下，Git 基线为 107 处，当前剩 9 个文件、67 处。按文件、宿主和成员名逐一对照，全部剩余项在基线中均已存在。分布为助手会话工作区 20、助手面板会话 9、确认预览 5、术语工作流 11、冲突复核 8、导出 3、提取缓存 1、词典 8、翻译启动 2。这些命中已列出，未加入本次原清单的实现范围。两个审计命令因此返回 1；规模提示本身不会阻断。使用 `PYTHONHASHSEED=1` 和 `71` 对桌面 AI 翻译目录复算，6 项输出顺序相同。

## 16 个原热点的规模复算

物理行含空行、注释和文档字符串；方法数为文件内单个顶层类最多的直接方法数，排除继承方法。迁出实现后只剩导入的文件列为 0。下表从原计划所在的 Git 基线对比当前工作树，包含前几轮治理。

| 原文件（相对 src/transbridge） | 物理行（原 → 现） | 方法数（原 → 现） |
| --- | ---: | ---: |
| [ai_translator/post_processor/llm_arbiter.py](../../../../src/transbridge/ai_translator/post_processor/llm_arbiter.py) | 804 → 617 | 13 → 14 |
| [ai_translator/post_processor/post_processor.py](../../../../src/transbridge/ai_translator/post_processor/post_processor.py) | 1125 → 782 | 16 → 9 |
| [ai_translator/term_database.py](../../../../src/transbridge/ai_translator/term_database.py) | 974 → 608 | 35 → 33 |
| [ai_translator/term_vector_index.py](../../../../src/transbridge/ai_translator/term_vector_index.py) | 709 → 651 | 18 → 19 |
| [ai_translator/translator.py](../../../../src/transbridge/ai_translator/translator.py) | 1507 → 1177 | 13 → 8 |
| [application/io/legacy_adapters.py](../../../../src/transbridge/application/io/legacy_adapters.py) | 780 → 7 | 6 → 0 |
| [application/projects/lifecycle.py](../../../../src/transbridge/application/projects/lifecycle.py) | 1253 → 1190 | 28 → 29 |
| [application/tasks/runtime.py](../../../../src/transbridge/application/tasks/runtime.py) | 703 → 688 | 36 → 36 |
| [application/terminology/models.py](../../../../src/transbridge/application/terminology/models.py) | 735 → 86 | 4 → 0 |
| [bootstrap/terminology.py](../../../../src/transbridge/bootstrap/terminology.py) | 722 → 429 | 10 → 10 |
| [converter/translation_entry_collection.py](../../../../src/transbridge/converter/translation_entry_collection.py) | 809 → 712 | 44 → 42 |
| [persistence/terminology/repository.py](../../../../src/transbridge/persistence/terminology/repository.py) | 634 → 453 | 52 → 49 |
| [smart_assistant/graph_executor.py](../../../../src/transbridge/smart_assistant/graph_executor.py) | 976 → 695 | 34 → 29 |
| [ui/context.py](../../../../src/transbridge/ui/context.py) | 717 → 689 | 87 → 87 |
| [ui/workbench/step2.py](../../../../src/transbridge/ui/workbench/step2.py) | 869 → 979 | 52 → 60 |
| [ui/workbench/translation_table.py](../../../../src/transbridge/ui/workbench/translation_table.py) | 474 → 485 | 41 → 44 |

## 兼容性

工程、翻译文件、SQLite 术语库、缓存及图检查点沿用既有格式。术语模型和旧格式适配器保留原导入，`AppContext` 和词条集合保留兼容入口。工作台内部的 `WorkflowPresentationMixin` 已移除；直接导入该实现类的仓外扩展需迁移到工作台预览或动作栏绑定。公开包未重导出该实现类。

## 回归结果

在 Windows 上使用仓库锁定环境执行 `uv run --offline --no-sync --no-cache pytest`。首次单进程运行在 Qt 对象回收阶段发生原生访问异常；修正开始页搜索对话框销毁绑定后，改用 17 个互不重叠的进程分组跑完 tests。该次快照为 **13,356 通过、26 跳过、25 失败**。

随后恢复了开档协调器既有构造接口，把四个嵌入模型回调收回专用适配器，历史搜索测试改由实际查询触发失败与重试。六项任务审阅测试共用的夹具补齐真实任务身份后，SQLite 批量读取、界面心跳及过期结果丢弃断言全部通过。Anthropic 调用日志覆盖构造完成的客户端、自动输出上限及无效参数。并发全量运行中的两项性能预算在单独复验时均通过。剩余断言的基线对照和最终工作树结果见[后续全量验收](2026-12-11-001-600-line-review.md)。
