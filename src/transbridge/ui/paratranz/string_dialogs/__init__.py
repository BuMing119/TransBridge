# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""词条相关小对话框：创建词条、批量设置状态、同步译文确认。"""

from .batch_stage import _BatchStageDialog
from .create_string import _CreateStringDialog
from .sync_translation import _SyncTranslationDialog

__all__ = ["_CreateStringDialog", "_BatchStageDialog", "_SyncTranslationDialog"]
