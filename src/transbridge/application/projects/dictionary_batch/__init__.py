# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Plugin-based batch collection into the personal translation library."""

from .models import BatchPair, BatchResult, BatchTarget, ScanResult
from .scan import scan_inputs
from .service import run_batch

__all__ = ["BatchPair", "BatchResult", "BatchTarget", "ScanResult", "run_batch", "scan_inputs"]
