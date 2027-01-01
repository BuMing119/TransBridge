from dataclasses import replace

import pytest

from transbridge.application.nexus.checks import NexusChecks
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusError
from transbridge.application.nexus.progress import TrackedProject
from transbridge.application.nexus.update_check import compare_chain
from transbridge.application.projects.nexus_binding import NexusEvidence, NexusProjectBinding, NexusTrack
from transbridge.application.projects.recent_catalog import ProjectCatalogEntry, ProjectCatalogSnapshot
from transbridge.persistence.nexus.check_cache import CheckCache

BASE = FileVersion("orig", "id1", "release-z", "2.9", uploaded_at="2026-03-01T10:00:00Z")
NEXT = FileVersion("orig", "id2", "release-a", "10.1", uploaded_at="2026-04-04T10:00:00Z")
OTHER = FileVersion("patch", "id3", "7", "1")


@pytest.mark.parametrize(
    ("versions", "status", "head"),
    [
        ((BASE,), "已适配", BASE),
        ((NEXT, BASE), "有更新", NEXT),
        ((BASE, replace(NEXT, version=BASE.version)), "待核实", replace(NEXT, version=BASE.version)),
        ((BASE, replace(NEXT, position="")), "待核实", None),
        ((BASE, replace(NEXT, position="NaN")), "待核实", None),
        ((BASE, replace(NEXT, position="2.90")), "待核实", None),
        ((BASE, replace(NEXT, version_id="id1")), "待核实", None),
        ((OTHER, BASE), "待核实", None),
        ((NEXT,), "待核实", NEXT),
        ((), "待核实", None),
    ],
)
def test_chain_uses_order_and_identities_not_version_labels(versions, status, head):
    result = compare_chain("orig", versions, version_id=BASE.version_id, version=BASE.version)
    assert (result.status, result.latest) == (status, head)


def test_rollback_and_unverified_baselines():
    assert compare_chain("orig", (BASE, NEXT)).status == "未确认"
    assert (
        compare_chain("orig", (BASE,), previous_head="id2", version_id="id1", version=BASE.version).status == "待核实"
    )
    for modified in (replace(NEXT, uploaded_at="2025-01-01T10:00:00Z"), replace(NEXT, category="removed")):
        assert compare_chain("orig", (BASE, modified), version_id="id1", version=BASE.version).status == "待核实"
    moved = replace(NEXT, position="0")
    assert compare_chain("orig", (moved, BASE), version_id="id1", version=BASE.version).status == "待核实"


class Projects:
    def list_projects(self):
        return ProjectCatalogSnapshot(tuple(ProjectCatalogEntry(i, "同名", i, False, True) for i in ("1", "2", "3")))

    def nexus_project(self, project_id):
        if project_id == "3":
            return None
        evidence = NexusEvidence("s", "main", "a" * 64, BASE.version_id, BASE.version, "confirmed")
        main = NexusTrack(1, "mod", "orig", ("s",), evidence=(evidence,))
        patch = NexusTrack(1, "mod", "patch", ("p",))
        return TrackedProject(
            project_id, "同名", 1, "base", NexusProjectBinding((main, patch)), (("s", "原版"), ("p", "补丁"))
        )


class Catalog:
    def __init__(self):
        self.requests = []
        self.data = {"orig": (NEXT, BASE), "patch": (OTHER,)}

    def lookup(self, page_id, *, verify_owner):
        assert not verify_owner
        self.requests.append("lookup")
        return ModPage(1, "mod", "合成页面")

    def files(self, mod_id):
        self.requests.append("files")
        return ModFile("mod", "orig", "相同"), ModFile("mod", "patch", "相同")

    def versions(self, file_id):
        self.requests.append(file_id)
        value = self.data[file_id]
        if isinstance(value, Exception):
            raise value
        return value


def test_batch_shares_observations_and_failed_checks_retain_previous_success(tmp_path):
    remote = Catalog()
    cache = CheckCache(tmp_path / "cache.sqlite3")
    checks = NexusChecks(Projects(), remote, cache, None, 123)
    result = checks.run()
    assert remote.requests == ["lookup", "files", "orig", "patch"]
    assert [row.update_status for row in result.rows] == ["有更新", "未确认"] * 2
    assert {row.project_id for row in result.rows} == {"1", "2"}
    assert all(row.translated is None and row.total is None for row in result.rows)
    assert all(row.original_name == "相同" and row.original_page_name == "合成页面" for row in result.rows)
    remote.data["orig"] = NexusError("key=private&expires=17303", status=403)
    remote.requests.clear()
    failure = checks.run(project_id="1")
    first, patch = failure.rows
    assert first.update_status == "检查失败" and first.error and "private" not in repr(first)
    assert first.latest == NEXT and first.checked_at == result.rows[0].checked_at
    assert not patch.error and patch.latest == OTHER
    remote.requests.clear()
    (cached,) = checks.run(project_id="2", file_id="orig", refresh=False).rows
    assert cached.cached and cached.latest == first.latest and cached.error == first.error
    assert not remote.requests and b"private" not in cache.path.read_bytes()
    isolated = NexusChecks(Projects(), remote, cache, None, 987).run(refresh=False)
    assert not any(row.latest or row.checked_at for row in isolated.rows)


def test_cancellation_keeps_completed_results_and_rate_limit_stops_new_requests(tmp_path):
    remote = Catalog()
    cache = CheckCache(tmp_path / "cache.sqlite3")
    checks = NexusChecks(Projects(), remote, cache, None, 123)
    result = checks.run(cancelled=lambda: "orig" in remote.requests)
    assert result.cancelled and len(result.rows) == 1
    assert checks.run(refresh=False).rows[0].latest == NEXT
    remote.data["orig"] = NexusError("stop", status=429, retry_after=60)
    remote.requests.clear()
    limited = checks.run()
    assert remote.requests == ["lookup", "files", "orig"]
    assert all("60 秒" in row.error for row in limited.rows)


def test_missing_previous_head_requires_review_across_rechecks(tmp_path):
    remote = Catalog()
    checks = NexusChecks(Projects(), remote, CheckCache(tmp_path / "cache.sqlite3"), None, 123)
    assert checks.run(file_id="orig").rows[0].update_status == "有更新"
    remote.data["orig"] = (BASE,)
    for _ in range(2):
        assert checks.run(file_id="orig").rows[0].update_status == "待核实"


def test_authorization_material_in_file_names_never_reaches_display_or_cache(tmp_path):
    remote = Catalog()
    remote.data["orig"] = (replace(BASE, name="key=private&expires=17303"),)
    cache = CheckCache(tmp_path / "cache.sqlite3")
    result = NexusChecks(Projects(), remote, cache, None, 123).run(file_id="orig")
    assert all(row.error and row.latest is None for row in result.rows)
    assert "private" not in repr(result)
    assert b"private" not in cache.path.read_bytes()


def test_authorization_material_in_page_names_is_never_displayed_or_cached(tmp_path):
    remote = Catalog()
    remote.lookup = lambda page_id, **kwargs: ModPage(1, "mod", "key=private&expires=17303")
    cache = CheckCache(tmp_path / "cache.sqlite3")
    result = NexusChecks(Projects(), remote, cache, None, 123).run(file_id="orig")
    assert all(row.error and not row.original_page_name for row in result.rows)
    assert "private" not in repr(result)
    assert b"private" not in cache.path.read_bytes()
