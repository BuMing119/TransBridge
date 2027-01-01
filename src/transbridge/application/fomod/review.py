# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Per-run review decisions. The archive is never the owner of the editable text."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    key: str
    original: str
    action: str
    text: str = ""


@dataclass(frozen=True, slots=True)
class ReviewRow:
    key: str
    kind: str
    path: str
    original: str
    translation: str = ""
    source: str = "pending"
    reason: str = ""
    candidates: tuple[str, ...] = ()
    context: str = ""
    image: str = ""
    reference: str = ""
    identity: str = ""
    trusted: bool = True
    stage: int = 1
    native_form: str = ""
    previous_original: str = ""

    @property
    def needs_review(self) -> bool:
        return self.source in {"inferred", "changed", "conflict"}

    def decide(self, action: str, text: str = "") -> ReviewDecision:
        if action not in {"use", "keep", "translate"} or (action == "use" and not text.strip()):
            raise ValueError("请选择译文、保留原文或补翻")
        if self.kind == "pair" and (action == "translate" or (action == "use" and text not in self.candidates)):
            raise ValueError("请选择列出的旧插件或保留新版")
        return ReviewDecision(self.key, self.original, action, text)

    @property
    def reusable(self) -> bool:
        return (
            self.kind != "pair"
            and self.trusted
            and self.stage in {1, 3, 5}
            and self.source in {"manual", "old", "dictionary", "history"}
            and bool(self.original.strip() and self.translation.strip())
        )


@dataclass(frozen=True, slots=True)
class ReviewOptions:
    scope: str = "all"
    analyze_only: bool = False
    review_before_publish: bool = False
    decisions: tuple[ReviewDecision, ...] = ()
    baseline: tuple[ReviewRow, ...] = ()
    retry_failed: bool = False
    inputs: tuple[str, ...] = ()
    history: tuple[ReviewRow, ...] = ()

    def __post_init__(self):
        if self.scope not in {"all", "plugins", "xml"}:
            raise ValueError("未知的安装包输出范围")


@dataclass(frozen=True, slots=True)
class ReviewReport:
    rows: tuple[ReviewRow, ...] = ()
    files: tuple[dict, ...] = ()
    images: dict[str, bytes] = field(default_factory=dict, repr=False)
    status: str = "review"
    inputs: tuple[str, ...] = ()
    notices: tuple[str, ...] = ()
    scope: str = "all"
    diff: tuple[tuple[str, int], ...] = ()

    def resume(self, decisions=(), *, retry_failed=False) -> ReviewOptions:
        return ReviewOptions(
            scope=self.scope,
            decisions=tuple(decisions),
            baseline=self.rows,
            inputs=self.inputs,
            retry_failed=retry_failed,
            review_before_publish=retry_failed,
        )


class ReviewSession:
    """Collect results without waiting for a UI in the worker."""

    def __init__(self, options: ReviewOptions = ReviewOptions(), inputs: tuple[str, ...] = ()):
        if options.inputs and options.inputs != inputs:
            raise ValueError("安装包或语言已变化，请重新分析后再确认译文")
        self.options = options
        self.inputs = inputs
        self._writes: list[Callable[[], None]] = []
        self._requires_review = options.review_before_publish
        self._rows: dict[str, ReviewRow] = {}
        self._decisions = {d.key: d for d in options.decisions}
        self._baseline = {r.key: r for r in options.baseline}
        self._history: dict[tuple[str, str, str], list[ReviewRow]] = {}
        for row in options.history:
            if row.reusable and row.identity:
                self._history.setdefault((row.kind, row.path, row.identity), []).append(row)
        self._images: dict[str, bytes] = {}
        self._image_bytes = 0
        self.files: tuple[dict, ...] = ()
        self.notices: list[str] = []
        self.diff: tuple[tuple[str, int], ...] = ()

    def image(self, path: str, content: bytes) -> None:
        if path not in self._images and self._image_bytes + len(content) <= 16 * 1024 * 1024:
            self._images[path] = content
            self._image_bytes += len(content)

    def resolve(self, row: ReviewRow) -> ReviewRow:
        prior = self._baseline.get(row.key)
        if prior and (row.original, row.path, row.kind) != (prior.original, prior.path, prior.kind):
            raise ValueError("审校项来源已变化，请重新分析")
        decision = self._decisions.get(row.key)
        if decision:
            if decision.original != row.original:
                raise ValueError("审校项原文已变化，请重新分析")
            row.decide(decision.action, decision.text)
            if prior and prior.previous_original and not row.previous_original:
                # On resuming an update, the selected history lives in the review, not the new input.
                row = replace(row, previous_original=prior.previous_original, candidates=prior.candidates)
            if decision.action == "keep":
                return replace(row, source="keep", translation="")
            if decision.action == "translate":
                return replace(row, source="pending", translation="", candidates=())
            trusted = row.source != "inferred" or decision.text not in row.candidates
            return replace(row, source="manual", translation=decision.text, trusted=trusted)
        if prior and (self.options.retry_failed or prior.source != "pending"):
            if self.options.retry_failed and prior.source == "failed":
                return replace(row, source="pending", translation="")
            if prior.kind == "pair" and prior.source == "manual" and prior.translation not in row.candidates:
                raise ValueError("旧插件配对已失效")
            return prior
        history = self._history.get((row.kind, row.path, row.identity), [])
        if len(history) == 1 and row.source in {"pending", "inferred"}:
            old = history[0]
            if old.original == row.original:
                return replace(row, source="history", translation=old.translation, reason="已确认的历史译文")
            return replace(
                row,
                source="changed",
                previous_original=old.original,
                candidates=(old.translation,),
                reason="与历史原文不同",
            )
        return row

    def can_translate(self, row: ReviewRow) -> bool:
        if self.options.analyze_only or row.source not in {"pending", "changed"} or row.translation:
            return False
        prior = self._baseline.get(row.key)
        return not self.options.retry_failed or row.key in self._decisions or bool(prior and prior.source == "failed")

    def defer(self, write: Callable[[], None]) -> None:
        self._writes.append(write)

    def apply_to_staging(self) -> None:
        if not (self.options.analyze_only or self.needs_review):
            for write in self._writes:
                write()
        self._writes.clear()

    def add(self, row: ReviewRow) -> None:
        if row.key in self._rows:
            raise ValueError(f"重复的审校定位 {row.path}")
        self._requires_review |= row.needs_review
        self._rows[row.key] = row

    @property
    def needs_review(self) -> bool:
        return self._requires_review

    def report(self) -> ReviewReport:
        if self._decisions.keys() - self._rows.keys():
            raise ValueError("有未能定位的审校项，请重新分析")
        status = "analysis" if self.options.analyze_only else "review" if self.needs_review else "published"
        return ReviewReport(
            tuple(self._rows.values()),
            self.files,
            self._images,
            status,
            self.inputs,
            tuple(self.notices),
            self.options.scope,
            self.diff,
        )
