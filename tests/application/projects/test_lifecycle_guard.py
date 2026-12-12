"""A lifecycle guard may authorize publication only on the command's thread."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from threading import Event, get_ident

import pytest

from tests.application.projects.test_lifecycle import _active, _context, _harness, _refs
from transbridge.application.projects.models import LifecycleSave
from transbridge.persistence.v2.variant import VariantAggregate


@pytest.mark.parametrize("operation", ["content", "reconcile"])
def test_worker_cannot_finish_a_publication_after_the_command_denies_it(operation: str) -> None:
    active = _active(*_refs("project", "variant"))
    events = []
    service = _harness(active, {}, event=events.append).service
    candidate = replace(active.variant.snapshot(), revision=1)
    worker_ready = Event()
    command_returned = Event()
    side_effects = []
    worker: Future[None] | None = None

    def before_publish():
        side_effects.append(operation)
        worker_ready.set()
        assert command_returned.wait(timeout=5)

    def guard(publish):
        nonlocal worker
        worker = pool.submit(publish)
        # A rejected callback returns immediately. A faulty one stops at the side effect.
        worker.add_done_callback(lambda _: worker_ready.set())
        assert worker_ready.wait(timeout=5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            if operation == "content":
                result = service.commit_active_content(
                    active.project,
                    candidate,
                    _context(),
                    expected_project_revision=0,
                    expected_variant_revision=0,
                    before_publish=before_publish,
                    commit_mutation=guard,
                )
            else:
                save = LifecycleSave.capture(replace(active, variant=VariantAggregate(candidate)))
                result = service.reconcile_variant_save(
                    save, 0, (), _context(), verify=before_publish, commit_mutation=guard
                )
        finally:
            command_returned.set()
        assert worker is not None
        worker.result(timeout=5)

    assert not result.is_success
    assert result.diagnostics[0].code == "ACTIVE_CONTENT_NOT_AUTHORIZED"
    assert service.active is active
    assert service.active.variant.revision == service.generation == 0
    assert events == []
    assert side_effects == []


def test_worker_attempt_leaves_the_guard_available_for_one_synchronous_publication() -> None:
    active = _active(*_refs("project", "variant"))
    events = []
    service = _harness(active, {}, event=events.append).service
    published_by = []

    def guard(publish):
        pool.submit(publish).result(timeout=5)
        publish()
        publish()

    with ThreadPoolExecutor(max_workers=1) as pool:
        result = service.commit_active_content(
            active.project,
            replace(active.variant.snapshot(), revision=1),
            _context(),
            expected_project_revision=0,
            expected_variant_revision=0,
            before_publish=lambda: published_by.append(get_ident()),
            commit_mutation=guard,
        )

    assert result.is_success
    assert published_by == [get_ident()]
    assert service.active.variant.revision == service.generation == 1
    assert [event.name for event in events] == ["active-project-content-updated"]
