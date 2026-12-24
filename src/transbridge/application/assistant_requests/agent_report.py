# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Build the authoritative coverage for each investigation without counting an entry twice."""

from .agent_results import agent_index, verified_material
from .models import RequestError


def answer_report(service, context, admission, arguments):
    state = service.state(context)
    request = next(r for r in service.requests(state) if r.request_id == admission.request_id)
    targets = {i for i, disposition in arguments["dispositions"].items() if disposition == "answered"}
    rows = {r["run_id"]: r for r in agent_index(request, state) if targets.intersection(r["item_ids"])}
    references = arguments.get("finding_refs", [])
    if not isinstance(references, list) or len(references) > 100:
        raise RequestError("REQUEST_PROTOCOL_INVALID", "无效的调查引用列表")
    material = {}
    selected = []
    for ref in references:
        if (
            not isinstance(ref, dict)
            or set(ref) != {"run_id", "version", "index"}
            or not isinstance(ref["run_id"], str)
            or ref["run_id"] not in rows
            or type(ref["index"]) is not int
            or type(ref["version"]) is not int
            or ref["version"] != rows[ref["run_id"]]["version"]
            or ref in selected
        ):
            raise RequestError("REQUEST_PROTOCOL_INVALID", "调查发现引用无效")
        run_id = ref["run_id"]
        if run_id not in material:
            material[run_id] = verified_material(service, context, request.request_id, run_id, ref["version"])
        if not 0 <= ref["index"] < len(material[run_id]["findings"]):
            raise RequestError("REQUEST_PROTOCOL_INVALID", "调查发现引用越界")
        selected.append(ref)
    if not rows:
        return {"accepted": True}
    report = []
    for run_id, row in rows.items():
        if row.get("count") and run_id not in material:
            raise RequestError("ANSWER_INCOMPLETE", "请逐项引用已核验的调查发现")
        data = material.get(run_id, row)
        coverage = data.get("coverage") or {}
        report.append({
            "run_id": run_id,
            "goal": row["goal"],
            "coverage": coverage,
            "gaps": list(data.get("gaps", [])),
            "full": bool(coverage.get("total") and coverage["complete"] == coverage["total"]),
        })
    return {"accepted": True, "investigations": report, "finding_refs": selected}
