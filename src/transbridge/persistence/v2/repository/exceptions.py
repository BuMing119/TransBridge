# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Persisted version and content conflicts raised by V2 repositories."""

from __future__ import annotations

from ..models import PersistenceV2Error


class ProjectRevisionConflict(PersistenceV2Error):
    def __init__(
        self,
        expected_revision: int,
        actual_revision: int | None,
        *,
        expected_source_hash: str | None = None,
        actual_source_hash: str | None = None,
    ) -> None:
        super().__init__("persisted Project revision or content changed before conditional save")
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        self.expected_source_hash = expected_source_hash
        self.actual_source_hash = actual_source_hash


class RecordContentConflict(PersistenceV2Error):
    def __init__(
        self,
        expected_revision: int,
        expected_source_hash: str,
        actual_revision: int | None,
        actual_source_hash: str | None,
    ) -> None:
        super().__init__("persisted record content changed before exact restore")
        self.expected_revision = expected_revision
        self.expected_source_hash = expected_source_hash
        self.actual_revision = actual_revision
        self.actual_source_hash = actual_source_hash


class VariantRevisionConflict(PersistenceV2Error):
    def __init__(
        self,
        expected_revision: int,
        actual_revision: int | None,
        *,
        expected_source_hash: str | None = None,
        actual_source_hash: str | None = None,
    ) -> None:
        super().__init__("persisted Variant revision or content changed before conditional save")
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        self.expected_source_hash = expected_source_hash
        self.actual_source_hash = actual_source_hash
