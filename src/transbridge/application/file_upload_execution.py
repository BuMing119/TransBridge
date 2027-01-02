# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A single file's comparison, identity migration and ordered write phases."""

from transbridge.application.categorized_upload.diagnostics import log_failure
from transbridge.application.file_upload_diff import FileUploadChanges, IncompleteUploadSnapshot, plan_file_changes
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.sync_log.scope import event, file_rows
from transbridge.application.sync_log.upload import decisions, file_comparison, write_attempt


def comparison_plan(project_id, file_id, records, port, mode, archive_reader=None, *, observe_rows=None):
    """Archive exports omit some authoritative fields; supplement only that file."""
    if file_id is None:
        event("upload_skipped_comparison", reason="missing_remote_file")
        return FileUploadChanges(
            source_changed=mode in {"orig_only", "both"}, translations=records if mode == "both" else ()
        )
    if mode == "trans_force" and not any(row["translation"].strip() for row in records):
        event("upload_skipped_comparison", reason="all_local_blank")
        return FileUploadChanges()
    if archive_reader is not None:
        try:
            rows = archive_reader(project_id, file_id)
            changes = _compare(records, rows, file_id, mode, from_archive=True)
            if observe_rows is not None:
                observe_rows(file_id, rows, from_archive=True)
            return changes
        except IncompleteUploadSnapshot:
            event("upload_fallback", reason="incomplete_archive")
    rows = port.get_file_translation(project_id, file_id)
    changes = _compare(records, rows, file_id, mode, from_archive=False)
    if observe_rows is not None:
        observe_rows(file_id, rows, from_archive=False)
    return changes


def _compare(records, rows, file_id, mode, *, from_archive):
    source = "archive" if from_archive else "file"
    file_rows("upload_remote", rows, file_id, source=source)
    with decisions(records, source) as on_decision:
        return plan_file_changes(
            records, rows, file_id=file_id, mode=mode, from_archive=from_archive, on_decision=on_decision
        )


def upload_one(
    project_id,
    path,
    records,
    inventory,
    port,
    mode,
    cancelled,
    check_current,
    *,
    stop_reason=lambda: "",
    archive_reader=None,
    defer_renames=None,
):
    from .file_upload import FileReceipt

    source_applied = translation_applied = renamed = attempted = False
    phase = "comparison"
    for attempt in range(2):
        try:
            remote_path, file_id = inventory.resolve(path)
            if inventory.review is not None:
                # Revalidate after a 404 relocation and before publishing a split part.
                inventory.review.verify_file(path, remote_path, file_id, allow_new_part=True)
        except ValueError as exc:
            log_failure("file_upload_resolve", exc, path=path, project_id=project_id)
            return FileReceipt(path, "failed", str(exc), source_applied or renamed, translation_applied)
        try:
            with file_comparison(path, file_id, records, remote_path=remote_path, attempt=attempt + 1):
                if mode in {"trans_safe", "trans_force", "trans_fill_empty"} and file_id is None:
                    event("upload_skipped_comparison", reason="missing_remote_file")
                    return FileReceipt(path, "skipped", "仅导入译文：云端没有此文件，已跳过。")
                if mode == "trans_force" and not any(row["translation"].strip() for row in records):
                    event("upload_skipped_comparison", reason="all_local_blank")
                    return FileReceipt(path, "unchanged", "没有可强制导入的非空差异译文。")
                phase = "comparison"
                check_current()
                _check_cancelled(cancelled)
                plan = comparison_plan(
                    project_id,
                    file_id,
                    records,
                    port,
                    mode,
                    archive_reader if attempt == 0 else None,
                    observe_rows=inventory.review.verify_rows if inventory.review is not None else None,
                )
            if plan.renames:
                if not plan.source_changed and not plan.translations and defer_renames is not None:
                    deferred = defer_renames(plan.renames)
                    if deferred is not None:
                        return deferred
                phase = "rename"
                check_current()
                _check_cancelled(cancelled)
                attempted = True
                # The gateway returns only after every requested ID/key is confirmed.
                with write_attempt("rename", plan.renames, file_id=file_id, path=path):
                    port.rename_keys(project_id, plan.renames)
                    event("write_result", status="confirmed")
                renamed = True
            results = []
            if plan.source_changed:
                phase = "source"
                check_current()
                _check_cancelled(cancelled)
                attempted = True
                with write_attempt("create" if file_id is None else "update", records, path=path, file_id=file_id):
                    if file_id is None:
                        result = port.create(project_id, path, records)
                        _validate_write(result)
                        if type(result.file_id) is not int or result.file_id < 1:
                            raise ValueError("创建响应未返回文件 ID，结果待核实。")
                        file_id = result.file_id
                        inventory.record_created(path, file_id)
                    else:
                        result = port.update(project_id, file_id, path, records)
                        _validate_write(result)
                    event("write_result", status=result.status, file_id=file_id)
                results.append(result.status)
                source_applied |= result.status == "applied"
            translations = plan.translations
            if mode != "orig_only" and translations:
                phase = "translation"
                check_current()
                _check_cancelled(cancelled)
                attempted = True
                result = translate_parts(
                    project_id, file_id, path, translations, port, mode == "trans_force", cancelled, check_current
                )
                results.append(result.status)
                translation_applied |= result.status == "applied"
            unchanged = not renamed and all(status in {"hashMatched", "unchanged"} for status in results)
            message = "本地与云端内容一致，无需更新。" if unchanged else "文件操作完成。"
            if mode == "trans_fill_empty":
                message = f"已提交填空 {len(translations)} 条，云端已有译文跳过 {plan.skipped_nonblank} 条。"
            if mode in {"both", "trans_safe"} and translations:
                message += "译文使用安全导入，人工译文等由服务端保留。"
            return FileReceipt(
                path, "unchanged" if unchanged else "succeeded", message, source_applied or renamed, translation_applied
            )
        except ExternalServiceError as exc:
            renamed |= phase == "rename" and bool(getattr(exc, "confirmed_ids", ()))
            translation_applied |= bool(getattr(exc, "translation_applied", False))
            log_failure("file_upload_request", exc, path=path, project_id=project_id)
            if exc.status == 404 and attempt == 0:
                try:
                    _check_cancelled(cancelled)
                    inventory.relocate(port, project_id, remote_path)
                except Exception as refresh_error:
                    log_failure("file_upload_relocate", refresh_error, path=path)
                    if getattr(refresh_error, "category", None) is ExternalServiceCategory.CANCELLED:
                        status, message = _interrupted(stop_reason())
                    else:
                        status, message = "failed", f"重新定位文件失败：{refresh_error}"
                    return FileReceipt(
                        path,
                        status,
                        _committed_message(message, renamed, source_applied),
                        source_applied or renamed,
                        translation_applied,
                        getattr(refresh_error, "status", None),
                    )
                continue
            if exc.status == 413:
                # Only the source-file import owns file splitting. Reads and ID
                # migrations must never accidentally publish additional files.
                if phase == "source" and not (renamed or source_applied or translation_applied):
                    return FileReceipt(path, "too_large", "文件过大。", source_applied, translation_applied)
                operation = (
                    "云端比较读取" if phase == "comparison" else "排序 key 更新" if phase == "rename" else "文件操作"
                )
                message = f"{operation}超过服务器大小限制，未创建其他文件。"
                status = "failed"
            elif exc.category is ExternalServiceCategory.CANCELLED:
                status, message = _interrupted(stop_reason())
            elif phase == "comparison":
                status, message = "failed", f"无法读取云端文件进行比较，后续写入已停止：{exc}"
            elif exc.status == 403:
                status, message = "failed", "权限不足：文件操作需要相应管理员权限，未回退到词条接口。"
            elif exc.status == 423:
                status, message = "failed", "文件正在被其他用户更新或回滚，请稍后重试。"
            else:
                uncertain = exc.status is None or exc.status >= 500
                status = "uncertain" if uncertain else "failed"
                message = f"文件操作{'结果待核实，不自动重发' if uncertain else '失败'}：{exc}"
            return FileReceipt(
                path,
                status,
                ("部分译文已提交；" if translation_applied else "")
                + _committed_message(message, renamed, source_applied),
                source_applied or renamed,
                translation_applied,
                exc.status,
            )
        except Exception as exc:
            renamed |= phase == "rename" and bool(getattr(exc, "confirmed_ids", ()))
            translation_applied |= bool(getattr(exc, "translation_applied", False))
            log_failure("file_upload_request", exc, path=path, project_id=project_id)
            message = (
                f"无法比较云端文件，后续写入已停止：{exc}" if phase == "comparison" else f"文件操作未完整完成：{exc}"
            )
            return FileReceipt(
                path,
                "uncertain" if attempted and phase != "comparison" else "failed",
                ("部分译文已提交；" if translation_applied else "")
                + _committed_message(message, renamed, source_applied),
                source_applied or renamed,
                translation_applied,
            )
    raise RuntimeError("unreachable file upload state")


