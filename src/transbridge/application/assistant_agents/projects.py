# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project-bound capabilities for a single authorized request revision."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from threading import Event

from transbridge.application.contracts import RequestContext

from .capabilities import QUERY_NAMES
from .scope import AgentScope


@dataclass(frozen=True, slots=True)
class ProjectRequest:
    owner_id: str
    session_id: str
    project_id: str
    variant_id: str
    request_id: str
    revision: int
    lease_epoch: int

    @classmethod
    def from_request(cls, context: RequestContext, request) -> "ProjectRequest":
        fields = ("owner_id", "session_id", "project_id", "variant_id")
        scope = dict(request.scope)
        if (
            request.session_id != context.session_id
            or any(not scope.get(k) or scope[k] != getattr(context, k) for k in fields)
            or len(scope) != len(request.scope)
        ):
            raise PermissionError("工程调查必须绑定原用户、会话、工程和版本")
        return cls(*(scope[k] for k in fields), request.request_id, request.revision, request.lease_epoch)

    def matches(self, context: RequestContext) -> bool:
        return (
            self.owner_id == context.owner_id
            and self.project_id == context.project_id
            and self.variant_id == context.variant_id
            and self.session_id == context.session_id
        )

    def context(self) -> RequestContext:
        return RequestContext(
            self.owner_id, project_id=self.project_id, variant_id=self.variant_id, session_id=self.session_id
        )


class ProjectGrant:
    """An old worker cannot regain access when a new grant replaces the original."""

    def __init__(self, key: ProjectRequest, scope: AgentScope, tools: Iterable[str], current: Callable[[], bool]):
        self.key = key
        self.tools = frozenset(tools)
        if not self.tools or not self.tools.issubset(QUERY_NAMES) or not scope.keys:
            raise ValueError("工程调查需要明确的选区和查询授权")
        if scope.terminology is not None:
            ref = scope.terminology.ref
            if (ref.local_project_id, ref.local_variant_id) != (key.project_id, key.variant_id):
                raise PermissionError("调查术语与工程版本不符")
        elif "lookup_terminology" in self.tools:
            raise ValueError("术语查询需要已授权的工程术语快照")
        self._revoked = Event()
        revoked = self._revoked
        self.scope = scope.restricted_to(lambda: not revoked.is_set() and current())
        self.scope.require_current()

    def revoke(self) -> None:
        self._revoked.set()
