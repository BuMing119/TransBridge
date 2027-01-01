# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offer explicit, optional round undo after background work has settled."""

from threading import Event

from PyQt6.QtWidgets import QMessageBox

from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.result_review import describe_undo_scope

from .operation_preview import operation_name
from .session_execution_access import ensure_execution, execution_allowed


class RequestUndoBinding:
    def __init__(self, binding):
        self.binding = binding
        self._target = None
        self._round_id = ""
        self._previewing = False
        self._previewed = False
        self._cancelled = Event()
        self._request = None

    def stopped(self, request_id):
        self._select_target(request_id)
        self.binding.view.show_undo("正在停止当前请求，等待后台操作收尾。", available=False)
        self.binding.refresh()

    def _select_target(self, request_id):
        binding = self.binding
        self._cancelled.set()
        self._cancelled = Event()
        self._target = (binding.context, binding._turn_generation, request_id, object())
        self._round_id = ""
        self._request = None
        self._previewing = self._previewed = False

    def invalidate(self):
        self._cancelled.set()
        self._target = None
        self._round_id = ""
        self._request = None
        self._previewing = self._previewed = False
        self.binding.view.show_undo("", available=False)

    def _current(self, target):
        binding = self.binding
        return (
            target is not None
            and self._target == target
            and not binding._closed
            and binding.context == target[0]
            and binding._turn_generation == target[1]
        )

    def observe(self, requests):
        target = self._target
        if not self._current(target):
            if target is not None:
                self.invalidate()
            return
        request = next((request for request in requests if request.request_id == target[2]), None)
        if request is None or request.unsettled or (not request.terminal and not request.pause_reasons):
            return
        self._round_id = request.work_round_id
        self._request = request
        if not self._round_id:
            self.binding.view.show_undo("无法确定哪些修改属于这次输入，不能自动撤销。", available=False)
            return
        if not self._previewed and not self._previewing:
            self._preview(target, clicked=False)

    def prepare(self, request_id=None):
        """Offer scoped undo for completed as well as interrupted requests."""
        request_id = request_id or (self._target[2] if self._target is not None else None)
        if request_id is None:
            self.binding.view.show_undo("请先选择要查看撤销范围的任务。", available=False)
            return
        review = getattr(self.binding, "result_review", None)
        if review is not None:
            review.show(request_id)
            return
        self._select_request(request_id, clicked=False)

    def _select_request(self, request_id, *, clicked):
        binding = self.binding
        self._select_target(request_id)
        target = self._target
        self._previewing = True
        binding.view.show_undo("正在核验这次输入的可撤销范围。", available=False)

        def read():
            requests = binding.service.requests(binding.service.state(target[0]))
            request = next((request for request in requests if request.request_id == request_id), None)
            if request is None or request.session_id != target[0].session_id:
                raise RequestError("UNDO_SCOPE_MISMATCH", "原任务不属于当前会话")
            if request.unsettled or (not request.terminal and not request.pause_reasons):
                raise RequestError("UNDO_NOT_SETTLED", "请先停止该任务，并等待后台操作完成收尾")
            if not request.work_round_id:
                raise RequestError("UNDO_ROUND_SOURCE_MISSING", "旧记录缺少真实输入归属，不能自动撤销")
            return request

        def received(request):
            if self._current(target):
                self._request = request
                self._round_id = request.work_round_id
                self._preview(target, clicked=clicked)

        binding.background.submit(read, received, context=target[0], failed=lambda exc: self._failed(target, exc))

    def request(self, request_id=None):
        if not ensure_execution(self.binding.facade, "撤销本轮修改", lambda: self.request(request_id)):
            return
        if request_id is not None:
            self._select_request(request_id, clicked=True)
            return
        target = self._target
        if self._current(target) and self._round_id and not self._previewing:
            self._preview(target, clicked=True)

    def _preview(self, target, *, clicked):
        binding, round_id = self.binding, self._round_id
        request = self._request
        self._previewing = True
        binding.view.show_undo("正在核验本轮可撤销范围。", available=False)

        def preview():
            if binding.service.undo is None:
                return {"available": False, "reason": "当前会话未提供安全撤销服务"}
            result = binding.service.undo.preview(target[0], round_id)
            if request is not None and hasattr(request, "goal"):
                result = {
                    **result,
                    "scope_summary": describe_undo_scope(binding.service, target[0], request, result),
                }
            return result

        def received(result):
            if not self._current(target):
                return
            self._previewing = False
            self._previewed = True
            if not result["available"]:
                binding.view.show_undo(result.get("reason") or "没有可安全撤销的修改。", available=False)
                return
            binding.view.show_undo(
                result.get("scope_summary") or "已完成的修改保留，可选择撤销这次输入的已记录修改。", available=True
            )
            if not clicked:
                return
            limitations = result.get("limitations", ())
            if limitations:
                details = "\n".join(
                    f"• {operation_name({'tool': item.get('tool', '操作')})}：{item['reason']}" for item in limitations
                )
                accepted = (
                    QMessageBox.question(
                        binding.facade,
                        "只能撤销部分修改",
                        f"以下操作不能自动恢复：\n{details}\n\n是否仅撤销其余已核验的修改？",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    == QMessageBox.StandardButton.Yes
                )
                if not accepted or not self._current(target):
                    return
            self._undo(target, round_id, allow_partial=bool(limitations))

        binding.background.submit(preview, received, failed=lambda exc: self._failed(target, exc), wake=True)

    def _undo(self, target, round_id, *, allow_partial):
        binding = self.binding
        if not self._current(target) or not execution_allowed(binding.facade):
            return
        cancelled = self._cancelled
        self._previewing = True
        binding.view.show_undo("正在撤销已核验的本轮修改。", available=False)

        def received(result):
            if not self._current(target):
                return
            records = result.get("records")
            if records is not None:
                binding.facade._conversation.merge_saved_records(records)
            self._previewing = False
            text = "本轮可恢复的修改已撤销；其余操作保持原状。" if result["partial"] else "本轮已记录的修改已撤销。"
            binding.view.show_undo(text, available=False)
            # The normal Project command publishes authoritative projection.
            # Do not restore a captured entry collection or replay a task graph.
            binding.refresh()

        def apply():
            if cancelled.is_set() or not execution_allowed(binding.facade):
                raise RequestError("UNDO_VIEW_CHANGED", "视图已切换，尚未执行的撤销已取消")
            result = binding.service.undo.undo(target[0], round_id, allow_partial=allow_partial)
            from transbridge.persistence.v2.ids import SessionId, SessionRef

            snapshot = binding.service.lifecycle.read_session(SessionRef(SessionId(target[0].session_id)), target[0])
            return {**result, "records": snapshot.backend_messages()}

        binding.background.submit(
            apply, received, failed=lambda exc: self._failed(target, exc, applying=True), wake=True
        )

    def _failed(self, target, exc, *, applying=False):
        if self._current(target):
            self._previewing = False
            self._previewed = True
            code = getattr(exc, "code", None)
            if code == "UNDO_VIEW_CHANGED":
                message = "工作台已切换，撤销已取消。"
            elif code in {"UNDO_SCOPE_MISMATCH", "UNDO_TARGET_MISSING"}:
                message = "请先打开原会话所属的工程和翻译版本。"
            elif code == "UNDO_NOT_SETTLED":
                message = "请先停止任务并等待后台操作结束。"
            elif code == "UNDO_FILES_INCOMPLETE":
                message = "部分文件未能恢复，请核对文件和备份。"
            elif applying:
                message = "还不能确认撤销结果，请先核对修改和操作记录。"
            else:
                message = "无法确定可撤销的范围，请先核对操作记录。"
            self.binding.view.show_undo(message, available=False)
