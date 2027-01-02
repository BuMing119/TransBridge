from __future__ import annotations

from copy import deepcopy

import pytest

from transbridge.persistence.v2 import ProjectId, ProjectRef, VariantId, VariantRef
from transbridge.persistence.v2.migration import migrate_v3_to_v4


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
