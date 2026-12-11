# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run terminology alignment against captured inputs on a Qt worker thread."""

from PyQt6.QtCore import QRunnable

from transbridge.application.terminology.query_control import QueryCancellation, QueryCancelled
from transbridge.application.terminology_profiles.entry_projection import ProfileEntryInput


class AlignmentConsentRequired(RuntimeError):
    """A real cache miss needs the launch's choice before any model preparation."""


class PreviewAlignmentCancellation(QueryCancellation):
    def __init__(self, cancelled, closed):
        super().__init__()
        self._preview_cancelled, self._owner_closed = cancelled, closed

    @property
    def is_cancelled(self):
        return super().is_cancelled or self._preview_cancelled.is_set() or self._owner_closed.is_set()


class LazyAlignmentService:
    """Open model resources only if the rule pass actually requests decisions."""

    def __init__(self, prepare=None, *, require_consent=False):
        self._prepare = prepare
        self._require_consent = require_consent

    def resolve_many(self, requests, *, cancellation=None, progress=None):
        if not requests:
            return ()
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        if self._require_consent:
            raise AlignmentConsentRequired("规则与缓存无法确定部分术语位置，等待选择是否启用 AI。")
        from transbridge.bootstrap.terminology_alignment import prepare_alignment

        if cancellation is not None:
            cancellation.raise_if_cancelled()
        prepared = (self._prepare or prepare_alignment)()
        if cancellation is not None:
            cancellation.raise_if_cancelled()
        with prepared.open() as service:
            return service.resolve_many(requests, cancellation=cancellation, progress=progress)


class AlignmentPreviewCall(QRunnable):
    def __init__(
        self,
        generation,
        profile,
        base,
        chunks,
        source,
        prior,
        cancellation,
        signals,
        prepare=None,
        deferred=(),
        retry_uncertain=True,
        cache=None,
        allow_model=True,
        require_consent=False,
    ):
        super().__init__()
        self._generation, self._profile, self._base = generation, profile, base
        self._entries = tuple(entry for chunk in chunks for entry in chunk)
        self._source, self._prior, self._cancellation = source, prior, cancellation
        self._signals, self._prepare = signals, prepare
        self._deferred = deferred
        self._retry_uncertain = retry_uncertain
        self._cache = cache
        self._allow_model = allow_model
        self._require_consent = require_consent

    def run(self):
        result, error = None, None
        try:
            self._cancellation.raise_if_cancelled()
            from transbridge.application.terminology_profiles.profile_alignment import align_profile_entries

            entries = list(self._entries)
            for source in self._deferred:
                for entry in source:
                    self._cancellation.raise_if_cancelled()
                    entries.append(ProfileEntryInput.capture(entry))
            self._cancellation.raise_if_cancelled()
            result = align_profile_entries(
                tuple(entries),
                self._profile,
                self._base,
                source_profile=self._source,
                service=LazyAlignmentService(self._prepare, require_consent=self._require_consent),
                cancellation=self._cancellation,
                progress=self._progress,
                prior=self._prior,
                retry_uncertain=self._retry_uncertain,
                **({"cache": self._cache, "allow_model": self._allow_model} if self._cache is not None else {}),
            )
            self._cancellation.raise_if_cancelled()
        except QueryCancelled:
            return
        except Exception as exc:  # noqa: BLE001 - deliver provider and preparation failures to the owning preview
            error = exc
        if not self._cancellation.is_cancelled:
            self._signals.aligned.emit(self._generation, result, error)

    def _progress(self, completed, total):
        if not self._cancellation.is_cancelled:
            self._signals.progress.emit(self._generation, completed, total)
