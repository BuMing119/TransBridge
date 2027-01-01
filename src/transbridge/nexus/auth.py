# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""API key authentication for personal use and testing."""

from urllib.parse import unquote

from transbridge import __version__
from transbridge.application.nexus.contracts import AccountId, NexusAccount, NexusError
from transbridge.application.nexus.privacy import validate_public_text


def api_headers(api_key: str) -> dict[str, str]:
    if not isinstance(api_key, str) or not api_key or not all("!" <= char <= "~" for char in api_key):
        raise NexusError("请在 Nexus Mods 设置中填写完整的个人密钥。")
    return {
        "Application-Name": "TransBridge",
        "Application-Version": __version__,
        "Accept": "application/json",
        "apikey": api_key,
    }


def echoes_api_key(value: object, api_key: str) -> bool:
    """Block key echoes in business fields and presigned URLs before handoff."""
    if isinstance(value, dict):
        return any(echoes_api_key(item, api_key) for item in value.values())
    if isinstance(value, list):
        return any(echoes_api_key(item, api_key) for item in value)
    return isinstance(value, str) and (api_key in value or api_key in unquote(value))


def validated_account(payload: dict, api_key: str) -> NexusAccount:
    """Project the official v1 validateKey response without its key, email or profile."""
    identifier = payload.get("user_id")
    name = payload.get("name")
    if (
        type(identifier) is not int
        or identifier <= 0
        or not isinstance(name, str)
        or not name.strip()
        or not name.isprintable()
        or echoes_api_key(name, api_key)
        or ("key" in payload and payload["key"] != api_key)
    ):
        raise NexusError("无法确认 Nexus Mods 账号，请检查密钥后重新验证。")
    validate_public_text(name)
    return NexusAccount(AccountId(identifier), name.strip())
