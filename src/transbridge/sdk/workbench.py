# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""View operations with an explicit expected revision for each user-visible change."""

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import batched, chain, islice
from typing import Literal

from .operations import Operation, command
from .protocol import MAX_PAGE_SIZE
from .session import Session, new_operation_id
from .values import as_list, iter_values


@dataclass(frozen=True, slots=True)
class Workbench:
    _session: Session

    def filter(
        self,
        *,
        expected_view: int,
        clear: bool = False,
        search_field: str | None = None,
        search_query: str | None = None,
        stages: Iterable[int] | None = None,
        categories: Iterable[str] | None = None,
        labels: Iterable[str] | None = None,
        operation_id: str | None = None,
    ) -> Operation:
        params = {"expected_view": expected_view, "clear": clear}
        if search_field is not None:
            params["search_field"] = search_field
        if search_query is not None:
            params["search_query"] = search_query
        for key, values in (("stages", stages), ("categories", categories), ("labels", labels)):
            if values is not None:
                params[key] = as_list(values)
        return command(self._session, "workbench.filter", params, operation_id)

    def select(
        self,
        refs: Iterable[str],
        *,
        expected_view: int,
        mode: Literal["replace", "add", "remove"] = "replace",
        operation_id: str | None = None,
    ) -> Operation:
        params = {"refs": as_list(refs), "expected_view": expected_view, "mode": mode}
        return command(self._session, "workbench.select", params, operation_id)

    def focus(
        self, ref: str, *, expected_view: int, select: bool = False, operation_id: str | None = None
    ) -> Operation:
        params = {"ref": ref, "expected_view": expected_view, "select": select}
        return command(self._session, "workbench.focus", params, operation_id)

    def show_results(
        self,
        refs: Iterable[str],
        *,
        title: str,
        expected_view: int,
        select: Literal["all"] = "all",
        focus: Literal["first"] = "first",
        operation_id: str | None = None,
    ) -> Operation:
        """Stage large sets without publishing anything until every part is received."""
        identifier = new_operation_id() if operation_id is None else operation_id
        params = {"title": title, "expected_view": expected_view, "select": select, "focus": focus}
        values = iter_values(refs)
        first = list(islice(values, MAX_PAGE_SIZE + 1))
        if len(first) <= MAX_PAGE_SIZE:
            params["refs"] = first
        else:
            parts = 0
            for index, chunk in enumerate(batched(chain(first, values), MAX_PAGE_SIZE)):
                self._session.call(
                    "workbench.stage_results",
                    {"batch_id": identifier, "index": index, "refs": list(chunk)},
                    operation_id=new_operation_id(),
                )
                parts += 1
            params.update(batch_id=identifier, parts=parts)
        return command(self._session, "workbench.show_results", params, identifier)

    def restore_view(self, *, expected_view: int, operation_id: str | None = None) -> Operation:
        return command(self._session, "workbench.restore_view", {"expected_view": expected_view}, operation_id)
