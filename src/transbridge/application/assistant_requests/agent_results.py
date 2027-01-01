# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Accept only findings backed by observations delivered to this run."""

import json

from transbridge.application.assistant_agents.findings import validate_suggestion
from transbridge.application.assistant_agents.models import AgentResult, AgentRun
from transbridge.application.assistant_agents.ports import InvestigationReader
from transbridge.application.assistant_feedback import Failure

from .agent_recovery import read_material, recover_agent_results, stage_agent_result
from .journal import EventCause
from .models import RequestError
from .transcript import TranscriptManifest


def verify_findings(run: AgentRun, reader: InvestigationReader, arguments: dict) -> AgentResult:
    findings = []
    gaps = list(arguments["gaps"])
    owner = (run.request_id, run.revision, run.dispatch_id, run.run_id)
    for proposal in arguments["findings"]:
        ids = proposal["evidence_ids"]
        try:
            rows = reader.evidence(ids)
        except ValueError:
            gaps.append("发现所引用的材料无效或已过期")
            continue
        if [row["evidence_id"] for row in rows] != ids or any(
            (row["request_id"], row["revision"], row["dispatch_id"], row["run_id"]) != owner or not row["attempt_id"]
            for row in rows
        ):
            gaps.append("发现引用了其他运行的材料")
            continue
        if not proposal["reason"].strip():
            gaps.append("缺少调查依据")
            continue
        finding = {**proposal, "evidence": rows}
        if "suggestion" in finding or "target_evidence_id" in finding:
            try:
                validate_suggestion(
                    finding,
                    request_id=run.request_id,
                    revision=run.revision,
                    dispatch_id=run.dispatch_id,
                    run_id=run.run_id,
                )
            except ValueError:
                finding.pop("suggestion", None)
                finding.pop("target_evidence_id", None)
                gaps.append("建议译文缺少可核验的目标条目，已保留调查依据")
        findings.append(finding)
    coverage = reader.coverage()
    if not findings:
        return AgentResult(
            "failed", gaps=tuple(gaps or ["没有可核验的发现"]), coverage=coverage, failure=Failure.UNVERIFIED
        )
    if not coverage["total"] or coverage["complete"] < coverage["total"]:
        gaps.append(coverage["reason"] or "选区未完整读取")
    return AgentResult("partial" if gaps else "completed", tuple(findings), tuple(gaps), coverage)


def agent_index(request, state):
    results = state.get("agent_results", {})
    return [
        {
            "run_id": d.run_id,
            "goal": d.delegation.goal[:200],
            "status": d.status,
            "item_ids": list(d.execution.item_ids),
            "version": d.last_sequence,
            **{key: value for key in ("resumed_from", "model_display_name") if (value := getattr(d.delegation, key))},
            **{k: v for k, v in results.get(d.run_id, {}).items() if k in {"coverage", "count", "gaps"}},
        }
        for d in request.dispatches
        if d.delegation and d.execution.request_revision == request.revision
    ]


def publish_result(service, context, run, snapshot, result):
    """Retry publication from the original durable outcome, including on restart."""
    if not stage_agent_result(service, context, run, snapshot, result):
        return
    changed = False

    def apply(state):
        nonlocal changed
        changed = recover_agent_results(service, context, state, run_id=run.run_id)

    service.transact(context, apply, cause=EventCause("agent.terminal"))
    if changed:
        service.notify(context.session_id)


def verified_material(service, context, request_id, run_id, version):
    from transbridge.persistence.v2.ids import SessionId, SessionRef

    from .agent_access import require_agent_access

    dispatch = require_agent_access(service, context, request_id, run_id)
    if type(version) is not int or dispatch.last_sequence != version or not dispatch.delegation.result_ref:
        raise RequestError("REQUEST_STATE_CHANGED", "调查版本不符或未完成")
    snapshot = service.lifecycle.read_session(SessionRef(SessionId(context.session_id)), context)
    manifest = TranscriptManifest.from_dict(snapshot.transcript_data())
    ref = next((r for r in manifest.artifacts if r.path == dispatch.delegation.result_ref), None)
    if ref is None:
        raise RequestError("ARTIFACT_UNAVAILABLE", "调查结果引用缺失")
    data = read_material(service.transcript_store, context.session_id, ref, dispatch)
    if "scope" in data and (
        not isinstance(data["scope"], dict)
        or any(context.to_dict().get(key) != value for key, value in data["scope"].items())
    ):
        raise RequestError("REQUEST_SCOPE_MISMATCH", "调查材料不属于当前授权范围")
    return data


def _edit_page(service, context, request, run_id, version):
    """Never expose another request's raw findings, additional evidence or out-of-scope rows."""
    from .agent_edit_sources import edit_key
    from .agent_findings import read_agent_findings

    if type(version) is not int or (run_id, version) not in request.agent_edit_sources:
        raise RequestError("REQUEST_SCOPE_MISMATCH", "建议不属于当前修改范围。")
    report = read_agent_findings(service, context, request.request_id)
    if not report.executable:
        raise RequestError("REQUEST_STATE_CHANGED", "当前建议不可用，请核对选区、权限和译文。")
    return [
        {
            "entry_id": edit_key(row.entry_key),
            "new_translation": row.suggestion,
            "index": ref["index"],
        }
        for row in report.suggestions
        if row.execution_eligible and (not row.conflict or any(r in report.selected_refs for r in row.refs))
        for ref in row.refs
        if ref["run_id"] == run_id
    ]


def read_agent_result(service, context, request_id, *, run_id, version, offset, limit):
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 8000:
        raise RequestError("REQUEST_PROTOCOL_INVALID", "调查分页参数无效")
    state = service.state(context)
    request = next((r for r in service.requests(state) if r.request_id == request_id), None)
    if request and request.agent_edit_sources:
        findings = _edit_page(service, context, request, run_id, version)
    else:
        findings = verified_material(service, context, request_id, run_id, version)["findings"]
    text = json.dumps(findings, ensure_ascii=False, sort_keys=True)
    if offset > len(text):
        raise RequestError("REQUEST_PROTOCOL_INVALID", "调查分页位置越界")
    end = min(offset + limit, len(text))
    return {
        "run_id": run_id,
        "version": version,
        "offset": offset,
        "text": text[offset:end],
        "next_offset": end if end < len(text) else None,
        "material_only": True,
    }
