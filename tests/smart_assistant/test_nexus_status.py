"""Assistant access to the active project's saved Nexus observations."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from transbridge.application.nexus.checks import CheckResult, CheckRow
from transbridge.application.nexus.contracts import FileVersion, NexusAccount
from transbridge.application.nexus.observations import ChainKey, Observation
from transbridge.application.nexus.progress import TrackedProject
from transbridge.application.projects.nexus_binding import NexusProjectBinding, NexusTarget, NexusTrack
from transbridge.application.tools.nexus_status import NexusStatusQuery, StatusGrant
from transbridge.bootstrap.nexus_queries import build_nexus_status
from transbridge.persistence.nexus import ReleaseStore
from transbridge.persistence.nexus.check_cache import CheckCache
from transbridge.smart_assistant.mcp.adapter import MCPAdapter
from transbridge.smart_assistant.native_tools import build_native_tool_definitions
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools import ExecutionContext, execute_with_guardrails, register_all

TRACK = NexusTrack(11, "mod", "main", ("s",))
TARGET = NexusTarget(22, "translation", "zh", 123, ("s",))
LINK = "https://example.invalid/?key=private&expires=123"
ROW = CheckRow(
    "project",
    "private name",
    "variant",
    ("s",),
    ("private.esp",),
    TRACK,
    TARGET,
    FileVersion("main", "v2", "1.7.4", name=LINK),
    "1.7.3",
    "1.7.3-r2",
    34.0,
    "有更新",
    "已发布",
    LINK,
    "",
    cached=True,
)


@pytest.fixture
def spec():
    register_all()
    return ToolRegistry.get("get_nexus_status")


def _app(query):
    return SimpleNamespace(
        active_version_identity=("project", "variant"),
        nexus_binding=NexusProjectBinding((TRACK,), (TARGET,)),
        project_revision=3,
        variant_revision=5,
        nexus_status=query,
    )


def test_cached_status_is_read_only_and_cannot_be_used_by_mcp(spec):
    assert spec in ToolRegistry.list_namespace("nexus")
    assert spec.permission == "read" and spec.desktop_only
    assert spec.parameters["additionalProperties"] is False
    assert spec.name in {tool.name for tool in build_native_tool_definitions(["nexus"])}
    adapter = MCPAdapter(ctx=_app(None))
    assert spec.name not in {tool["name"] for tool in adapter.list_tools()}
    assert adapter.call_tool(spec.name, {})["isError"]


def test_status_is_scoped_and_excludes_private_data(spec):
    rows = (
        ROW,
        replace(ROW, project_id="other-project"),
        replace(ROW, variant_id="other-version"),
        replace(ROW, target=replace(TARGET, account_id=222)),
        replace(ROW, target=replace(TARGET, file_id="old-target")),
        replace(ROW, track=replace(TRACK, file_id="old-original")),
    )
    query = NexusStatusQuery(lambda: StatusGrant(123, 7), lambda *_: CheckResult(rows))
    result = execute_with_guardrails(spec, {}, ExecutionContext(_app(query)))
    assert result.success, result.message
    assert result.data == {
        "cached": True,
        "details": [
            {
                "checked_at": 34.0,
                "check_failed": False,
                "original": {"page": 11, "file": "main", "latest": "1.7.4", "adapted": "1.7.3", "status": "有更新"},
                "translation": {
                    "page": 22,
                    "file": "zh",
                    "scheme": None,
                    "published": "1.7.3-r2",
                    "status": "已发布",
                },
            }
        ],
    }
    assert "private" not in result.to_observation(spec.name)


def test_unexpected_arguments_unbound_project_and_revoked_account_cannot_read(spec):
    def forbidden(*_):
        pytest.fail("No cache access outside the active grant")

    app = _app(NexusStatusQuery(forbidden, forbidden))
    ctx = ExecutionContext(app)
    for args in ({"project_id": "other"}, {"action": "publish"}, {"refresh": True}):
        assert not spec.execute(args, ctx).success
        assert not execute_with_guardrails(spec, args, ctx).success
    app.active_version_identity = ("other", "variant")
    assert not spec.execute({}, ctx).success
    app.nexus_binding = None
    assert not spec.execute({}, ExecutionContext(app)).success
    app = _app(NexusStatusQuery(lambda: None, forbidden))
    assert not spec.execute({}, ExecutionContext(app)).success


@pytest.mark.parametrize("change", ["revoked", "reconnected", "revision", "project", "mapping"])
def test_stale_results_are_discarded(spec, change):
    grant = StatusGrant(123, 4)

    def read(account_id, project_id):
        nonlocal grant
        assert (account_id, project_id) == (123, "project")
        if change == "revoked":
            grant = None
        elif change == "reconnected":
            grant = StatusGrant(123, 5)
        elif change == "revision":
            app.project_revision += 1
        elif change == "project":
            app.active_version_identity = ("copy", "variant")
        elif change == "mapping":
            app.nexus_binding = NexusProjectBinding()
        return CheckResult((ROW,))

    app = _app(NexusStatusQuery(lambda: grant, read))
    result = spec.execute({}, ExecutionContext(app))
    assert not result.success and result.data is None


def test_untrusted_errors_and_versions_do_not_reach_assistant_or_logs(spec, caplog):
    def fail(*_):
        raise OSError(LINK)

    grant = StatusGrant(123, 4)
    result = spec.execute({}, ExecutionContext(_app(NexusStatusQuery(lambda: grant, fail))))
    assert not result.success and "private" not in result.message + caplog.text
    row = replace(ROW, error=LINK, latest=replace(ROW.latest, version=LINK))
    query = NexusStatusQuery(lambda: grant, lambda *_: CheckResult((row,)))
    result = spec.execute({}, ExecutionContext(_app(query)))
    assert result.success and result.data["details"][0]["check_failed"]
    assert "private" not in str(result.data)


def test_composed_tool_reads_only_connected_accounts_cache_without_network_or_mutation(spec, tmp_path, monkeypatch):
    cache = CheckCache(tmp_path / "checks.sqlite")
    journal = ReleaseStore(tmp_path / "releases.sqlite")
    monkeypatch.setattr("transbridge.persistence.nexus.check_cache.CheckCache", lambda: cache)
    monkeypatch.setattr("transbridge.persistence.nexus.ReleaseStore", lambda: journal)
    for account_id, version in ((123, "1.7.4"), (222, "9.0")):
        cache.put(
            ChainKey(account_id, 11, "mod", "main"),
            Observation((FileVersion("main", "v", version),), 300.0),
            started_at=200.0,
        )
    original_cache = cache.path.read_bytes()
    project = TrackedProject(
        "project", "private name", 3, "variant", NexusProjectBinding((TRACK,), (TARGET,)), (("s", "private.esp"),)
    )
    config = SimpleNamespace(generation=7, authorized_account=lambda _: NexusAccount(123, "private name"))
    projects = SimpleNamespace(nexus_project=lambda key: project if key == "project" else None)
    app = _app(build_nexus_status(config, projects))
    result = spec.execute({}, ExecutionContext(app))
    assert result.success, result.message
    assert result.data["details"][0]["original"]["latest"] == "1.7.4"
    assert cache.path.read_bytes() == original_cache and not journal.path.exists()
    config.authorized_account = lambda _: None
    assert not spec.execute({}, ExecutionContext(app)).success
