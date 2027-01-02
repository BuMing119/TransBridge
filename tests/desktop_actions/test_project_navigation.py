"""Discover project navigation via the same action catalog as a workbench script."""

from types import SimpleNamespace

import pytest

from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.projects.recent_catalog import ProjectCatalogEntry, ProjectCatalogSnapshot
from transbridge.desktop_actions import catalog


def test_unbound_window_reports_no_active_project_even_if_catalog_has_a_preference():
    preferred = ProjectCatalogEntry("first", "Same", "private/first", True, True)
    other = ProjectCatalogEntry("second", "Same", "private/second", False, True)
    ctx = SimpleNamespace(
        project_catalog=SimpleNamespace(list_projects=lambda: ProjectCatalogSnapshot((preferred, other))),
        active_project_id=None,
        project_name=None,
        active_variant_id=None,
        active_variant=None,
        active_slot=None,
        slots={},
        filter_state={},
        config=SimpleNamespace(credential_configured=False),
        dirty=False,
    )
    run = SimpleNamespace(ui=lambda callback: callback(ctx), check=lambda: None)
    state = catalog.execute(run, "project.state", {}).data
    assert state["project_id"] is state["variant_id"] is state["file"] is None
    assert not state["has_active_collection"] and not state["dirty"]
    directory = catalog.execute(run, "project.list", {}).data
    assert directory["projects"] == [
        {"project_id": "first", "name": "Same", "is_active": False},
        {"project_id": "second", "name": "Same", "is_active": False},
    ]


def test_variants_paginate_live_window_ids_and_omit_private_metadata():
    ctx = SimpleNamespace(
        project_variants=(
            {"id": "a", "name": "Default", "active": True, "private": "omit"},
            {"id": "b", "name": "Review", "active": False},
        ),
        active_variant_id="b",
    )
    run = SimpleNamespace(ui=lambda callback: callback(ctx))
    assert not catalog.describe()["project.variants"]["write"]
    page = catalog.execute(run, "project.variants", {"limit": 1}).data
    assert page == {
        "variants": [{"variant_id": "a", "name": "Default", "is_active": False}],
        "total": 2,
        "next_offset": 1,
    }
    last = catalog.execute(run, "project.variants", {"offset": page["next_offset"]}).data
    assert last == {
        "variants": [{"variant_id": "b", "name": "Review", "is_active": True}],
        "total": 2,
        "next_offset": None,
    }
    ctx.project_variants = ()
    assert catalog.execute(run, "project.variants", {}).data == {"variants": [], "total": 0, "next_offset": None}


def test_navigation_advertises_safe_defaults_and_keeps_source_switch_distinct():
    assert catalog.NAVIGATION_ACTIONS == {
        "project.create",
        "project.open",
        "project.create_variant",
        "project.switch_variant",
    }
    actions = catalog.describe()
    assert actions["project.create"]["parameters"]["properties"]["variant_name"]["default"] == "默认"
    assert actions["project.create_variant"]["parameters"]["properties"]["copy_active"]["default"] is False
    for action in catalog.NAVIGATION_ACTIONS:
        spec = actions[action]
        assert spec["write"] and "expected_target=app.context.snapshot().target_id" in spec["description"]
        assert spec["parameters"]["properties"]["save_current"] == {"type": "boolean", "default": False}
        assert "expected_target" not in spec["parameters"]["properties"]
    run = SimpleNamespace(switch=lambda key: {"key": key})
    assert catalog.execute(run, "project.switch", {"key": "file"}).data == {"key": "file"}


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("project.create", {"name": "Demo", "variant_name": "Initial"}),
        ("project.open", {"project_id": "p"}),
        ("project.create_variant", {"name": "Review", "copy_active": True}),
        ("project.switch_variant", {"variant_id": "v"}),
    ],
)
def test_navigation_delivers_only_explicit_options_and_propagates_dirty_refusal(action, params):
    def navigate(operation, options):
        assert operation == action
        if not options.get("save_current"):
            raise TaskError("DIRTY", "Save required")
        return {"operation": operation, "accepted": options}

    run = SimpleNamespace(navigate=navigate)
    catalog.validate(action, params)
    with pytest.raises(TaskError, match="Save required"):
        catalog.execute(run, action, params)
    save = {**params, "save_current": True}
    catalog.validate(action, save)
    assert catalog.execute(run, action, save).data == {"operation": action, "accepted": save}
    for invalid in ({}, {**params, "save_current": 1}, {**params, "expected_target": "stale"}):
        with pytest.raises(TaskError) as error:
            catalog.validate(action, invalid)
        assert error.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("project.create", {"name": "   "}),
        ("project.create", {"name": "Demo", "variant_name": ""}),
        ("project.open", {"name": "Same"}),
        ("project.create_variant", {"name": "Review", "copy_active": "false"}),
        ("project.switch_variant", {"variant_id": None}),
        ("project.variants", {"limit": 201}),
    ],
)
def test_navigation_rejects_ambiguous_or_malformed_arguments(action, params):
    with pytest.raises(TaskError) as error:
        catalog.validate(action, params)
    assert error.value.code == "INVALID_ARGUMENT"
