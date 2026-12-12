# M8 校对取消后保留待复核状态

2026-12-12 · `ai-project-concurrency` · [S12 综合校对与 S13 任务记录](../../../../plans/ai-project-concurrency/terminology-advisory-plan.md)

首批校对返回 `needs_review` 后，第二批取消使整个任务无法自动接受结果。此前流水线保留了首批候选译文，却清空了目标状态，导致用户随后合入时沿用原状态 1。如果译文没变，合入还会漏掉仅更新状态的操作。

## 逐文件变更

- 修改 [proofread_pipeline.py](../../../../src/transbridge/ai_translator/post_processor/proofread_pipeline.py) 的 `ProofreadPipeline._process_proofread`，按每行最终的 `processing_status` 保留已完成候选的 `target_stage`。取消仍阻止自动接受。已有任务账本可以直接把该状态与同一候选的译文传给合入流程。
- 新增 [test_m8_proofread_cancelled_stage.py](../../../../tests/ui/tools/test_m8_proofread_cancelled_stage.py)，用模拟模型逐批执行校对，经任务账本、保存候选转换和三方合入验证新译文与状态 2、仅状态变化、正常完成和普通修订。第二批取消和第三批未开始的行均保持原值，不进入可合入集合。

## 验证

离屏运行，模型调用均为模拟。专属回归在修复前 2 项失败、2 项通过，修复后 4 项通过。首次联跑时 3 项历史记录测试在 Windows 默认长临时路径创建文件失败，改用本项短路径后 18 项全部通过。临时目录已清理。两个 Python 文件的 Ruff 检查和格式检查、目标差异检查均通过。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONDONTWRITEBYTECODE='1'
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider tests/ui/tools/test_m8_proofread_cancelled_stage.py
uv run --offline --no-sync --no-cache pytest -q -p no:cacheprovider --basetemp=.tmp-m8-460aec `
    tests/ui/tools/test_m8_proofread_cancelled_stage.py `
    tests/ai_translator/post_processor/test_proofread_diagnostics.py `
    tests/ai_translator/post_processor/test_proofread_entry_wiring.py `
    tests/ai_translator/post_processor/test_proofread_pipeline.py::test_completed_uncertain_review_is_retained_and_exported_without_a_translation_failure `
    tests/ai_translator/post_processor/test_proofread_pipeline.py::test_standalone_proofread_projection_keeps_joint_review_evidence `
    tests/ui/tools/test_proofread_resume_wiring.py::test_cancelled_history_retains_validated_candidate_without_publishing `
    tests/ui/tools/test_proofread_failure_history.py
uv run --offline --no-sync --no-cache ruff check --no-cache src/transbridge/ai_translator/post_processor/proofread_pipeline.py tests/ui/tools/test_m8_proofread_cancelled_stage.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache src/transbridge/ai_translator/post_processor/proofread_pipeline.py tests/ui/tools/test_m8_proofread_cancelled_stage.py
git diff --check -- src/transbridge/ai_translator/post_processor/proofread_pipeline.py tests/ui/tools/test_m8_proofread_cancelled_stage.py
```

按范围未运行全库测试、全库 Ruff 或真实服务。存储格式不变，不回写已保存的历史记录。

## 遗留项

无。
