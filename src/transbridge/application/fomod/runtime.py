# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""TaskRuntime adapters for typed FOMOD workloads."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, JobRef, OperationOutcome
from transbridge.application.tasks import (
    JobCapabilities,
    JobSpec,
    JobState,
    OwnerRef,
    TaskCancelled,
    TaskCleanupFailed,
    TaskRuntime,
    TransitionError,
)
from transbridge.fileops.archive import inspect_archive
from transbridge.fileops.archive_policy import ArchivePolicy, ArchivePolicyError
from transbridge.filesystem_paths import extended_path

from .models import FomodRunSpec, PipelineResult, StageEvent, StageEventType
from .pipeline import PipelineEngine
from .review import ReviewOptions

logger = logging.getLogger(__name__)


def cleanup_owned_workspace(workspace_root: str, run_id: str) -> None:
    """Release a newly allocated temporary root, never a caller-provided parent."""
    root = extended_path(workspace_root, force=True)
    run = root / run_id
    try:
        if run.parent != root or run.name != run_id or run_id in {"", ".", ".."}:
            raise ValueError("Invalid FOMOD run directory")
        if root.is_symlink() or root.is_junction() or run.is_symlink() or run.is_junction():
            raise ValueError("FOMOD workspace was redirected")
        if run.exists():
            if run.resolve(strict=True).parent != root.resolve(strict=True):
                raise ValueError("FOMOD run directory changed")
            shutil.rmtree(run)
        root.rmdir()  # Preserve anything outside the owned run directory.
    except (OSError, ValueError) as exc:
        raise TaskCleanupFailed(f"FOMOD workspace retained: {workspace_root}") from exc


def release_workspace(root: str, spec: FomodRunSpec, report: PipelineResult | None) -> PipelineResult | None:
    """Preserve completed results if removing the run directory fails after publication."""
    try:
        cleanup_owned_workspace(root, spec.run_id)
    except TaskCleanupFailed as exc:
        if report is None or report.outcome not in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
            raise
        logger.warning("FOMOD 工作目录未能清理：%s", root, exc_info=True)
        diagnostic = Diagnostic("FOMOD_WORKSPACE_RETAINED", str(exc), severity=DiagnosticSeverity.WARNING)
        report = replace(report, diagnostics=(*report.diagnostics, diagnostic))
    if report is None:
        return None
    workspace = spec.workspace

    def retained(items):
        return tuple(item for item in items if not Path(item.location).is_relative_to(workspace))

    stages = tuple(replace(stage, artifacts=retained(stage.artifacts)) for stage in report.stages)
    return replace(report, stages=stages, artifacts=retained(report.artifacts))


class FomodPipelineFailed(RuntimeError):
    def __init__(self, report: PipelineResult) -> None:
        self.report = report
        codes = ",".join(diagnostic.code for diagnostic in report.diagnostics)
        super().__init__(f"FOMOD pipeline failed: {codes or 'unknown'}")


class TaskRuntimeRunGuard:
    def __init__(self, runtime: TaskRuntime, ref: JobRef, owner: OwnerRef) -> None:
        self._runtime = runtime
        self._ref = ref
        self._owner = owner

    def publish(self, event: StageEvent) -> None:
        """Expose the current step on the same task as the result, without copying paths."""
        if event.run_id == self._ref.run_id and event.event_type is StageEventType.STARTED:
            self._runtime.update_progress(self._ref, self._owner, {"fomod_stage": event.stage.value})

    def allows(self, run_id: str) -> bool:
        if run_id != self._ref.run_id:
            raise ValueError("FOMOD RunSpec does not match the scheduled TaskRuntime run")
        snapshot = self._runtime.get(self._ref, self._owner)
        return snapshot.state is JobState.RUNNING


