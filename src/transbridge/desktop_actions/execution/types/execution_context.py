# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ExecutionContext:
    """Pin the source at dispatch and recheck the project before committing a desktop action."""

    app_context: Any = None
    request_context: Any = None
    owner_id: str = ""
    cancellation_token: Any = None
    captured_collection: Any = field(default=None, init=False, repr=False)
    captured_version_identity: tuple[str, str] | None = field(default=None, init=False, repr=False)
    captured_project_revision: int | None = field(default=None, init=False, repr=False)
    captured_variant_revision: int | None = field(default=None, init=False, repr=False)
    captured_dictionary_source_path: str = field(default="", init=False, repr=False)
    captured_source_key: str | None = field(default=None, init=False, repr=False)
    _captured_workbench_source: dict | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.capture_target()

    def capture_target(self) -> None:
        """Refresh the source and its revisions together after a successful command."""
        app_ctx = self.app_context
        if app_ctx is None:
            return
        collection = getattr(app_ctx, "collection", None)
        self.captured_collection = collection
        self.captured_version_identity = getattr(app_ctx, "active_version_identity", None)
        self.captured_project_revision = getattr(app_ctx, "project_revision", None)
        self.captured_variant_revision = getattr(app_ctx, "variant_revision", None)
        from transbridge.application.projects.dictionary_apply import dictionary_source_path

        from ..workbench_rows import workbench_source_identity

        self.captured_dictionary_source_path = dictionary_source_path(app_ctx)
        self.captured_source_key = getattr(app_ctx, "active_key", None)
        self._captured_workbench_source = workbench_source_identity(app_ctx)

    @property
    def captured_workbench_source(self) -> dict | None:
        """Return the source registration captured for this operation."""
        return None if self._captured_workbench_source is None else self._captured_workbench_source.copy()

    def safe_mutate_wait(self, fn: Callable[[], Any]) -> Any:
        return self.call_on_app_thread(self.app_context, fn)

    @staticmethod
    def call_on_app_thread(app_ctx: Any, fn: Callable[[], Any]) -> Any:
        """Use the host's dispatcher when working with a live desktop."""
        dispatch = getattr(app_ctx, "desktop_dispatch", None)
        return fn() if dispatch is None else dispatch.call(fn, lambda: None)

    def commit_label_state(self, entry_labels, label_library, *, before, expected_variant_revision, exact_changes):
        """Apply the exact label delta only while the project and its read revision still match."""
        from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef

        def commit():
            if self.cancellation_token is not None:
                self.cancellation_token.raise_if_cancelled()
            app = self.app_context
            identity = self.captured_version_identity
            if identity is None or app.active_version_identity != identity:
                raise RuntimeError("活动工程或翻译版本已变化，标签修改未提交。")
            if app.variant_revision != expected_variant_revision or (app.label_library or {}) != before[1]:
                raise RuntimeError("词条或标签已变化，请重新核对操作范围。")
            project_id, variant_id = identity
            result = app.replace_projected_labels(
                entry_labels,
                label_library,
                expected_project_revision=app.project_revision,
                expected_variant_revision=expected_variant_revision,
                expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
                exact_changes=exact_changes,
            )
            if hasattr(result, "is_success") and not result.is_success:
                diagnostics = tuple(getattr(result, "diagnostics", ()))
                raise RuntimeError(diagnostics[0].message if diagnostics else "标签变更提交失败。")
            return result

        return self.safe_mutate_wait(commit)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(object.__getattribute__(self, "app_context"), name)
