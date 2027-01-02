"""Verify exact scope and pending edits at the dictionary publication boundary."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from tests.ui.fixtures.current_editing import current_project_factory as project_fixture
from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.projects.dictionary_apply import dictionary_library
from transbridge.desktop_actions.dictionary import execute
from transbridge.desktop_actions.execution.types import ExecutionContext

current_project = project_fixture


@pytest.fixture
def dictionary_run(current_project, tmp_path):
    entries = [make_entry(str(i), f"Line {i}") for i in range(3)]
    entries[0] = replace(entries[0], stage=1, translation="Manual")
    project = current_project(entries, esp_path="fixture.esp")
    ctx = project.context
    ctx.dictionary_base_dir = tmp_path / "dictionary"
    library = dictionary_library(ctx)
    library.save((replace(row, stage=1, translation="Match") for row in entries), "fixture", main="Main")
    library.select_main("Main")
    request = RequestContext("workbench", run_id="run", session_id="test")
    run = SimpleNamespace(
        execution=lambda: ExecutionContext(ctx, request_context=request),
        keys=tuple(entry.identity for entry in entries),
        check=lambda: None,
        progress=lambda _: None,
        require_editable=lambda _: None,
    )
    return run, project, library


@pytest.mark.parametrize("action", ["dictionary.apply", "dictionary.save"])
def test_missing_key_rejects_all_dictionary_rows(dictionary_run, action):
    run, project, library = dictionary_run
    run.keys += (make_entry("removed", "Missing").identity,)
    before = project.aggregate.snapshot()
    with pytest.raises(TaskError, match="部分词条已不可用"):
        execute(run, action, {"scope": "launch"})
    assert project.aggregate.snapshot() == before
    assert not list(library.library_entries(library_name=""))


def test_recheck_only_rows_that_would_be_edited_and_refuse_the_whole_patch(dictionary_run):
    run, project, _ = dictionary_run
    before = project.aggregate.snapshot()

    def editing(keys):
        assert set(keys) == set(run.keys[1:])
        raise TaskError("EDITING", "Draft open")

    run.require_editable = editing
    with pytest.raises(TaskError, match="Draft open"):
        execute(run, "dictionary.apply", {"scope": "selection"})
    assert project.aggregate.snapshot() == before


def test_default_source_uses_workbench_matching_and_personal_library_stage_rules(dictionary_run):
    run, project, library = dictionary_run
    run.keys = None
    library.select_main("")
    library.save((make_entry("other", "Line 1", "Fallback", 3),), "other", main="Text", activate_main=True)
    applied = execute(run, "dictionary.apply", {}).data
    assert (applied["applied"], applied["text_hits"], applied["misses"]) == (1, 1, 1)
    assert [(row.translation, row.stage) for row in project.context.collection] == [
        ("Manual", 1),
        ("Fallback", 2),
        ("", 0),
    ]
    assert execute(run, "dictionary.save", {}).data["saved"] == 1
    assert list(library.library_entries(library_name="")) == [("Line 0", "Manual", "", "fixture")]


def test_invalidated_launch_before_sqlite_commit_does_not_publish(dictionary_run, monkeypatch):
    run, _, library = dictionary_run
    save = type(library).save
    active = True

    def check():
        if not active:
            raise TaskError("BINDING_EXPIRED", "Closed")

    def intercept(db, entries, mod_id, *, commit, **options):
        def guarded(publish):
            def expired():
                nonlocal active
                active = False
                publish()

            commit(expired)

        return save(db, entries, mod_id, commit=guarded, **options)

    run.check = check
    monkeypatch.setattr(type(library), "save", intercept)
    with pytest.raises(TaskError, match="Closed"):
        execute(run, "dictionary.save", {"scope": "selection"})
    assert not list(library.library_entries(library_name=""))
