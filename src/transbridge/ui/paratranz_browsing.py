# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""The ParaTranz account and project currently being browsed in the desktop."""

from dataclasses import dataclass, field

from transbridge.config.paratranz import ParatranzConfig


@dataclass(slots=True, repr=False)
class ParaTranzBrowsingState:
    config: ParatranzConfig
    user: dict | None = None
    project: dict | None = None
    mine_project_ids: set[int] = field(default_factory=set)

    def replace_config(self, config: ParatranzConfig) -> bool:
        """Return whether changing connection or account cleared the browsing state."""
        previous = self.config
        self.config = config
        user_id = getattr(config, "user_id", None)
        if (
            getattr(previous, "base_url", None) != getattr(config, "base_url", None)
            or getattr(previous, "token", None) != getattr(config, "token", None)
            or getattr(previous, "user_id", None) != user_id
            or (self.user and self.user.get("id") != user_id)
        ):
            self.clear()
            return True
        return False

    def clear(self) -> None:
        self.mine_project_ids.clear()
        self.project = None
        self.user = None

    @property
    def account_user_id(self):
        user_id = self.user.get("id") if self.user is not None else None
        return getattr(self.config, "user_id", None) if user_id is None else user_id

    def update_members(self, project_id: int, members: list[dict]) -> bool:
        if self.project is None or self.project.get("id") != project_id:
            return False
        self.project["_members"] = list(members)
        return True

    def member_permission(self) -> int:
        return projected_member_permission(self.project, self.user)


def projected_member_permission(project: dict | None, user: dict | None) -> int:
    if not project or not user:
        return 0
    user_id = user.get("id")
    if type(user_id) is not int or user_id <= 0:
        return 0
    if project.get("uid") == user_id:
        return 10
    for member in project.get("_members", ()):
        if member.get("uid") == user_id:
            permission = member.get("permission", 1)
            return permission if type(permission) is int and permission in (1, 2, 3, 10) else 0
    return 0
