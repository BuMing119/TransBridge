# S04 自动翻译的流式恢复与后处理装配

`translator/batch_stream.py` 中的 `BatchTranslationStream` 持有单次请求的增量解析器、重复检测器和完整候选。重复 ID 会撤销原候选。`translator/batch_runner.py` 中的 `TranslationBatchRunner` 在流失败后接纳有效候选，并为剩余条目创建子批，继承术语约束和更新开关。

批次执行器继续拥有请求预算、停止标记和重试调度。回归覆盖重复输出、截断、修复模式、取消和请求租约归还。

本轮将校对与严格多阶段装配归入 `ai_translator/post_processor/translation_review.py`。自动翻译和独立后处理共用 `default_detection_checkers` 提供的阶段名与检查器。替换检查器类之后，报告、进度及检查点仍使用原阶段名。后处理继续复用 `PostProcessExecutionService`；`AutoTranslator` 保留是否启动、已提交条目的范围、报告汇总及请求预算。新模块用函数接收依赖和任务数据，未引入新的状态持有者。

请求线程的派发、暂停、停止及取消后的 join 交给 `translator/monitored_request.py`。批次规划在术语加载前执行一次，术语差异通过后处理报告表达。翻译、译文复用与后处理共用可取消的等待操作，暂停中的调用收到停止信号即可退出。共享术语池通过统一入口获取。验证包括暂停后停止、已发请求排空、共享预算归还和单次规划。

运行 `uv run pytest tests/ai_translator tests/application/translation tests/contracts/translation tests/ui/tools/test_ai_translation_cancel_lifetime.py -q`。
