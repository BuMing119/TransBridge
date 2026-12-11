# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop management views for the active project and its history."""

from .project_properties import ProjectPropertiesDialog
from .snapshot_history import SnapshotHistoryDialog
from .variant_management import VariantManagementDialog

__all__ = ["VariantManagementDialog", "SnapshotHistoryDialog", "ProjectPropertiesDialog"]