class TaskRuntimeCommitGuard:
    """Issue and consume the runtime's one-shot permit around publication."""

    def __init__(self, runtime: TaskRuntime, ref: JobRef, owner: OwnerRef) -> None:
        self._runtime = runtime
        self._ref = ref
        self._owner = owner

    def commit(self, run_id: str, mutation: Callable[[], None]) -> bool:
        if run_id != self._ref.run_id:
            raise ValueError("FOMOD RunSpec does not match the scheduled TaskRuntime run")
        try:
            permit = self._runtime.commit_permit(self._ref, self._owner)
        except TransitionError:
            snapshot = self._runtime.get(self._ref, self._owner)
            if snapshot.state in {JobState.CANCELLING, JobState.CANCELLED}:
                return False
            raise
        result = self._runtime.try_commit(permit, mutation)
        if result.accepted:
            return True
        if result.reason in {"cancelled", "terminal_or_inactive"} and result.snapshot.state in {
            JobState.CANCELLING,
            JobState.CANCELLED,
        }:
            return False
        raise RuntimeError(f"FOMOD_COMMIT_REJECTED:{result.reason}")


class FomodPipelineWorkload:
    """Return reports to projections while leaving terminal state to TaskRuntime."""

    def __init__(
        self,
        spec: FomodRunSpec,
        engine: PipelineEngine,
        *,
        on_report: Callable[[PipelineResult], None] | None = None,
        owned_workspace: str | None = None,
    ) -> None:
        self._spec = spec
        self._engine = engine
        self._on_report = on_report
        self._owned_workspace = owned_workspace
        self._lock = threading.Lock()
        self._last_report: PipelineResult | None = None

    @property
    def last_report(self) -> PipelineResult | None:
        with self._lock:
            return self._last_report

    def __call__(self, cancellation) -> PipelineResult:
        report = None
        try:
            report = self._engine.run(self._spec, cancellation)
        finally:
            if self._owned_workspace is not None:
                report = release_workspace(self._owned_workspace, self._spec, report)
        with self._lock:
            self._last_report = report
        if self._on_report is not None:
            try:
                self._on_report(report)
            except Exception:
                # Report consumers are projections and cannot own job terminal state.
                logger.warning("未能显示 FOMOD 任务结果 %s", report.run_id, exc_info=True)
        TaskCleanupFailed.raise_for_diagnostics(report.diagnostics)
        if report.outcome is OperationOutcome.CANCELLED:
            raise TaskCancelled("FOMOD pipeline cancelled")
        if report.outcome is OperationOutcome.FAILED:
            raise FomodPipelineFailed(report)
        return report


@dataclass(frozen=True, slots=True)
class FomodTaskDraft:
    new_archive: str
    output_archive: str
    target_locale: str
    config_hash: str
    output_format: str = "zip"
    old_archive: str | None = None
    workspace_root: str | None = None
    ai_enabled: bool = True
    overwrite_confirmed: bool = False
    old_original_archive: str | None = None
    options: ReviewOptions = ReviewOptions()


@dataclass(frozen=True, slots=True)
class FomodTaskPreflight:
    draft: FomodTaskDraft
    request_digest: str
    new_archive_hash: str | None
    old_archive_hash: str | None
    target_revision: str
    diagnostics: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    old_original_archive_hash: str | None = None

    @property
    def ready(self) -> bool:
        return not self.diagnostics


