from __future__ import annotations

from copy import deepcopy

import pytest

from transbridge.persistence.v2 import (
    ProjectId,
    ProjectRef,
    SchemaValidationError,
    SessionId,
    SessionRef,
    VariantId,
    VariantRef,
)
from transbridge.persistence.v2.migration import (
    migrate_to_current,
    migrate_v1,
    migrate_v2_to_v3,
    migrate_v3_to_v4,
    migrate_v4_to_v5,
)


@pytest.mark.parametrize(
    "version, migrate", [(1, migrate_v1), (2, migrate_v2_to_v3), (3, migrate_v3_to_v4), (4, migrate_v4_to_v5)]
)
def test_session_has_no_migration_path(version, migrate):
    ref = SessionRef(SessionId("s"))
    original = {"schema_version": version, "entity_type": "session", "id": "s", "revision": 0, "data": {}}
    for operation in (migrate, migrate_to_current):
        with pytest.raises(SchemaValidationError, match="cannot be migrated"):
            operation(original, ref)
        assert original["schema_version"] == version


@pytest.mark.parametrize(
    "ref", [ProjectRef(ProjectId("project-a")), VariantRef(VariantId("variant-a"), ProjectId("project-a"))]
)
def test_three_to_four_changes_only_envelope_for_project_and_variant(ref) -> None:
    document = {
        "schema_version": 3,
        "entity_type": ref.kind.value,
        "id": ref.identity.value,
        "revision": 8,
        "data": {"existing": {"nested": [1, "unchanged"]}},
    }
    original = deepcopy(document)
    draft = migrate_v3_to_v4(document, ref)
    assert draft.document == {**original, "schema_version": 4}
    assert document == original
