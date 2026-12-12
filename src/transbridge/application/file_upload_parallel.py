# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bounded independent file pipelines with owner-thread checks and ordered receipts."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from queue import Empty, Queue
from threading import Event

from transbridge.application.categorized_upload.diagnostics import log_event, log_failure
from transbridge.application.file_upload_stop import UploadStop
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.paratranz.file_transport import FileRequestAdmission


class UploadChecks:
    """Run every contextual check on the owning worker, including phase checks."""

    def __init__(self, stop: UploadStop):
        self.stop = stop
        self.queue = Queue(maxsize=5)
        self.shutdown = Event()

    def request(self):
        if self.stop.is_stopped():
            raise ExternalServiceError(ExternalServiceCategory.CANCELLED, "本轮已停止，未发起后续文件请求。")
        ready, errors = Event(), []
        self.queue.put((ready, errors))
        # A failed check sets stop before the owner can return its exception.
        # Only abandon a queued check if the owner has stopped draining requests.
        while not ready.wait(0.05):
            if self.shutdown.is_set() and not ready.is_set():
                raise ExternalServiceError(ExternalServiceCategory.CANCELLED, "本轮已停止，未发起后续文件请求。")
        if errors:
            raise errors[0]

    def drain(self):
        while True:
            try:
                ready, errors = self.queue.get_nowait()
            except Empty:
                return
            try:
                if self.stop.is_stopped():
                    raise ExternalServiceError(ExternalServiceCategory.CANCELLED, "本轮已停止，未发起后续文件请求。")
                self.stop.check_current()
            except Exception as exc:
                errors.append(exc)
            finally:
                ready.set()


def publish_files_parallel(
    project_id,
    files,
    port,
    inventory,
    mode,
    stop: UploadStop,
    progress,
    *,
    archive_reader=None,
    defer_renames=None,
):
    from .file_upload import FileReceipt, FileUploadReceipt, _publish_parts, _split_group, wire_records

    checks = UploadChecks(stop)
    admission = FileRequestAdmission(port.cancellation, stop.event)
    # A.json and possible a_1.json splits share a scheduling group. One pipeline
    # per group runs at a time, in input order, avoiding overlapping split writes.
    groups = {file.path: _split_group(file.path) for file in files}

    def stopped_receipt(file):
        return (stop.unsent(file.path),), (file,)

    def publish(file):
        try:
            if stop.is_stopped():
                return stopped_receipt(file)
            checks.request()
            try:
                records = wire_records(file)
            except (TypeError, ValueError) as exc:
                log_failure("file_upload_prepare", exc, path=file.path)
                return (FileReceipt(file.path, "failed", str(exc)),), (file,)
            child = port.fork(admission=admission, on_global_failure=lambda _error: stop.event.set())
            retry_files = []
            try:
                parts = _publish_parts(
                    project_id,
                    file,
                    records,
                    inventory,
                    child,
                    mode,
                    stop,
                    checks.request,
                    retry_files,
                    archive_reader=archive_reader,
                    defer_renames=defer_renames,
                )
            finally:
                child.close()
            return parts, tuple(retry_files)
        except Exception as exc:
            log_failure("file_upload_target", exc, path=file.path)
            if stop.is_stopped():
                return stopped_receipt(file)
            return (FileReceipt(file.path, "failed", str(exc)),), (file,)

    executor = ThreadPoolExecutor(max_workers=min(5, port.max_workers), thread_name_prefix="paratranz-upload")
    pending, results, waiting, active_groups = {}, {}, list(enumerate(files)), set()
    try:
        while pending or waiting:
            checks.drain()
            while waiting and len(pending) < port.max_workers and not stop.is_stopped():
                selected = next((row for row in waiting if groups[row[1].path] not in active_groups), None)
                if selected is None:
                    break
                index, file = selected
                waiting.remove(selected)
                active_groups.add(groups[file.path])
                pending[executor.submit(copy_context().run, publish, files[index])] = index
            if not pending:
                break
            done, _ = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
            for future in done:
                index = pending.pop(future)
                active_groups.remove(groups[files[index].path])
                parts, retries = results[index] = future.result()
                for item in parts:
                    log_event(
                        "file_upload_result",
                        path=item.path,
                        status=item.status,
                        source_applied=item.source_applied,
                        translation_applied=item.translation_applied,
                    )
                if progress:
                    progress(len(results), len(files), f"{files[index].path}：{parts[-1].message}")
        for index, file in waiting:
            results[index] = stopped_receipt(file)
    finally:
        # A normal drain may still be followed by the deferred rename batch.
        if pending:
            stop.event.set()
        checks.shutdown.set()
        executor.shutdown(wait=True, cancel_futures=True)
    return FileUploadReceipt(
        tuple(item for index in range(len(files)) for item in results[index][0]),
        tuple(item for index in range(len(files)) for item in results[index][1]),
    )
