# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt-free guided Project draft and two-phase provisioning coordinator."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
import logging
from pathlib import Path
from typing import Any, Protocol

from transbridge.application.contracts import ErrorCategory
from transbridge.application.io.contracts import FormatId
from transbridge.application.projects import (
    ProjectProvisioningRequest,
    ProjectSourceRequest,
)
from transbridge.ui.project_feedback import project_diagnostic, project_warnings
from transbridge.ui.workbench.file_source_formats import is_plugin_source, project_source_hints

_KEEP_SOURCE_FORMAT = object()
_PREPARE_FAILED = "无法准备新工程。请检查所选文件和工程名称。"
_TRANSLATION_IMPORT_ERRORS = {
    "INITIAL_TRANSLATION_CONFLICT": (
        "多个文件中同一词条的译文或状态不一致。请在“译文来源”中重新选择文件，排除冲突项。"
    ),
    "INITIAL_STRINGS_PLUGIN_REQUIRED": ("Strings 目录只能用于插件。请改选其他译文来源格式，或取消“同时导入已有译文”。"),
    "INITIAL_STRINGS_DIRECTORY_REQUIRED": "请在“译文来源”中只选择一个 Strings 目录。",
}
logger = logging.getLogger(__name__)


def _translation_notes(diagnostics, paths: tuple[str, ...]) -> tuple[str, ...]:
    names = {Path(path).name for path in paths}
    notes = []
    for item in diagnostics:
        if item.get("code") != "INITIAL_TRANSLATION_NO_UPDATES" or item.get("category") == ErrorCategory.INTERNAL:
            continue
        location = item.get("details", {}).get("source_location")
        name = Path(location).name if location else ""
        if name not in names:
            name = Path(paths[0]).name if len(paths) == 1 else ""
        prefix = f"{name}：" if name else "部分来源的"
        notes.append(f"{prefix}已有译文未产生更新，请检查匹配内容及保留或替换设置。")
    return tuple(dict.fromkeys(notes))


class GuidedDraftPhase(StrEnum):
    EDITING = "editing"
    PREPARING = "preparing"
    PREPARED = "prepared"
    COMMITTING = "committing"
    FAILED = "failed"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class GuidedProjectDraftState:
    source_path: str | None
    project_name: str
    default_variant_name: str = "默认"
    migration_sources: tuple[str, ...] = ()
    preview_token: str | None = None
    request_fingerprint: str | None = None
    preview_entry_count: int | None = None
    preview_source_count: int | None = None
    revision: int = 0
    phase: GuidedDraftPhase = GuidedDraftPhase.EDITING
    in_flight: bool = False
    diagnostic_code: str = ""
    diagnostic_message: str = ""
    additional_source_paths: tuple[str, ...] = ()
    source_format_hint: str | None = None
    import_translations: bool = False
    translation_paths: tuple[str, ...] = ()
    translation_format_hint: str | None = None
    replace_existing: bool = False
    strings_lang: str = "chinese"
    completion_notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.revision < 0:
            raise ValueError("draft revision must not be negative")
        if self.preview_token is None and self.request_fingerprint is not None:
            raise ValueError("request fingerprint requires a prepared preview")
        if self.phase in {GuidedDraftPhase.PREPARING, GuidedDraftPhase.COMMITTING} and not self.in_flight:
            raise ValueError("active draft phases must be marked in-flight")
        if self.in_flight and self.phase not in {GuidedDraftPhase.PREPARING, GuidedDraftPhase.COMMITTING}:
            raise ValueError("only prepare/commit phases may be in-flight")

    @property
    def can_submit(self) -> bool:
        if self.phase is GuidedDraftPhase.COMPLETED or self.diagnostic_code == "PROJECT_VIEW_INSTALL_FAILED":
            return False
        if not self.project_name.strip() or not self.default_variant_name.strip():
            return False
        return not self.import_translations or bool(
            self.source_paths
            and self.translation_paths
            and (
                self.translation_format_hint != "strings-directory"
                or len(self.translation_paths) == 1
                and self.strings_lang.strip()
            )
        )

    @property
    def translation_path(self) -> str | None:
        """Compatibility accessor for callers displaying one selected donor."""
        return self.translation_paths[0] if self.translation_paths else None

    @property
    def source_paths(self) -> tuple[str, ...]:
        """Keep the single-path entry point compatible with existing callers."""
        return (() if self.source_path is None else (self.source_path,)) + self.additional_source_paths

    @property
    def summary(self) -> str:
        source_count = self.preview_source_count
        if source_count is None:
            source_count = len(self.source_paths) + len(self.migration_sources)
        kind = "空工程" if self.source_path is None else f"文件 {Path(self.source_path).name}"
        if len(self.source_paths) > 1:
            kind = f"{len(self.source_paths)} 个文件（导入同一个工程）"
        summary = (
            f"将创建本地工程“{self.project_name or '未命名'}”、翻译版本"
            f"“{self.default_variant_name or '未命名'}”，来源：{kind}。"
        )
        if self.preview_entry_count is not None and self.phase is GuidedDraftPhase.PREPARED:
            summary += f" 已验证 {source_count} 个来源、{self.preview_entry_count} 条内容。"
        return summary


