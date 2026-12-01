# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose ordinary/category file uploads from authoritative project sources."""

from __future__ import annotations

from PyQt6.QtWidgets import QDialog, QMessageBox

from transbridge.paratranz.project_upload import CategorizedUploadSession, upload_namespaces

from .categorized_upload_dialog import CategorizedUploadDialog
from .upload_mode_dialog import UploadModeDialog
from .upload_policy_flow import edit_policy, initial_policy


def open_categorized_upload(context, parent=None, *, batch: bool = False):
    return open_file_upload(context, parent, batch=batch, categorized=True)


def open_file_upload(
    context, parent=None, *, batch=False, categorized: bool | None = None, choose_layout=False, **values
):
    try:
        if values:
            from .download_context import DownloadContext

            context = DownloadContext(context, values)
        namespace = None
        if batch is False:
            namespaces = upload_namespaces(context.collection)
            if len(namespaces) != 1:
                raise ValueError("单独分类上传需要当前插件的唯一来源，请先选择一个插件。")
            namespace = namespaces.pop()
        if batch is None:
            session = CategorizedUploadSession(context, categorized=bool(categorized), select_sources=True)
        else:
            slot_id = getattr(getattr(context, "active_slot", None), "source_id", None)
            session = CategorizedUploadSession(
                context,
                source_namespace=namespace,
                source_ids=(slot_id,) if batch is False and slot_id else None,
                categorized=bool(categorized),
            )
        access = initial_policy(session, parent)
        if access is None:
            return None
        if (batch is None or choose_layout) and categorized is None:
            choice = UploadModeDialog(
                parent, access=access, edit=lambda current, owner: edit_policy(session, current, owner)
            )
            try:
                if choice.exec() != QDialog.DialogCode.Accepted:
                    return None
                categorized, access = choice.categorized, choice.access
            finally:
                choice.deleteLater()
        elif not access.allows_layout(bool(categorized)):
            raise ValueError("项目政策未开放所选上传布局。")
        session.check_policy_target()
        session.categorized = bool(categorized)
    except (ValueError, RuntimeError, AttributeError) as exc:
        QMessageBox.warning(parent, "无法上传", str(exc))
        return None
    dialog = CategorizedUploadDialog(
        context.project_name or "当前工程",
        str(context.active_variant or "当前版本"),
        session.target.project_name or str(session.target.project_id),
        load_preview=session.load_preview,
        upload=session.upload,
        retry_upload=session.retry_upload,
        load_catalog=session.load_source_catalog if batch is None else None,
        batch=batch,
        categorized=categorized,
        policy_access=access,
        parent=parent,
    )
    dialog.show()
    return dialog
