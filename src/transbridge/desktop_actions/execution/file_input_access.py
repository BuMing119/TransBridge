# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve desktop file inputs and discovered plugin resources against request grants."""

from functools import partial
from pathlib import Path

from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.security.paths import PathAuthorizationPolicy, PathGrant
from transbridge.parser.localized_resources import candidate_input_paths


def require_input_access(grant, path, base=None):
    decision = grant.authorize(path, working_directory=base)
    if not decision.allowed:
        raise TaskError(decision.code, decision.reason)


def authorize_plugin_resources(grant, path, language="english"):
    authorize = partial(require_input_access, grant)
    for companion in candidate_input_paths(path, language, authorize=authorize):
        if companion.exists():
            authorize(companion)


def authorized_input_path(request: RequestContext, path: Path, *, plugin=False) -> Path:
    roots = request.authorized_roots
    if not roots:
        raise TaskError("PATH_GRANT_REQUIRED", "读取文件缺少应用授权目录。")
    base = Path(dict(request.metadata).get("working_directory") or roots[0])
    grant = PathAuthorizationPolicy(PathGrant(Path(root)) for root in roots)
    require_input_access(grant, path, base)
    resolved = (base / path).resolve(strict=True)
    if plugin:
        authorize_plugin_resources(grant, resolved)
    return resolved