class ProjectProvisioningCommands(Protocol):
    def prepare_create(self, request, context): ...

    def commit_create(self, token: str, context, *, request_fingerprint: str | None = None): ...

    def discard_create(self, token: str, context): ...


OperationDispatcher = Callable[
    [Callable[[], object], str, Callable[[object], None], Callable[[str], None]],
    bool,
]


def _direct_dispatch(
    operation: Callable[[], object],
    _message: str,
    on_result: Callable[[object], None],
    on_error: Callable[[str], None],
) -> bool:
    try:
        on_result(operation())
    except Exception as exc:  # direct mode is primarily for headless callers/tests
        on_error(str(exc))
    return True


class GuidedProjectCoordinator:
    """Own draft identity and submit each prepare/commit intent at most once."""

    def __init__(
        self,
        commands: ProjectProvisioningCommands,
        context: object,
        *,
        dispatch: OperationDispatcher | None = None,
        on_state: Callable[[GuidedProjectDraftState], None] | None = None,
        on_created: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._commands = commands
        self._context = context
        self._dispatch = dispatch or _direct_dispatch
        self._on_state = on_state or (lambda _state: None)
        self._on_created = on_created or (lambda _value: None)
        self._state = GuidedProjectDraftState(None, "")
        self._operation_generation = 0

    @property
    def state(self) -> GuidedProjectDraftState:
        return self._state

    def begin(self, source_path: str | None) -> GuidedProjectDraftState:
        return self.begin_sources(() if source_path is None else (source_path,))

    def begin_sources(
        self, source_paths: tuple[str, ...], *, source_format_hint: str | None = None
    ) -> GuidedProjectDraftState:
        self._invalidate_operation()
        self._discard_preview()
        normalized = _normalized_paths(source_paths)
        first = normalized[0] if normalized else None
        suggested = _suggested_name(normalized)
        self._state = GuidedProjectDraftState(
            first,
            suggested,
            revision=self._state.revision + 1,
            additional_source_paths=normalized[1:],
            source_format_hint=source_format_hint if source_format_hint in project_source_hints(normalized) else None,
        )
        self._publish()
        return self._state

    def set_source_paths(self, source_paths: tuple[str, ...], *, source_format_hint=_KEEP_SOURCE_FORMAT) -> bool:
        paths = _normalized_paths(source_paths)
        if paths == self._state.source_paths:
            return False
        # Follow the automatic suggestion only until the user gives the project a name.
        name = self._state.project_name
        if name == _suggested_name(self._state.source_paths):
            name = _suggested_name(paths)
        hint = self._state.source_format_hint if source_format_hint is _KEEP_SOURCE_FORMAT else source_format_hint
        return self._edit(
            source_path=paths[0] if paths else None,
            additional_source_paths=paths[1:],
            project_name=name,
            source_format_hint=hint if hint in project_source_hints(paths) else None,
        )

    def set_source_format(self, value: str | None) -> bool:
        if value is not None and value not in project_source_hints(self._state.source_paths):
            return False
        return self._edit(source_format_hint=value)

    def set_translation_options(
        self, *, enabled, path=None, paths=None, format_hint, replace_existing, strings_lang
    ) -> bool:
        selected = paths if paths is not None else (() if not path else (path,))
        unique = {}
        for value in selected:
            if str(value).strip():
                unique.setdefault(str(Path(value)).casefold(), str(value).strip())
        return self._edit(
            import_translations=bool(enabled),
            translation_paths=tuple(unique.values()),
            translation_format_hint=format_hint,
            replace_existing=bool(replace_existing),
            strings_lang=strings_lang.strip(),
        )

    def set_project_name(self, value: str) -> bool:
        return self._edit(project_name=value)

    def set_variant_name(self, value: str) -> bool:
        return self._edit(default_variant_name=value)

    def set_migration_sources(self, values: tuple[str, ...]) -> bool:
        normalized = tuple(str(Path(value)) for value in values if str(value).strip())
        return self._edit(migration_sources=normalized)

    def prepare(self) -> bool:
        """Prepare a preview without committing it for explicit two-phase callers."""

        return self._prepare(commit_on_success=False)

    def create(self) -> bool:
        """Run prepare and commit internally as one user action."""

        return self._prepare(commit_on_success=True)

    def _prepare(self, *, commit_on_success: bool) -> bool:
        if self._state.in_flight or not self._state.can_submit:
            return False
        try:
            request = self._request()
        except Exception:  # input remains editable and no application command is submitted
            logger.exception("Could not build project creation request")
            self._fail(
                "PROJECT_DRAFT_INVALID",
                "请检查工程名称、翻译版本名称和所选文件。名称长度应为 1 至 80 个字符，不能包含换行符或制表符。",
            )
            return False
        self._operation_generation += 1
        generation = self._operation_generation
        self._state = replace(
            self._state,
            phase=GuidedDraftPhase.PREPARING,
            in_flight=True,
            diagnostic_code="",
            diagnostic_message="",
        )
        self._publish()
        accepted = self._dispatch(
            lambda: self._commands.prepare_create(request, self._context),
            "正在创建本地翻译工程…" if commit_on_success else "正在检查来源文件并准备工程…",
            lambda result: self._finish_prepare(generation, result, commit_on_success=commit_on_success),
            lambda message: self._finish_transport_error(generation, message),
        )
        if not accepted and generation == self._operation_generation:
            self._fail("UI_OPERATION_BUSY", "另一项后台操作仍在进行，请稍候重试。")
        return accepted

    def commit(self) -> bool:
        state = self._state
        if state.in_flight or not state.preview_token or not state.request_fingerprint:
            return False
        self._operation_generation += 1
        generation = self._operation_generation
        token = state.preview_token
        fingerprint = state.request_fingerprint
        self._state = replace(
            state,
            phase=GuidedDraftPhase.COMMITTING,
            in_flight=True,
            diagnostic_code="",
            diagnostic_message="",
        )
        self._publish()
        accepted = self._dispatch(
            lambda: self._commands.commit_create(
                token,
                self._context,
                request_fingerprint=fingerprint,
            ),
            "正在创建本地翻译工程…",
            lambda result: self._finish_commit(generation, result),
            lambda message: self._finish_transport_error(generation, message),
        )
        if not accepted and generation == self._operation_generation:
            self._fail("UI_OPERATION_BUSY", "另一项后台操作仍在进行，请稍候重试。")
        return accepted

    def discard(self) -> None:
        self._invalidate_operation()
        self._discard_preview()
        self._state = replace(
            self._state,
            preview_token=None,
            request_fingerprint=None,
            preview_entry_count=None,
            preview_source_count=None,
            phase=GuidedDraftPhase.EDITING,
            in_flight=False,
            revision=self._state.revision + 1,
        )
        self._publish()

    def _edit(self, **changes) -> bool:
        if self._state.in_flight:
            return False
        unchanged = all(getattr(self._state, key) == value for key, value in changes.items())
        if unchanged:
            return False
        self._discard_preview()
        self._state = replace(
            self._state,
            **changes,
            preview_token=None,
            request_fingerprint=None,
            preview_entry_count=None,
            preview_source_count=None,
            phase=GuidedDraftPhase.EDITING,
            diagnostic_code="",
            diagnostic_message="",
            completion_notes=(),
            revision=self._state.revision + 1,
        )
        self._publish()
        return True

    def _request(self) -> ProjectProvisioningRequest:
        options = {"require_complete": True}
        if self._state.import_translations:
            options["initial_translation"] = {
                "locations": self._state.translation_paths,
                "format_hint": self._state.translation_format_hint,
                "replace_existing": self._state.replace_existing,
                "strings_lang": self._state.strings_lang,
            }
        sources = tuple(
            ProjectSourceRequest(
                path,
                FormatId.PLUGIN_SSE if is_plugin_source(path) else self._state.source_format_hint,
                options=tuple(options.items()),
            )
            for path in self._state.source_paths
        )
        # Legacy programmatic migration_sources retain their registration semantics.
        # The current form uses initial_translation only: it is folded into each
        # primary source and must never become an extra editable source.
        migrations = tuple(ProjectSourceRequest(value) for value in self._state.migration_sources)
        return ProjectProvisioningRequest(
            project_name=self._state.project_name,
            default_variant_name=self._state.default_variant_name,
            source=sources[0] if sources else None,
            migration_sources=migrations,
            additional_sources=sources[1:],
        )

    def _finish_prepare(self, generation: int, result: object, *, commit_on_success: bool = False) -> None:
        if generation != self._operation_generation:
            self._discard_late_preview(result)
            return
        if not getattr(result, "is_success", False) or getattr(result, "value", None) is None:
            self._fail_result(result)
            return
        value = dict(result.value)
        self._state = replace(
            self._state,
            preview_token=str(value["token"]),
            request_fingerprint=str(value["request_fingerprint"]),
            preview_entry_count=int(value.get("entry_count", 0)),
            preview_source_count=int(value.get("source_count", 0)),
            completion_notes=_translation_notes(value.get("diagnostics", ()), self._state.source_paths),
            phase=GuidedDraftPhase.PREPARED,
            in_flight=False,
            revision=self._state.revision + 1,
        )
        if commit_on_success:
            self.commit()
        else:
            self._publish()

    def _finish_commit(self, generation: int, result: object) -> None:
        if generation != self._operation_generation:
            return
        if not getattr(result, "is_success", False) or getattr(result, "value", None) is None:
            # S02 commit tokens are one-shot even when the atomic publication
            # returns a failure.  Keep editable inputs but require a new preview.
            self._state = replace(
                self._state,
                preview_token=None,
                request_fingerprint=None,
                preview_entry_count=None,
                preview_source_count=None,
            )
            self._fail_result(result)
            return
        value = dict(result.value)
        self._state = replace(
            self._state,
            phase=GuidedDraftPhase.COMPLETED,
            in_flight=False,
            completion_notes=self._state.completion_notes + project_warnings(result, "请核对新工程的内容和设置。"),
            preview_token=None,
            request_fingerprint=None,
            diagnostic_code="",
            diagnostic_message="",
            revision=self._state.revision + 1,
        )
        self._publish()
        self._on_created(value)

    def _finish_transport_error(self, generation: int, message: str) -> None:
        if generation == self._operation_generation:
            logger.warning("Project creation failed while %s: %s", self._state.phase, message)
            if self._state.phase is GuidedDraftPhase.COMMITTING:
                self._state = replace(
                    self._state,
                    preview_token=None,
                    request_fingerprint=None,
                    preview_entry_count=None,
                    preview_source_count=None,
                )
                reason = "还不能确认工程是否已创建。请先返回开始页查看本地工程。"
            else:
                reason = _PREPARE_FAILED
            self._fail("PROJECT_PROVISIONING_FAILED", reason)

    def _fail_result(self, result: object) -> None:
        diagnostics = tuple(getattr(result, "diagnostics", ()))
        fallback = (
            _PREPARE_FAILED
            if self._state.phase is GuidedDraftPhase.PREPARING
            else "无法完成工程创建。请返回开始页查看本地工程。"
        )
        if not diagnostics:
            self._fail("PROJECT_PROVISIONING_FAILED", fallback)
            return
        diagnostic = diagnostics[0]
        logger.warning("Could not create project (%s): %s", diagnostic.code, diagnostic.message)
        location = dict(diagnostic.details).get("source_location")
        if diagnostic.category == ErrorCategory.INTERNAL:
            message = fallback
        elif diagnostic.code in _TRANSLATION_IMPORT_ERRORS:
            prefix = f"来源「{Path(location).name}」：" if location else ""
            message = prefix + _TRANSLATION_IMPORT_ERRORS[diagnostic.code]
        elif location:
            reason = (
                "请检查来源文件和已有译文的格式，或取消“同时导入已有译文”。"
                if self._state.import_translations
                else "请检查文件是否完整，所选格式是否正确。"
            )
            message = f"无法导入 {location}。{reason}"
        else:
            message = project_diagnostic(diagnostic, fallback)
        self._fail(diagnostic.code, message)

    def _fail(self, code: str, message: str) -> None:
        self._state = replace(
            self._state,
            phase=GuidedDraftPhase.FAILED,
            in_flight=False,
            diagnostic_code=code,
            diagnostic_message=message,
            revision=self._state.revision + 1,
        )
        self._publish()

    def _discard_preview(self) -> None:
        token = self._state.preview_token
        if token:
            self._commands.discard_create(token, self._context)

    def _discard_late_preview(self, result: object) -> None:
        if getattr(result, "is_success", False) and getattr(result, "value", None):
            token = result.value.get("token")
            if token:
                self._commands.discard_create(str(token), self._context)

    def _invalidate_operation(self) -> None:
        self._operation_generation += 1

    def _publish(self) -> None:
        self._on_state(self._state)


def _normalized_paths(paths):
    unique = {}
    for path in paths:
        if str(path).strip():
            normalized = str(Path(path))
            unique.setdefault(normalized.casefold(), normalized)
    return tuple(unique.values())


def _suggested_name(paths):
    if not paths:
        return "新工程"
    return Path(paths[0]).stem if len(paths) == 1 else "新翻译工程"


__all__ = [
    "GuidedDraftPhase",
    "GuidedProjectCoordinator",
    "GuidedProjectDraftState",
    "OperationDispatcher",
    "ProjectProvisioningCommands",
]