class FomodTaskPreflightService:
    """Archive inspection and output checks with no workspace/publication side effect."""

    def __init__(self, archive_policy: ArchivePolicy | None = None) -> None:
        self._archive_policy = archive_policy

    def preflight(self, draft: FomodTaskDraft) -> FomodTaskPreflight:
        diagnostics: list[str] = []
        warnings: list[str] = []
        new_path = Path(draft.new_archive)
        old_path = None if draft.old_archive is None else Path(draft.old_archive)
        if draft.output_format not in {"zip", "7z"}:
            diagnostics.append("FOMOD_OUTPUT_FORMAT_UNSUPPORTED")
        if not draft.target_locale.strip() or not draft.config_hash.strip():
            diagnostics.append("FOMOD_CONFIG_INCOMPLETE")
        new_hash = _preflight_archive(new_path, self._archive_policy, "NEW", diagnostics)
        old_hash = None
        if old_path is not None:
            old_hash = _preflight_archive(old_path, self._archive_policy, "OLD", diagnostics)
        original_hash = None
        if draft.old_original_archive is not None:
            original_hash = _preflight_archive(
                Path(draft.old_original_archive), self._archive_policy, "OLD_ORIGINAL", diagnostics
            )
        target_revision = "not-requested"
        if not draft.options.analyze_only:
            output = Path(draft.output_archive)
            inputs = (draft.new_archive, draft.old_archive, draft.old_original_archive)
            if any(path and output.resolve() == Path(path).resolve() for path in inputs):
                diagnostics.append("FOMOD_OUTPUT_IS_INPUT")
            elif (
                not draft.output_archive.strip()
                or output.is_dir()
                or not output.parent.is_dir()
                or not os.access(output.parent, os.W_OK)
            ):
                diagnostics.append("FOMOD_OUTPUT_UNWRITABLE")
            elif output.exists() and not draft.overwrite_confirmed:
                diagnostics.append("FOMOD_OVERWRITE_CONFIRMATION_REQUIRED")
            elif output.exists():
                warnings.append("将先备份已有文件，再保存汉化包。")
            target_revision = _hash_path(output) if output.is_file() else "missing"
        digest = _fomod_request_digest(draft, new_hash, old_hash, original_hash, target_revision)
        return FomodTaskPreflight(
            draft,
            digest,
            new_hash,
            old_hash,
            target_revision,
            tuple(diagnostics),
            tuple(warnings),
            old_original_archive_hash=original_hash,
        )


FomodEngineFactory = Callable[[FomodRunSpec, TaskRuntimeRunGuard, TaskRuntimeCommitGuard], PipelineEngine]


class FomodTaskEntrypoint:
    """Bind typed FOMOD stages to one TaskRuntime identity and terminal owner."""

    def __init__(self, runtime: TaskRuntime, engine_factory: FomodEngineFactory) -> None:
        self._runtime = runtime
        self._engine_factory = engine_factory
        self._reports: dict[str, PipelineResult] = {}
        self._lock = threading.RLock()

    def submit(
        self,
        preflight: FomodTaskPreflight,
        owner: OwnerRef,
        *,
        on_report: Callable[[PipelineResult], None] | None = None,
        defer_input_check: bool = False,
    ) -> JobRef:
        if not preflight.ready or preflight.new_archive_hash is None:
            raise ValueError("FOMOD task requires a successful current preflight")
        # Desktop submission delegates large input reads to the mandatory DiscoverStage
        # in the worker. Always check the previously authorised output here.
        if self._is_stale(preflight, defer_input_check=defer_input_check):
            raise ValueError("FOMOD preflight became stale before submission")
        deferred = self._runtime.submit(
            JobSpec(
                job_type="operation.fomod",
                input_ref=preflight.draft.new_archive,
                input_fingerprint=preflight.request_digest,
                display_name="预览 FOMOD 翻译" if preflight.draft.options.analyze_only else "翻译 FOMOD 安装包",
                config_digest=preflight.draft.config_hash,
                capabilities=JobCapabilities(supports_cancel=True),
                metadata=() if preflight.draft.options.analyze_only else (("output", preflight.draft.output_archive),),
            ),
            owner,
        )
        ref = deferred.ref
        draft = preflight.draft

        def record_report(report: PipelineResult) -> None:
            with self._lock:
                self._reports[ref.run_id] = report
                while len(self._reports) > 100:
                    self._reports.pop(next(iter(self._reports)))
            self._runtime.update_progress(ref, owner, {"operation_outcome": report.outcome.value})
            if on_report is not None:
                on_report(report)

        def execute(cancellation) -> PipelineResult:
            if cancellation.is_cancelled:
                raise TaskCancelled("FOMOD cancelled before initialization")
            owned_workspace = None
            try:
                workspace = draft.workspace_root
                if workspace is None:
                    owned_workspace = workspace = tempfile.mkdtemp(prefix="tb_fomod_runtime_")
                spec = FomodRunSpec(
                    run_id=ref.run_id,
                    new_archive=draft.new_archive,
                    new_archive_hash=preflight.new_archive_hash,
                    output_archive=draft.output_archive,
                    target_locale=draft.target_locale,
                    config_hash=draft.config_hash,
                    old_archive=draft.old_archive,
                    old_archive_hash=preflight.old_archive_hash,
                    old_original_archive=draft.old_original_archive,
                    old_original_archive_hash=preflight.old_original_archive_hash,
                    options=draft.options,
                    output_format=draft.output_format,
                    workspace_root=workspace,
                    ai_enabled=draft.ai_enabled and not draft.options.analyze_only,
                    expected_output_hash=None
                    if preflight.target_revision in ("missing", "not-requested")
                    else preflight.target_revision,
                    expected_output_missing=preflight.target_revision == "missing",
                )
                run_guard = TaskRuntimeRunGuard(self._runtime, ref, owner)
                commit_guard = TaskRuntimeCommitGuard(self._runtime, ref, owner)
                engine = self._engine_factory(spec, run_guard, commit_guard)
                if cancellation.is_cancelled:
                    raise TaskCancelled("FOMOD cancelled during initialization")
            except BaseException:
                if owned_workspace is not None:
                    try:
                        # Initialization has not started the pipeline. Remove only
                        # our empty root; preserve any unexpected evidence inside it.
                        Path(owned_workspace).rmdir()
                    except OSError as exc:
                        raise TaskCleanupFailed(f"FOMOD initialization workspace retained: {owned_workspace}") from exc
                raise
            return FomodPipelineWorkload(spec, engine, on_report=record_report, owned_workspace=owned_workspace)(
                cancellation
            )

        self._runtime.schedule(ref, owner, execute)
        return ref

    def report(self, ref: JobRef, actor: OwnerRef) -> PipelineResult | None:
        self._runtime.get(ref, actor)
        with self._lock:
            return self._reports.get(ref.run_id)

    @staticmethod
    def _is_stale(preflight: FomodTaskPreflight, *, defer_input_check: bool = False) -> bool:
        if not defer_input_check:
            inputs = (
                (preflight.draft.new_archive, preflight.new_archive_hash),
                (preflight.draft.old_archive, preflight.old_archive_hash),
                (preflight.draft.old_original_archive, preflight.old_original_archive_hash),
            )
            if any(path is not None and digest != _hash_path(Path(path)) for path, digest in inputs):
                return True
        if preflight.draft.options.analyze_only:
            return False
        output = Path(preflight.draft.output_archive)
        current = _hash_path(output) if output.is_file() else "missing"
        return current != preflight.target_revision


