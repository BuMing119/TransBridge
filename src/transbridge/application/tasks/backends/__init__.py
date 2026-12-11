# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Framework-neutral execution backends.

Backends schedule and wait for callables. They never decide application task state.
"""

from .bounded_thread_pool import BoundedThreadPoolBackend
from .callback_thread import CallbackThreadBackend
from .contract import TaskBackend, WorkItem
from .thread_backend import ThreadBackend

__all__ = ["WorkItem", "TaskBackend", "ThreadBackend", "BoundedThreadPoolBackend", "CallbackThreadBackend"]
