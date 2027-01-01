# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply a permitted status change to the selected cloud strings."""

from contextlib import closing
from copy import copy

from PyQt6 import sip
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from transbridge.converter.translation_entry import STAGE_HIDDEN, STAGE_LABELS, STAGE_LOCKED, STAGE_REVIEWED
from transbridge.paratranz.api.paratranz_strings_api import ParatranzStringsAPI
from transbridge.ui.workers import ApiWorker, ParaTranzOperation, ParaTranzRequestConnection

from .string_dialogs import _BatchStageDialog


def _allowed_stages(permission):
    required = {STAGE_HIDDEN: 3, STAGE_LOCKED: 3, STAGE_REVIEWED: 2}
    return tuple(stage for stage in STAGE_LABELS if permission >= required.get(stage, 1))


def _editable_ids(records, allowed, target):
    if target not in allowed:
        return []
    return [
        record["id"]
        for record in records
        if type(record.get("id")) is int
        and record["id"] > 0
        and type(record.get("stage")) is int
        and record["stage"] in allowed
        and record["stage"] != target
    ]


class StringStageActions(QObject):
    availability_changed = pyqtSignal()
    refresh_requested = pyqtSignal()
    status_changed = pyqtSignal(str)

    def __init__(self, context, *, current_query, start_worker, parent):
        super().__init__(parent)
        self._ctx = context
        self._current_query = current_query
        self._start_worker = start_worker
        self._active = None
        self._generation = 0
        self._account_id = (getattr(self._ctx, "current_user", None) or {}).get("id")
        self._ctx.project_selected.connect(self._invalidate)
        if (changed := getattr(self._ctx, "config_changed", None)) is not None:
            changed.connect(self._invalidate)
        if (changed := getattr(self._ctx, "user_changed", None)) is not None:
            changed.connect(self._user_changed)

    def _invalidate(self, _value):
        self._generation += 1

    def _user_changed(self, user):
        account_id = (user or {}).get("id")
        if self._account_id != account_id:
            self._account_id = account_id
            self._generation += 1

    def _targets(self, records):
        project_id, _ = self._current_query()
        if not project_id or not records:
            return ()
        allowed = _allowed_stages(self._ctx.paratranz_member_permission())
        return tuple(stage for stage in allowed if _editable_ids(records, allowed, stage))

    def available(self, records):
        return self._active is None and bool(self._targets(records))

    def run(self, records):
        tab = self.parent()
        targets = self._targets(records)
        if self._active is not None or not targets:
            return
        config = self._ctx.config
        connection = ParaTranzRequestConnection.capture(config)
        generation = self._generation
        query = self._current_query()
        project_id, _ = query

        def current():
            visible_project, _ = self._current_query()
            return (
                self._generation == generation
                and visible_project == project_id
                and connection.matches(self._ctx.config)
            )

        self._active = operation = object()
        self.availability_changed.emit()
        dialog = _BatchStageDialog(len(records), targets, tab)
        accepted = dialog.exec()
        if sip.isdeleted(self):
            return
        if not accepted:
            self._release(operation)
            return
        if not current() or self._current_query() != query:
            self.status_changed.emit("项目已切换或账号、查询已变化，请重新选择词条。")
            self._release(operation)
            return

        stage = dialog.get_stage()
        ids = _editable_ids(records, _allowed_stages(self._ctx.paratranz_member_permission()), stage)
        skipped = len(records) - len(ids)

        def complete(result, error=""):
            if sip.isdeleted(tab) or self._active is not operation:
                return
            self._active = reporting = object()
            try:
                if not current():
                    return
                received = {value for value in result if type(value) is int} if isinstance(result, list) else set()
                confirmed = len(received.intersection(ids))
                unconfirmed = len(ids) - confirmed
                counts = (("已更新", confirmed), ("跳过", skipped), ("未确认", unconfirmed))
                message = "，".join(f"{label} {count} 条" for label, count in counts if count) + "。"
                if error:
                    message += f"\n{error}"
                if ids:
                    self.refresh_requested.emit()
                notify = QMessageBox.warning if unconfirmed else QMessageBox.information
                notify(tab, "批量更新状态", message)
            finally:
                self._release(reporting)

        if not ids:
            complete([])
            return
        snapshot = config.copy_for_execution() if hasattr(config, "copy_for_execution") else copy(config)

        def update():
            # Selection is limited to the current page (500 rows); edit.items allows 1000 per request.
            with closing(ParatranzStringsAPI(token=snapshot.token, config=snapshot)) as api:
                return api.batch_strings(project_id, "update", ids, stage=stage)

        worker = ApiWorker(ParaTranzOperation(config, update, lambda _: self._release(operation)))
        worker.result.connect(complete)
        worker.error.connect(lambda error: complete(None, error))
        try:
            self._start_worker(worker)
        except RuntimeError:
            complete(None, "未能启动更新，所选词条尚未提交。")

    def _release(self, operation):
        if self._active is operation:
            self._active = None
            if not sip.isdeleted(self):
                self.availability_changed.emit()