def _preflight_archive(
    path: Path,
    policy: ArchivePolicy | None,
    prefix: str,
    diagnostics: list[str],
) -> str | None:
    if not path.is_file() or not os.access(path, os.R_OK):
        diagnostics.append(f"FOMOD_{prefix}_ARCHIVE_UNREADABLE")
        return None
    try:
        manifest = inspect_archive(str(path), policy=policy)
        if not manifest.files:
            diagnostics.append(f"FOMOD_{prefix}_ARCHIVE_EMPTY")
    except (ArchivePolicyError, OSError, ValueError):
        diagnostics.append(f"FOMOD_{prefix}_ARCHIVE_POLICY_REJECTED")
    return _hash_path(path)


def _fomod_request_digest(
    draft: FomodTaskDraft,
    new_hash: str | None,
    old_hash: str | None,
    original_hash: str | None,
    target_revision: str,
) -> str:
    material = "\0".join((
        str(Path(draft.new_archive).resolve(strict=False)),
        new_hash or "invalid",
        str(Path(draft.old_archive).resolve(strict=False)) if draft.old_archive else "",
        old_hash or "",
        str(Path(draft.old_original_archive).resolve(strict=False)) if draft.old_original_archive else "",
        original_hash or "",
        str(Path(draft.output_archive).resolve(strict=False)) if not draft.options.analyze_only else "",
        target_revision,
        draft.target_locale,
        draft.config_hash,
        draft.output_format,
        str(draft.ai_enabled),
        str(draft.overwrite_confirmed),
        json.dumps(asdict(draft.options), sort_keys=True, default=str),
    ))
    return hashlib.sha256(material.encode()).hexdigest()


def _hash_path(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
