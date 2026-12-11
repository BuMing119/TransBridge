# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Small composable Qt primitives for the UI Foundation.

Standard widgets receive their appearance from the application stylesheet.
These helpers only attach stable semantic properties.
"""

from .component_style import STATIC_STRUCTURE_STYLES, ComponentDensity, ComponentKind, ComponentStyle, SemanticState
from .elided_label import ElidedLabel, reserve_text_width
from .primary_button import AccentButton, make_primary_button
from .status_badge import StatusBadge
from .surfaces import ThemedCard, configure_dialog, make_separator
from .wrapping_label import WrappingLabel

__all__ = [
    "AccentButton",
    "ComponentDensity",
    "ComponentKind",
    "ComponentStyle",
    "ElidedLabel",
    "STATIC_STRUCTURE_STYLES",
    "SemanticState",
    "StatusBadge",
    "ThemedCard",
    "WrappingLabel",
    "configure_dialog",
    "make_primary_button",
    "make_separator",
    "reserve_text_width",
]
