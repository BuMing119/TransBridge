# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations


def spreadsheet_value(value: object) -> object:
    """Prevent untrusted translation text from becoming a spreadsheet formula."""
    if not isinstance(value, str) or not value:
        return value
    return f"'{value}" if value[0] in {"=", "+", "-", "@", "\t", "\r"} else value
