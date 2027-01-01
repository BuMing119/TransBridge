from types import SimpleNamespace

import pytest

from transbridge.application import projects
from transbridge.application.contracts import RequestContext
from transbridge.application.terminology.effective import EffectiveSnapshotStatus
from transbridge.application.terminology_sync.models import TerminologySyncLineState, TerminologySyncMode
from transbridge.application.terminology_sync.preflight import MappingStatus
from transbridge.application.terminology_sync.use_case import TerminologySyncPlanStaleError
from transbridge.bootstrap import terminology_sync_inputs as inputs

CONTEXT = RequestContext("owner", project_id="project", variant_id="version")
MODE = TerminologySyncMode.BACKUP


@pytest.fixture
def wired(monkeypatch):
    account = SimpleNamespace(base_url="https://paratranz.cn/api", user_id=7, credential_configured=True)
    binding = SimpleNamespace(endpoint=account.base_url, account_user_id=7, project_id=22)
    active = SimpleNamespace(
        project_ref=SimpleNamespace(identity=SimpleNamespace(value="project")),
        formal_variant_ref=SimpleNamespace(identity=SimpleNamespace(value="version")),
        project=binding,
    )
    local = SimpleNamespace(status=EffectiveSnapshotStatus.READY, version_id="published", content_digest="version-data")
    writes = []
    storage = SimpleNamespace(
        resolve_line=lambda *_: TerminologySyncLineState(None, None, None, True),
        activate_line=lambda *_: writes.append("activated"),
    )
    repository = SimpleNamespace(sync_state=storage, snapshot=lambda *_: local)
    monkeypatch.setattr(projects, "project_paratranz_binding", lambda project: project)
    monkeypatch.setattr(inputs, "SqliteEffectiveTerminologySnapshotPort", lambda repository: repository)
    monkeypatch.setattr(inputs.ParatranzConfig, "create_or_load", lambda: account)
    adapter = inputs.ProductionSyncContext(
        lambda _: repository, SimpleNamespace(active=active), config=account, clock=None
    )
    return SimpleNamespace(
        adapter=adapter, active=active, local=local, account=account, binding=binding, writes=writes, storage=storage
    )


def test_missing_source_unavailable_storage_and_missing_permission_cannot_offer_association(wired):
    def blocked(status, hint):
        check = wired.adapter.preflight(CONTEXT, MODE)
        assert check.mapping_status == status
        assert not check.can_activate and not check.available
        assert hint in check.diagnostics[0]

    wired.local.status = EffectiveSnapshotStatus.NO_PROJECT_VERSION
    blocked(MappingStatus.NO_VERSION, "发布")
    wired.local.status = EffectiveSnapshotStatus.UNAVAILABLE
    blocked(MappingStatus.STORAGE_UNAVAILABLE, "写入权限")
    wired.local.status = EffectiveSnapshotStatus.READY
    wired.account.credential_configured = False
    blocked(MappingStatus.NO_CREDENTIALS, "ParaTranz")
    wired.account.credential_configured = True
    wired.account.user_id = 9
    blocked(MappingStatus.ACCOUNT_CHANGED, "账号")
    wired.active.project = None
    blocked(MappingStatus.NO_TARGET, "关联")
    wired.active.formal_variant_ref.identity.value = "other"
    blocked(MappingStatus.NO_VARIANT, "翻译版本")
    assert not wired.writes


def test_changed_binding_between_review_and_local_storage_cannot_be_activated(wired):
    expected = wired.adapter.preflight(CONTEXT, MODE)
    assert expected.mapping_status == MappingStatus.UNMAPPED and expected.can_activate
    wired.binding.project_id += 1
    with pytest.raises(TerminologySyncPlanStaleError):
        wired.adapter.activate_mapping(CONTEXT, MODE, expected=expected)
    assert not wired.writes


def test_another_version_requires_replacement_even_when_the_selected_mode_differs(wired):
    line = SimpleNamespace(line_id="previous", variant_id="previous-version")
    profile = SimpleNamespace(line_id=line.line_id, mode=TerminologySyncMode.BIDIRECTIONAL)
    wired.storage.resolve_line = lambda *_: TerminologySyncLineState(
        line, profile, None, False, "variant_mapping_conflict"
    )
    check = wired.adapter.preflight(CONTEXT, MODE)
    assert check.requires_replacement
    assert "其他翻译版本" in check.diagnostics[0]
    with pytest.raises(PermissionError):
        wired.adapter.activate_mapping(CONTEXT, MODE, expected=check)
    assert not wired.writes
