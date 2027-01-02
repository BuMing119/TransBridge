# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pin a ParaTranz account without storing a client, credential or configuration in a preview."""

from transbridge.application.mod_tasks.types import TaskError
from transbridge.paratranz.project_binding import BindingContextError, current_catalog_key


def account_stamp(app):
    """Compare only within a running workbench. Never send this value to the SDK."""
    try:
        return current_catalog_key(app), getattr(app.config, "credential_generation", None)
    except BindingContextError as exc:
        raise TaskError("ACCOUNT_CHANGED", "当前账号与 ParaTranz 连接账号不一致。") from exc
    except ValueError as exc:
        raise TaskError("ACCOUNT_INVALID", "ParaTranz 账号或服务地址无效。") from exc
