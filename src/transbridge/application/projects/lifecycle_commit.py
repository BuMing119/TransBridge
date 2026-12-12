# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Commit a lifecycle change through its guard or transaction and report projection failures."""

from collections.abc import Callable
import logging
from threading import get_ident

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, DomainError, ErrorCategory

from .models import LifecycleEvent
from .ports import LifecycleUnitOfWorkFactoryPort, LifecycleUnitOfWorkPort


def publish_guarded(
    publish: Callable[[], None],
    guard: Callable[[Callable[[], None]], None] | None,
    *,
    denied_message: str = "本次合入未获执行，成果已保留。",
) -> None:
    """Allow one synchronous publication on the thread holding the lifecycle lock."""
    if guard is None:
        publish()
        return
    owner_thread = get_ident()
    available = True
    published = False

    def publish_once() -> None:
        nonlocal available, published
        if get_ident() == owner_thread and available:
            available = False
            publish()
            published = True

    try:
        guard(publish_once)
    finally:
        available = False
    if not published:
        raise DomainError(ErrorCategory.PERMISSION, "ACTIVE_CONTENT_NOT_AUTHORIZED", denied_message)


def commit_lifecycle_change(
    factory: LifecycleUnitOfWorkFactoryPort,
    stage: Callable[[LifecycleUnitOfWorkPort], None],
) -> tuple[Diagnostic, ...]:
    """Stage a single lifecycle command, preserving the original failure if cleanup fails."""
    transaction = factory.begin()
    try:
        stage(transaction)
        return transaction.commit() or ()
    except Exception:
        try:
            transaction.rollback()
        except Exception:
            logging.getLogger(__name__).exception("Failed to roll back a lifecycle transaction")
        raise


def notify_committed_projection(
    publisher: Callable[[LifecycleEvent], None] | None, event: LifecycleEvent, failure_message: str
) -> tuple[Diagnostic, ...]:
    if publisher is not None:
        try:
            publisher(event)
        except Exception:  # noqa: BLE001 - a projection cannot roll back a committed domain mutation
            return (Diagnostic("PROJECTION_EVENT_FAILED", failure_message, DiagnosticSeverity.WARNING),)
    return ()
