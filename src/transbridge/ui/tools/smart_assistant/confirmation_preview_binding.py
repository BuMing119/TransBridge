# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Worker-owned preview reads fenced by the original confirmation generation."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import logging
from weakref import WeakKeyDictionary, ref

from PyQt6 import sip

from transbridge.application.mod_tasks.types import TaskError
from transbridge.smart_assistant.entry_edit_review import EDIT_TOOLS
from transbridge.smart_assistant.operation_preview import build_operation_previews, requires_desktop_preview

logger = logging.getLogger(__name__)


class ConfirmationPreviewBinding:
    def __init__(self, view, context_provider):
        self.view = view
        self.context_provider = context_provider
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="confirmation-preview")
        self._edit_reviews = WeakKeyDictionary()

    def load(self, card, steps):
        needs_review = any(requires_desktop_preview(step.get("tool")) for step in steps) or (
            self.context_provider is not None and any(step.get("tool") in EDIT_TOOLS for step in steps)
        )
        if needs_review:
            self._edit_reviews[card] = None
        if self.context_provider is None:
            if needs_review:
                card._exec_btn.setEnabled(False)
                card._preview.set_unavailable("请重新打开对话核对操作范围")
            return
        generation, weak_card = self.view.preview_generation, ref(card)
        card._preview.set_loading()
        card._exec_btn.setEnabled(False)
        try:
            context = self.context_provider()
        except Exception as exc:
            from transbridge.application.security import diagnostic_exception_text

            logger.warning("Unable to capture operation preview context: %s", diagnostic_exception_text(exc))
            card._preview.set_unavailable("请重新核对当前工程和选区")
            card._exec_btn.setEnabled(not needs_review)
            return
        future = self._worker.submit(build_operation_previews, deepcopy(steps), context)

        def received():
            current = weak_card()
            if (
                not self.view.accepts_preview(generation)
                or current is None
                or sip.isdeleted(current)
                or not current._pending
            ):
                return
            try:
                previews = future.result()
                current.set_change_previews(previews)
                if needs_review and all(p.edit_review is not None for p in previews if p.tool in EDIT_TOOLS):
                    self._edit_reviews[current] = tuple(
                        (step, preview.edit_review)
                        for step, preview in zip(steps, previews, strict=True)
                        if preview.edit_review is not None
                    )
            except TaskError as exc:
                current._preview.set_unavailable(exc.message)
            except Exception as exc:
                from transbridge.application.security import diagnostic_exception_text

                logger.warning("Unable to project operation preview: %s", diagnostic_exception_text(exc))
                current._preview.set_unavailable("请核对词条是否已改动")
            current._exec_btn.setEnabled(self.ready(current))

        future.add_done_callback(lambda _: self.view.dispatch(received))

    def ready(self, card):
        return self._edit_reviews.get(card, ()) is not None

    def review_for(self, step, *, required):
        if step.get("tool") not in EDIT_TOOLS or self.context_provider is None:
            return None
        active = self.view.active_cards()
        for card in active:
            for original, review in self._edit_reviews.get(card) or ():
                if original is step:
                    return review
        if required or any(card in self._edit_reviews for card in active):
            raise ValueError("未找到本步骤已确认的词条修改，请重新查看确认卡。")
        return None

    def close(self):
        self._worker.shutdown(wait=False, cancel_futures=True)
