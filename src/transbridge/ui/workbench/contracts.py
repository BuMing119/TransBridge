# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public, narrow ports exposed by Workbench facades."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from transbridge.converter.translation_entry import TranslationEntry

if TYPE_CHECKING:
    from .filters_view import FiltersView
    from .inline_edit import InlineEditController
    from .project_paging import WorkbenchProjectPaging
    from .row_selection import WorkbenchRowSelection
    from .translation_table import TranslationTable


@dataclass(frozen=True, slots=True)
class WorkbenchSurface:
    """Existing per-window view ports, with no access to the shell or assistant."""

    table: TranslationTable
    paging: WorkbenchProjectPaging
    row_selection: WorkbenchRowSelection
    inline_edits: InlineEditController
    filters_view: FiltersView


class WorkbenchSelectionPort(Protocol):
    def selected_entry_ids(self) -> tuple[str, ...]: ...

    def filtered_entries(self) -> tuple[TranslationEntry, ...]: ...

    def locate_entry(self, entry_id: str) -> None: ...

    def selected_row_entry_ids(self) -> tuple[str, ...]: ...


class WorkbenchIntentPort(Protocol):
    """Presentation surface that emits catalog-compatible intent IDs."""

    intent_requested: object
