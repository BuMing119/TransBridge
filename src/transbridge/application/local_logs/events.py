# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Business-only events with group-local, ordered protocol material references."""

from collections.abc import Iterator
import json
from pathlib import Path
import re
from typing import Any

from transbridge.application.security.data_projection import project_business_data
from transbridge.application.security.diagnostic_logging import credential_prefix_start, protect_credential_echo
from transbridge.application.security.redaction import SecretRedactor

from .protection import read_lock

_TRANSPORT_FIELDS = {
    "authorization",
    "proxy_authorization",
    "cookie",
    "set_cookie",
    "api_key",
    "apikey",
    "x_api_key",
    "access_token",
    "refresh_token",
    "auth_token",
    "headers",
    "extra_headers",
    "credentials",
    "private_message",
    "mail_body",
    "private_message_body",
}
_HEADER = r"(?:\b(?:proxy-)?authorization|(?:set-)?cookie|x-api-key)"
_BEARER_VALUE = r"[A-Za-z0-9._~+/-]+=*"
_URL_CHAR = r"[^\s<>\"']"
_AUTH = re.compile(rf"{_HEADER}\s*:\s*[^\r\n]+|\bbearer\s+{_BEARER_VALUE}", re.I)
_URL = re.compile(rf"https?://{_URL_CHAR}+", re.I)

# Do not emit a partial credential-bearing field, even when its name spans chunks.
_FIELD_NAMES = (
    "proxy-authorization",
    "authorization",
    "set-cookie",
    "cookie",
    "x-api-key",
    "bearer",
    "http://",
    "https://",
)
_PREFIXES = {name[:i] for name in _FIELD_NAMES for i in range(1, len(name))}
_OPEN_FIELD = re.compile(
    rf"(?:{_HEADER}\s*+(?::\s*+[^\r\n]*)?|\bbearer(?:\s+(?:{_BEARER_VALUE})?)?|https?://{_URL_CHAR}*"
    rf"|{'|'.join(sorted(_PREFIXES))})\Z",
    re.I,
)


def safe_text(text: str) -> str:
    """Protect request credentials without treating words in game text as field names."""
    text = protect_credential_echo(text)
    text = _AUTH.sub(SecretRedactor.REDACTED, text)
    return _URL.sub(lambda match: SecretRedactor.default().redact_text(match.group()), text)


def split_live_text(text: str) -> tuple[str, str]:
    """Return a safe prefix and the unresolved suffix for a single response stream."""
    end = credential_prefix_start(text)
    if match := _OPEN_FIELD.search(text, 0, end):
        end = match.start()
    return safe_text(text[:end]), text[end:]


def _protect(value: Any) -> Any:
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, dict):
        return {
            safe_text(str(key)): _protect(item)
            for key, item in value.items()
            if str(key).casefold().replace("-", "_") not in _TRANSPORT_FIELDS
        }
    if isinstance(value, (list, tuple)):
        return [_protect(item) for item in value]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    raise TypeError("Unsupported detail field")


def snapshot(fields: dict) -> dict:
    return _protect(project_business_data(fields))


def encode(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class Materials:
    """Intern repeated JSON values in this group without depending on external files."""

    def __init__(self) -> None:
        self._references: dict[str, int] = {}

    def _reference(self, value: Any, additions: list) -> int:
        key = encode(value)
        if key not in self._references:
            self._references[key] = len(self._references)
            additions.append(value)
        return self._references[key]

    def pack(self, event: dict) -> dict:
        if event["kind"] != "conversation" and not (event["kind"] == "request" and "parameters" in event):
            return event
        target = event["parameters"] if event["kind"] == "request" else event
        additions: list = []
        refs: dict[str, Any] = {}
        for key in ("tools", "system", "instructions", "messages", "input"):
            if key not in target:
                continue
            value = target.pop(key)
            if isinstance(value, list):
                refs[key] = [self._reference(item, additions) for item in value]
            else:
                refs[key] = self._reference(value, additions)
        return {**event, "_materials": additions, "_references": refs}


def read_events(directory: Path) -> Iterator[dict]:
    """Replay the retained group only. Never infer missing materials from current settings."""
    materials: list = []
    with read_lock(directory), (directory / "events.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            materials.extend(event.pop("_materials", []))
            target = event.get("parameters", event) if event["kind"] == "request" else event
            for key, ref in event.pop("_references", {}).items():
                target[key] = [materials[i] for i in ref] if isinstance(ref, list) else materials[ref]
            yield event


def read_requests(directory: Path) -> Iterator[tuple[str, dict]]:
    for event in read_events(directory):
        if event["kind"] == "request" and "parameters" in event:
            yield event["call_id"], event["parameters"]
