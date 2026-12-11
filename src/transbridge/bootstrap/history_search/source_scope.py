# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations


def project_locales(data) -> tuple[str, str]:
    source = str(data.get("source_locale") or data.get("source_language") or "")
    target = str(data.get("target_locale") or data.get("target_language") or "")
    return source, target


def raise_if_cancelled(cancellation) -> None:
    if cancellation is not None:
        method = getattr(cancellation, "raise_if_cancelled", None)
        if callable(method):
            method()
