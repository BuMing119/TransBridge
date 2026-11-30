# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Apply a permitted status change to the selected cloud strings."""

from contextlib import closing
from copy import copy

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import QMessageBox

from transbridge.converter.translation_entry import STAGE_HIDDEN, STAGE_LABELS, STAGE_LOCKED, STAGE_REVIEWED
from transbridge.paratranz.api.paratranz_strings_api import ParatranzStringsAPI
from transbridge.ui.workers import ApiWorker, ParaTranzRequestConnection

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
    def __init__(self, tab):
        super().__init__(tab)
        self._tab = tab
        self._ctx = tab._ctx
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

    def _records(self):
        rows = self._tab._table.selectionModel().selectedRows()
        return [record for row in rows if isinstance(record := row.data(Qt.ItemDataRole.UserRole), dict)]

    def _targets(self, records):
        if not self._tab._project_id or not records:
            return ()
        allowed = _allowed_stages(self._ctx.paratranz_member_permission())
        return tuple(stage for stage in allowed if _editable_ids(records, allowed, stage))

    def available(self):
        return self._active is None and bool(self._targets(self._records()))

    def run(self):
        tab = self._tab
        records = self._records()
        targets = self._targets(records)
        if self._active is not None or not targets:
            return
        config = self._ctx.config
        connection = ParaTranzRequestConnection.capture(config)
        generation = self._generation
        query_generation = tab._strings_gen
        project_id = tab._project_id

        def current():
            return (
                self._generation == generation
                and tab._project_id == project_id
                and connection.matches(self._ctx.config)
            )

        self._active = operation = object()
        tab._batch_stage_btn.setEnabled(False)
        dialog = _BatchStageDialog(len(records), targets, tab)
        if not dialog.exec():
            self._release(operation)
            return
        if not current() or tab._strings_gen != query_generation:
            tab._query_status.setText("项目已切换或账号、查询已变化，请重新选择词条。")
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
                    tab.load_strings()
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

        worker = ApiWorker(update, route_http_errors=False)
        worker.result.connect(complete)
        worker.error.connect(lambda error: complete(None, error))
        tab._workers.append(worker)
        worker.finished.connect(lambda: tab._workers.remove(worker))
        try:
            worker.start()
        except RuntimeError as exc:
            tab._workers.remove(worker)
            complete(None, str(exc))

    def _release(self, operation):
        if self._active is operation:
            self._active = None
            if not sip.isdeleted(self._tab):
                self._tab._on_selection_changed()
