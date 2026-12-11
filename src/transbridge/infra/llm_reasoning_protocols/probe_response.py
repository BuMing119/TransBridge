# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

PROBE_MESSAGES = [{"role": "user", "content": "Reply with OK."}]
VALIDATION_WORDS = ("invalid", "must be", "one of", "allowed", "expected", "literal", "enum")
UNKNOWN_FIELD_WORDS = ("unknown parameter", "unrecognized", "unsupported parameter", "extra inputs")


def exception_text(exc: Exception) -> str:
    message = getattr(exc, "message", None)
    return (message if isinstance(message, str) else str(exc)).lower()


def response_field(value: object, name: str) -> object:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)
