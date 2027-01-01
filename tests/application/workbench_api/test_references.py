from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry
from transbridge.application.io import EntryKey, FormatId, SourceNamespace
from transbridge.application.terminology.effective import EffectiveSnapshotStatus, EffectiveTerminologySnapshot
from transbridge.application.terminology.models import DecisionStatus, TermDecision, TermScope
from transbridge.application.workbench_api.queries import EntryReader, FrozenRow, Queries
from transbridge.application.workbench_api.scopes import Grant, Scopes
from transbridge.application.workbench_api.session import WorkbenchSession
from transbridge.converter.plugin_entry_metadata import PLUGIN_PARENT_DIAL_FORMID
from transbridge.sdk.protocol import MAX_PAGE_SIZE, WorkbenchError, decode_response, encode_request
from transbridge.ui.workbench.external_control.references import freeze_references


def _ctx(terms=None):
    return SimpleNamespace(
        active_version_identity=("project", "variant"),
        active_slot=SimpleNamespace(
            source_namespace="legacy:v1", source_id="src", format_id=FormatId.PLUGIN_SSE, reference_path="other.esp"
        ),
        project_sources=({"source_id": "src", "plugin_scope": "active.esp"},),
        effective_terminology_factory=terms,
    )


def _reader(*entries):
    rows = {entry.identity: FrozenRow(entry.snapshot()) for entry in entries}
    return EntryReader(lambda keys: (rows[k] for k in keys if k in rows), lambda: iter(rows.values()), lambda: True)


def _reply(name, topic="00000001", quest="00000005"):
    return replace(
        make_entry(name, name, "  token  ", context=f"INFO:NAM1|{quest}"),
        metadata=((PLUGIN_PARENT_DIAL_FORMID, topic), ("unrelated", "private")),
    )


@pytest.mark.parametrize("authorized", [False, True])
def test_handshake_and_reference_reads_honor_explicit_grant(authorized):
    first, second = _reply("first"), _reply("second")
    grant = Grant("binding", "selection", (first.identity,), references=authorized)
    reader = _reader(first, second)
    port = SimpleNamespace(
        verify=lambda check, **kwargs: check(),
        keys=lambda scope, check, **kwargs: grant.launch,
        editing=lambda check: frozenset(),
        revision=lambda check: 1,
        reader=lambda check: reader,
        references=lambda check: freeze_references(_ctx(), reader, check=check),
    )
    session = WorkbenchSession(grant, port, None, lambda message: None)

    def request(method, **params):
        payload = encode_request(method, params, grant_id=grant.id, request_id=method)
        return decode_response(session.handle(payload), request_id=method)

    session.connected()
    try:
        capabilities = request("hello")["capabilities"]
        rows = request("entries.scan", scope="launch", fields=["original"], page_size=1)["rows"]
        assert [row["original"] for row in rows] == ["first"]
        ref = rows[0]["ref"]
        methods = {"dialogue.context", "terminology.lookup"}
        if authorized:
            assert methods.issubset(capabilities)
            assert request("dialogue.context", ref=ref)["rows"][0]["original"] == "second"
            assert request("terminology.lookup", term="Sword")["status"] == "missing"
        else:
            assert methods.isdisjoint(capabilities)
            with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
                request("dialogue.context", ref=ref)
            with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
                request("terminology.lookup", term="Sword")
    finally:
        session.close()


def test_source_reference_grant_does_not_expand_three_row_edit_capture():
    question = make_entry("Topic:00000001|0~DIAL:FULL", "question", context="DIAL:FULL|00000005")
    targets = (question, _reply("other topic", "00000002"), _reply("other quest", quest="00000006"))
    replies = (_reply("first"), _reply("second"))
    reader = _reader(*targets, replies[0], *(make_entry(f"x{i}") for i in range(MAX_PAGE_SIZE)), replies[1])
    keys = tuple(row.identity for row in targets)
    grant = Grant("binding", "selection", keys, references=True, propose=True)
    scopes = Scopes(grant)
    capture = scopes.capture(scopes.restrict(keys), 1, for_edit=True)
    queries = Queries()
    queries.scan(reader, keys, 1, fields=("original", "translation", "stage"), edit_scope=capture["scope_id"])
    refs = freeze_references(_ctx(), reader, check=grant.check)
    result = refs.context(question.identity)
    assert result == {
        "status": "found",
        "reason": "",
        "relation": "same_topic",
        "evidence": {"quest_id": "00000005", "topic_id": "00000001"},
        "rows": [
            {"original": "first", "translation": "  token  ", "speaker": None},
            {"original": "second", "translation": "  token  ", "speaker": None},
        ],
    }
    assert tuple(row.entry_key for row in queries.before(capture["scope_id"]).values()) == keys
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        scopes.restrict((replies[0].identity,))


