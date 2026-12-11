# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Atomic, versioned checkpoints for the post-process candidate chain.

A checkpoint records the run identity, the stable EntryKey scope, the last
completed stage phase and the per-entry candidate hash.  The candidate text is
stored as well so a resume can continue from the exact value a stage produced
without replaying non-deterministic LLM calls; the hash guards integrity.
"""

from .candidate_restore import checkpoint_entry_from_candidate, restore_candidates_from_checkpoint
from .checkpoint import PostProcessCheckpoint, PostProcessCheckpointEntry, PostProcessCheckpointPort
from .filesystem import FilesystemPostProcessCheckpointPort
from .in_memory import InMemoryPostProcessCheckpointPort

__all__ = [
    "PostProcessCheckpointEntry",
    "PostProcessCheckpoint",
    "PostProcessCheckpointPort",
    "InMemoryPostProcessCheckpointPort",
    "FilesystemPostProcessCheckpointPort",
    "checkpoint_entry_from_candidate",
    "restore_candidates_from_checkpoint",
]
