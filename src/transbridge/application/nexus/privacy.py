# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Never persist authorization material copied into page text or diagnostics."""

import re
import unicodedata
from urllib.parse import unquote

from transbridge.application.security import SecretRedactor

from .contracts import NexusError

_PRIVATE = re.compile(
    r"(?i)(?:(?<![a-z0-9])(?:x-amz-[\w-]+|x-goog-[\w-]+|api[-_ ]?key|access_token|signature|expires|sig|key"
    r"|policy|key-pair-id|密钥|令牌)"
    r"[\s\"']*[:=]\s*\S|nxm://|https?://[^\s/?]+@)"
)
_WORD_ENDING = re.compile(r"(?<=[a-zA-Z0-9])sk-")


def _sensitive(value: str) -> bool:
    text = unicodedata.normalize("NFKC", value)
    for _ in range(4):
        # A mod name such as Mask-DragonPriest contains the generic redactor's
        # sk- prefix inside an English word. Only adjust the diagnostic probe.
        probe = _WORD_ENDING.sub("sk_", text)
        if _PRIVATE.search(text) or SecretRedactor.default().redact_text(probe) != probe:
            return True
        decoded = unicodedata.normalize("NFKC", unquote(text))
        if decoded == text:
            return False
        text = decoded
    # Do not accept an unexamined payload hidden behind repeated escapes.
    return True


def validate_public_text(value: str) -> None:
    if _sensitive(value):
        raise NexusError("内容中疑似包含密钥、令牌或下载授权参数，请移除后重新检查。")


def safe_detail(value: str) -> str:
    if _sensitive(value) or "://" in value:
        return "详细信息已隐藏，请到官网核对。"
    return value[:1024]