def test_missing_relation_is_distinct_from_empty_result_and_cross_source_or_stale_target():
    first, second = _reply("first", ""), _reply("second")
    refs = freeze_references(_ctx(), _reader(first, second), check=lambda: None)
    assert refs.context(first.identity)["status"] == "missing"
    assert refs.context(second.identity)["status"] == "not_found"
    with pytest.raises(WorkbenchError, match="SCOPE_DENIED"):
        refs.context(EntryKey(SourceNamespace("other"), "first"))
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        refs.context(replace(second.identity, original="another"))
    other = replace(first, entry_key=EntryKey(SourceNamespace("other"), "first"))
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        replace(refs, reader=_reader(second, other)).context(second.identity)


def test_revocation_or_store_change_during_scan_never_delivers_partial_context():
    first, second = _reply("first"), _reply("second")
    grant = Grant("binding", "selection", (first.identity,), references=True)
    reader = _reader(first, second)

    def rows():
        yield from reader.source()
        grant.revoked.set()

    refs = freeze_references(_ctx(), replace(reader, source=rows), check=grant.check)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        refs.context(first.identity)
    with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
        refs.lookup("name")
    current = iter((True, False))
    stale = freeze_references(_ctx(), replace(reader, current=lambda: next(current)), check=lambda: None)
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        stale.context(first.identity)
    incomplete = freeze_references(_ctx(), replace(reader, source=lambda: ()), check=lambda: None)
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        incomplete.context(first.identity)


def test_complete_context_is_required_and_cannot_be_truncated_to_one_page():
    first = _reply("first")
    reader = _reader(first, *(_reply(f"line{i}") for i in range(MAX_PAGE_SIZE + 1)))
    refs = freeze_references(_ctx(), reader, check=lambda: None)
    with pytest.raises(WorkbenchError, match="LIMIT_EXCEEDED"):
        refs.context(first.identity)


class _Terms:
    def __init__(self, value):
        self.value = value
        self.ready = False

    def effective_adapter(self, project, variant):
        assert self.ready
        assert (project, variant) == ("project", "variant")
        return self

    def effective_snapshot(self, context):
        return self.value

    def freeze_echo_links(self, ref):
        pytest.fail("reference lookup should not read account or sync information")


def _published(*, version="v1", translation="锻莫", suppressed=False):
    base = TermDecision(
        "base", "project", "variant", "Dwemer", "dwemer", "矮人", status=DecisionStatus.ADOPTED, notes="private"
    )
    specific = replace(
        base, term_id="plugin", scope=TermScope.plugin("active.esp"), translation=translation, suppressed=suppressed
    )
    return EffectiveTerminologySnapshot(
        "project", "variant", EffectiveSnapshotStatus.READY, version, "digest", (specific, base)
    )


def test_live_terminology_scope_shadowing_and_profile_changes_without_assistant_or_accounts():
    terms = _Terms(_published())
    context = _ctx(terms)
    refs = freeze_references(context, _reader(), check=lambda: None)
    terms.ready = True
    context.active_version_identity = ("other", "variant")
    assert refs.lookup(" DWEMER ") == {
        "status": "found",
        "reason": "",
        "version": "v1",
        "rows": [{"original": "Dwemer", "translation": "锻莫", "scope": "plugin"}],
    }
    assert replace(refs, plugin_id="unrelated.esp").lookup("Dwemer")["rows"][0]["translation"] == "矮人"
    assert refs.lookup("unknown")["status"] == "not_found"
    terms.value = _published(version="v2", translation="新方案")
    assert refs.lookup("Dwemer")["rows"][0]["translation"] == "新方案"
    terms.value = replace(_published(suppressed=True), diagnostics=("one unmapped effective term",))
    blocked = refs.lookup("Dwemer")
    assert blocked["status"] == "blocked" and blocked["rows"] == []


def test_unpublished_no_provider_and_corrupt_terminology_are_not_a_successful_empty_search():
    refs = freeze_references(_ctx(), _reader(), check=lambda: None)
    assert refs.lookup("Dwemer")["reason"] == "no_terminology_source"
    terms = _Terms(EffectiveTerminologySnapshot("project", "variant", EffectiveSnapshotStatus.NO_PROJECT_VERSION))
    terms.ready = True
    refs = freeze_references(_ctx(terms), _reader(), check=lambda: None)
    assert refs.lookup("Dwemer")["reason"] == "no_project_version"
    terms.value = EffectiveTerminologySnapshot(
        "project", "variant", EffectiveSnapshotStatus.CORRUPT, diagnostics=("sensitive storage detail",)
    )
    with pytest.raises(WorkbenchError, match="REFERENCE_UNAVAILABLE") as error:
        refs.lookup("Dwemer")
    assert "sensitive" not in str(error.value)


def test_switching_profile_mid_lookup_invalidates_previous_decision():
    values = iter((_published(), _published(version="v2", translation="新方案")))
    terms = SimpleNamespace(effective_snapshot=lambda context: next(values))
    refs = freeze_references(_ctx(lambda project, variant: terms), _reader(), check=lambda: None)
    with pytest.raises(WorkbenchError, match="READ_STALE"):
        refs.lookup("Dwemer")
