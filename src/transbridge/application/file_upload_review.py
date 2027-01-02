# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Private evidence for file uploads confirmed in a later operation."""

from .file_upload_diff import IncompleteUploadSnapshot


def _values(rows):
    # plan_file_changes already validated unique keys. Ignore display order,
    # timestamps and other unrelated service metadata.
    return {
        row["key"]: (row.get("id"), row.get("original"), row.get("translation"), row.get("context"), row.get("stage"))
        for row in rows
    }


class UploadReviewChanged(ValueError):
    """The compared destination is no longer the one about to be written."""


class UploadReview:
    """Collect on one preview worker, then read concurrently during the confirmed upload."""

    def __init__(self):
        self._files = {}
        self._rows = {}

    def capture_file(self, path, remote_path, file_id):
        self._files[path] = remote_path, file_id

    def capture_rows(self, file_id, rows, *, from_archive=False):
        self._rows[file_id] = _values(rows)

    def verify_file(self, path, remote_path, file_id, *, allow_new_part=False):
        if allow_new_part and path not in self._files and file_id is None:
            return
        if self._files.get(path) != (remote_path, file_id):
            raise UploadReviewChanged("云端文件路径或身份已变化，请重新比较并确认上传范围。")

    def verify_rows(self, file_id, rows, *, from_archive=False):
        if self._rows.get(file_id) != _values(rows):
            if from_archive:
                # Exports can omit IDs or fields. Verify against the live file before deciding.
                raise IncompleteUploadSnapshot("无法从归档核实已确认的文件版本。")
            raise UploadReviewChanged("云端词条已变化，请重新比较并确认上传范围。")

    def clear(self):
        self._files.clear()
        self._rows.clear()
