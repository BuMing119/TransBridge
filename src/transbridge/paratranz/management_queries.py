# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate ParaTranz management pages before presentation."""

from collections.abc import Mapping

from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError, ParaTranzProject
from transbridge.application.projects import ParaTranzTargetStatus
from transbridge.application.projects.target_context import resolved_paratranz_target

HISTORY_PAGE_SIZE = 50
HISTORY_LAST_PAGE = 9999


class TargetError(ValueError):
    """A missing or invalid operation target with guidance safe to display."""


class ProjectRequired(TargetError):
    """No explicit selection and no binding. Existing assistants ask for the project ID."""


def operation_target(context, args):
    """Never use the local binding when the caller supplied an invalid project ID."""
    project_id = None
    if "project_id" in args:
        value = args["project_id"]
        if isinstance(value, str) and value.strip().isdecimal():
            value = int(value.strip())
        if type(value) is not int or value <= 0:
            raise TargetError("project_id 必须是正整数；未使用工程默认绑定。")
        project_id = value
    target = resolved_paratranz_target(context, explicit_project_id=project_id)
    if target.status is ParaTranzTargetStatus.UNBOUND:
        raise ProjectRequired("请指定 project_id")
    if target.status not in (ParaTranzTargetStatus.AVAILABLE, ParaTranzTargetStatus.UNVERIFIED):
        raise TargetError(target.reason or "ParaTranz 同步目标不可用。")
    return target


def binding_summary(context) -> dict:
    target = resolved_paratranz_target(context)
    if target.project_id is None:
        return {"selected_project": None}
    return {
        "id": target.project_id,
        "name": target.project_name,
        "status": target.status.value,
        "reason": target.reason,
        "local_project_id": getattr(context, "active_project_id", None),
        "local_project_name": getattr(context, "project_name", None),
    }


def project_summary(project: ParaTranzProject, *, details=False) -> dict:
    data = {"id": project.project_id, "name": project.name, "visibility": project.visibility}
    if details:
        data["member_count"] = project.member_count
    return data


def _records(payload, *keys):
    if isinstance(payload, Mapping):
        payload = next((payload[key] for key in keys if isinstance(payload.get(key), list)), None)
    if not isinstance(payload, list) or not all(isinstance(row, Mapping) for row in payload):
        raise ExternalServiceError(ExternalServiceCategory.INVALID_RESPONSE, "ParaTranz collection response is invalid")
    return payload


def message_records(payload):
    return _records(payload, "data", "results", "items")


def read_issue_detail(api, project_id, issue_id):
    detail = api.get_issue(project_id, issue_id)
    if not isinstance(detail, Mapping) or detail.get("id", issue_id) != issue_id:
        raise ExternalServiceError(ExternalServiceCategory.INVALID_RESPONSE, "Unexpected ParaTranz discussion")
    _records(detail, "activities")
    return detail


def browse_projects(api, uid, cancellation=None):
    projects = []
    page = 1
    while True:
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        response = api.list_projects(page=page, page_size=200, uid=uid, cancellation=cancellation)
        rows = _records(response, "data", "results", "items", "projects")
        projects.extend(rows)
        if len(rows) < 200:
            return projects
        page += 1


def read_file_revision_page(api, project_id, page, cancellation=None):
    if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= HISTORY_LAST_PAGE:
        raise ValueError(f"page must be an integer from 1 to {HISTORY_LAST_PAGE}")
    response = api.list_file_revisions(project_id, page=page, page_size=HISTORY_PAGE_SIZE, cancellation=cancellation)
    return _records(response, "data", "results", "items", "revisions")
