import pytest

from tests.integration.bootstrap.test_project_storage_profile_package import _runtime
from transbridge.application.contracts import RequestContext
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.application.terminology_profiles import ProfileTermMapping, TerminologyProfileContent


def test_unbound_project_checks_pinned_and_alternate_profiles_without_changing_the_selection(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        context = RequestContext("gui", run_id="nexus-profile")
        catalog = runtime.use_cases.resolve("project_catalog")
        commands = runtime.use_cases.resolve("gui_project_commands")
        created = commands.create_project(ProjectProvisioningRequest("未绑定方案"), context)
        assert created.is_success, created.diagnostics
        project_id = created.value["project_id"]
        initial = catalog.projects.store_for(runtime.use_cases.resolve("project_lifecycle").active.project_ref.identity)
        assert catalog.nexus_project(project_id) is None
        assert catalog.nexus_scheme_revision(project_id, initial.summary().active_variant.value) == ""
        profiles = runtime.use_cases.resolve("terminology_profile_service_factory").profile_service_for(project_id)
        content = TerminologyProfileContent((ProfileTermMapping("Sword", "剑"),))
        first = profiles.create_with_content(project_id, "第一方案", content)
        pinned = profiles.publish(first.profile_id, expected_draft_revision=0)
        saved = commands.save_profile_variant("译稿", context, target_profile=pinned, source_profile=None)
        assert saved.is_success, saved.diagnostics
        variant_id = saved.value["id"]
        changed = TerminologyProfileContent((ProfileTermMapping("Sword", "长剑"),))
        draft = profiles.save_draft(first.profile_id, changed, expected_revision=0)
        latest = profiles.publish(first.profile_id, expected_draft_revision=draft.draft_revision)
        second = profiles.create_with_content(project_id, "第二方案", changed)
        alternate = profiles.publish(second.profile_id, expected_draft_revision=0)
        assert latest.revision != pinned.revision
        assert catalog.nexus_scheme_revision(project_id, variant_id, first.profile_id) == str(pinned.revision)
        assert catalog.nexus_scheme_revision(project_id, variant_id, second.profile_id) == str(alternate.revision)
        with pytest.raises(NexusError):
            catalog.nexus_scheme_revision(project_id, variant_id)
        with pytest.raises(NexusError):
            catalog.nexus_scheme_revision(project_id, variant_id, "missing")
        assert profiles.selected_revision(project_id, variant_id) == pinned
    finally:
        assert runtime.close().is_success
