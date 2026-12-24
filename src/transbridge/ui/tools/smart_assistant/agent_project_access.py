# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Worker-owned, temporary read access to selected findings in another project."""

from concurrent.futures import ThreadPoolExecutor
import logging
from threading import Event

logger = logging.getLogger(__name__)


def result_label(row):
    source = row["context"]
    return (
        f"来源工程 {source.project_id} · 版本 {source.variant_id}\n"
        f"会话 {source.session_id} · 请求 {row['request_id']}\n"
        f"调查 {row['run_id']} · 结果版本 {row['version']} · 第 {row['index'] + 1} 项"
    )


def _summary(rows, materials):
    lines = []
    for row, material in zip(rows, materials, strict=True):
        source = row["context"]
        if (
            material["material_only"] is not True
            or material["project_id"] != source.project_id
            or material["variant_id"] != source.variant_id
            or any(material[key] != row[key] for key in ("run_id", "version", "index"))
        ):
            raise PermissionError("授权的结果已变化")
        finding = material["finding"]
        lines.append(result_label(row))
        lines.append("调查目标 · " + row["goal"])
        lines.append("依据 · " + finding["reason"])
        if "suggestion" in finding:
            lines.append("建议译文 · " + finding["suggestion"])
        lines.append("")
    return "\n".join(lines)


class ProjectReviewAccess:
    """Serialize authorization, reads and revocation without blocking the GUI thread."""

    def __init__(self, service, context, request_id):
        self._service = service
        self._projects = service.agent_runtime.projects
        self._context = context
        self._request_id = request_id
        self._cancel = Event()
        self.changed = Event()
        self._sessions = {context.session_id}
        self._rows = ()
        self._tokens = []
        self._subscriptions = []
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="project-review")

    def load(self):
        self._cancel.set()
        self._cancel = Event()
        self.changed.clear()
        return self._pool.submit(self._load, self._cancel)

    def _load(self, cancel):
        self._release()
        if cancel.is_set():
            return ()
        if not self._subscriptions:
            self._subscriptions.append(self._projects.subscribe(self.changed.set))
            self._subscriptions.append(self._service.subscribe(self._notify))
        candidates = self._projects.result_candidates(self._context, self._request_id)
        self._sessions = {self._context.session_id, *(r["context"].session_id for r in candidates)}
        return candidates

    def _notify(self, session_id):
        if session_id in self._sessions:
            self.changed.set()

    def authorize(self, rows):
        return self._pool.submit(self._authorize, rows, self._cancel)

    def _authorize(self, rows, cancel):
        self._release()
        try:
            self._rows = rows
            for row in rows:
                if self.changed.is_set() or cancel.is_set():
                    raise PermissionError("调查授权已变化")
                source = row["context"]
                token = self._projects.authorize_result(
                    source,
                    row["request_id"],
                    run_id=row["run_id"],
                    version=row["version"],
                    index=row["index"],
                    target=self._context,
                    target_request_id=self._request_id,
                )
                self._tokens.append((source, token))
        except Exception:
            self._release()
            raise
        return self._read(cancel)

    def recheck(self):
        return self._pool.submit(self._read, self._cancel)

    def _read(self, cancel):
        try:
            if cancel.is_set() or self.changed.is_set():
                raise PermissionError("调查授权已变化")
            materials = self._projects.summary_material(
                self._context, self._request_id, [token for _, token in self._tokens]
            )
            return _summary(self._rows, materials)
        except Exception:
            self._release()
            raise

    def _release(self):
        self._rows = ()
        while self._tokens:
            source, token = self._tokens.pop()
            try:
                self._projects.revoke_result(source, token)
            except PermissionError:
                logger.info("Cross-project result grant already invalid")
            except Exception:
                logger.exception("Could not revoke a temporary project review grant")

    def _finish(self):
        self._release()
        for unsubscribe in self._subscriptions:
            try:
                unsubscribe()
            except Exception:
                logger.exception("Could not unsubscribe from project review updates")
        self._subscriptions.clear()

    def close(self):
        if self._cancel.is_set():
            return
        self._cancel.set()
        # A late authorization is unwound by the same worker even after Qt has destroyed the view.
        self._pool.submit(self._finish)
        self._pool.shutdown(wait=False)
