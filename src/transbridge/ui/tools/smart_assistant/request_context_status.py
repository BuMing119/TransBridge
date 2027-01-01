# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Present context waiting separately from business failure and task status."""

from transbridge.application.assistant_context.models import PreparationWait
from transbridge.application.assistant_feedback import Failure, context_failure_text
from transbridge.application.assistant_requests.turns import reject_routing_input
from transbridge.config.model_presets import ModelPresetError
from transbridge.smart_assistant.context_budget import ContextBudgetExceeded


def preparation_failed(binding, error):
    unavailable = isinstance(error, ModelPresetError)
    if unavailable:
        binding.models.refresh()
    if isinstance(error, (ContextBudgetExceeded, ModelPresetError)) and binding.batch is not None:
        context, batch, admission = binding.context, binding.batch, binding.admission
        if not unavailable:
            binding._user_stopped = True

        def current():
            return binding.context == context and binding.admission == admission

        def reject():
            code = "MODEL_UNAVAILABLE" if unavailable else error.code
            reject_routing_input(binding.service, context, admission, batch, code=code)

        def rejected(_result):
            if not current():
                return
            binding.release()
            binding.facade.add_system_message(
                "原模型已变更或不可用，回复未完成。请选择可用的主模型后重新发送。"
                if unavailable
                else f"材料超出模型容量。共 {len(batch.sources)} 条输入未发送，原文与附件仍保留在历史中。"
                "请移除或缩小附件，拆分输入后重新发送。"
            )
            binding.refresh()

        def failed(exc):
            if current():
                binding.fail("未能保存暂停状态，请先核对操作记录。")

        binding.background.submit(reject, rejected, context=context, failed=failed)
        return
    if unavailable:
        binding.fail("原模型已变更或不可用，检查已暂停。请检查设置或选择新模型重新发起检查。", reason=Failure.MODEL)
        return
    if not isinstance(error, PreparationWait) or not error.wait_saved:
        binding.fail(context_failure_text(error))
        return
    # The durable wait is displayed on its request card together with the recovery action.
    binding.release()
    binding.refresh()
