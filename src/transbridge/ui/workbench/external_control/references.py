# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture reference dependencies on Qt without loading rows or opening terminology stores."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PureWindowsPath

from transbridge.application.io import FormatId, SourceNamespace
from transbridge.application.terminology.effective import EffectiveTerminologySnapshot, TerminologyLookupContext
from transbridge.application.translation.terminology_run_snapshot import TerminologyRunSnapshotError
from transbridge.application.workbench_api.queries import EntryReader
from transbridge.application.workbench_api.references import References
from transbridge.sdk.protocol import WorkbenchError


@dataclass(frozen=True, slots=True)
class _EffectiveSource:
    """Only the project's effective line. No legacy dictionary, sync/account or assistant dependencies."""

    create_adapter: Callable

    def snapshot(self, local_project_id, local_variant_id, version_id=None) -> EffectiveTerminologySnapshot:
        context = TerminologyLookupContext(local_project_id, local_variant_id, version_id=version_id)
        try:
            adapter = self.create_adapter(local_project_id, local_variant_id)
            return adapter.effective_snapshot(context)
        except Exception as exc:
            raise TerminologyRunSnapshotError("无法核对当前版本的术语方案。") from exc


def freeze_references(ctx, reader: EntryReader, *, check: Callable[[], None]) -> References:
    identity = ctx.active_version_identity
    slot = ctx.active_slot
    if not identity or not slot or not slot.source_namespace:
        raise WorkbenchError("BINDING_EXPIRED", "请在当前工程重新打开 Codex。")

    registration = next((row for row in ctx.project_sources if row.get("source_id") == slot.source_id), {})
    plugin_id = registration.get("plugin_scope")
    if not plugin_id and slot.format_id == FormatId.PLUGIN_SSE:
        name = slot.reference_path or registration.get("location") or slot.label
        plugin_id = PureWindowsPath(name).name or None

    factory = ctx.effective_terminology_factory
    return References(
        identity=identity,
        namespace=SourceNamespace(slot.source_namespace),
        plugin_id=plugin_id,
        terms=None if factory is None else _EffectiveSource(getattr(factory, "effective_adapter", factory)),
        reader=reader,
        check=check,
    )