def _check_cancelled(cancelled):
    if cancelled():
        raise ExternalServiceError(ExternalServiceCategory.CANCELLED, "文件上传已取消。")


def _interrupted(stop_reason):
    if stop_reason:
        return "skipped", stop_reason
    return "cancelled", "请求已取消；已提交的文件操作可能已生效。"


def _committed_message(message, renamed, source_applied):
    return ("排序 key 已提交；" if renamed else "") + ("原文已提交；" if source_applied else "") + message


def _validate_write(result):
    if getattr(result, "status", None) not in {"applied", "hashMatched", "unchanged"}:
        raise ValueError("文件操作未返回有效成功确认，结果待核实。")


def translate_parts(project_id, file_id, path, records, port, force, cancelled, check_current):
    """An oversized translation import is chunked inside the SAME remote file."""
    from .file_upload import FileWriteResult

    check_current()
    _check_cancelled(cancelled)
    try:
        with write_attempt("translation", records, path=path, file_id=file_id, force=force):
            result = port.translate(project_id, file_id, path, records, force=force)
            _validate_write(result)
            event("write_result", status=result.status)
            return result
    except ExternalServiceError as exc:
        if exc.status != 413 or len(records) <= 1:
            raise
    middle = len(records) // 2
    first = translate_parts(project_id, file_id, path, records[:middle], port, force, cancelled, check_current)
    try:
        second = translate_parts(project_id, file_id, path, records[middle:], port, force, cancelled, check_current)
    except Exception as exc:
        # Keep the original category/status so cancellation and global rejection
        # still stop the other pipelines, but never replay completed chunks.
        if isinstance(exc, ExternalServiceError):
            error = ExternalServiceError(
                exc.category,
                "部分译文已处理，后续导入未完成；请查看文件结果。",
                status=exc.status,
            )
        else:
            error = RuntimeError("部分译文已处理，后续导入未完成；请查看文件结果。")
        error.translation_applied = first.status == "applied" or bool(getattr(exc, "translation_applied", False))
        raise error from exc
    applied = first.status == "applied" or second.status == "applied"
    return FileWriteResult("applied" if applied else "unchanged", file_id)
