# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authorize each local file and generated companion before publication."""

import os
from pathlib import Path

from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.security.paths import PathAuthorizationPolicy, PathGrant


def authorize_file_outputs(request: RequestContext, targets) -> tuple[Path, ...]:
    roots = request.authorized_roots
    if not roots:
        raise TaskError("PATH_GRANT_REQUIRED", "文件修改缺少应用授权目录")
    base = Path(dict(request.metadata).get("working_directory") or roots[0])
    policy = PathAuthorizationPolicy(PathGrant(Path(root), allow_create=True) for root in roots)
    output = []
    for value in targets:
        raw = Path(value)
        path = Path(os.path.abspath(raw if raw.is_absolute() else base / raw))
        # A generated companion may have a missing parent; authorize its nearest
        # existing ancestor without silently resolving away a link in the path.
        candidate = path
        while not candidate.parent.exists() and candidate != candidate.parent:
            candidate = candidate.parent
        decision = policy.authorize(candidate, working_directory=base, for_creation=True)
        if not decision.allowed:
            raise TaskError(decision.code, decision.reason)
        output.append(path)
    return tuple(output)
