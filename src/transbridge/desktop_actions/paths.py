# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Limit file access to the directories needed for one workbench action."""

from dataclasses import replace
from pathlib import Path

from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.security.paths import PathAuthorizationPolicy, PathGrant


def file_request(request: RequestContext, *roots: Path) -> RequestContext:
    """Narrow a restricted caller's roots. The desktop has no default directory grant."""
    directories = tuple(dict.fromkeys(absolute_path(path) for path in roots))
    if not directories or any(not directory.is_dir() for directory in directories):
        raise TaskError("DIRECTORY_REQUIRED", "缺少可访问的本机目录。")
    if request.authorized_roots:
        try:
            policy = PathAuthorizationPolicy(PathGrant(Path(root)) for root in request.authorized_roots)
        except (OSError, RuntimeError) as exc:
            raise TaskError("PATH_OUTSIDE_GRANT", "无法验证原有目录授权范围。") from exc
        if any(not policy.authorize(directory).allowed for directory in directories):
            raise TaskError("PATH_OUTSIDE_GRANT", "操作目录超出当前授权范围。")
    return replace(request, authorized_roots=tuple(map(str, directories)))
