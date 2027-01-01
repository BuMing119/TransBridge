# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep a small, text-free record of the review attached to a finished FOMOD."""

from dataclasses import dataclass, fields

from transbridge.application.fomod.coverage import coverage
from transbridge.application.fomod.review import ReviewReport, ReviewRow

_SCOPES = ("all", "plugins", "xml")
# The upstream messages can contain file names, paths and exception details.
# Only fixed categories may reach the release preview and its saved record.
_NOTICES = {
    "请先安装原版 Mod。": ("请先安装原 MOD。",),
    "有旧插件无法读取，已跳过旧译。": ("已跳过无法读取的旧插件",),
    "部分旧插件的版本或内容无法核对。": ("旧译包与原包版本不一致", "旧原包与译包记录无法一一对应"),
    "部分安装界面的旧译未能沿用。": ("有多个历史文件，已跳过旧译", "历史文件无法读取，已跳过"),
    "安装界面的旧译和原版版本不同。": ("旧译包与旧原包版本不同，安装界面旧译需要确认",),
    "部分预览图无法读取。": ("无法读取预览图",),
    "还有其他提示，请查看安装包的审校结果。": ("",),
}


@dataclass(frozen=True, slots=True)
class FomodCoverage:
    """Failed translations are included in the untranslated count."""

    total: int
    translated: int
    kept: int
    untranslated: int
    failed: int

    def __post_init__(self) -> None:
        counts = (self.total, self.translated, self.kept, self.untranslated, self.failed)
        if any(type(n) is not int or n < 0 for n in counts):
            raise ValueError("安装包的翻译条数必须是非负整数。")
        if self.total != self.translated + self.kept + self.untranslated or self.failed > self.untranslated:
            raise ValueError("安装包的翻译条数不一致。")


@dataclass(frozen=True, slots=True)
class FomodSummary:
    scope: str
    plugins: FomodCoverage
    xml: FomodCoverage
    notices: tuple[str, ...] = ()
    partial: bool = False

    def __post_init__(self) -> None:
        if self.scope not in _SCOPES or type(self.partial) is not bool:
            raise ValueError("安装包的汉化范围或完成状态无效。")
        if not isinstance(self.plugins, FomodCoverage) or not isinstance(self.xml, FomodCoverage):
            raise ValueError("安装包缺少翻译统计。")
        if (self.scope == "plugins" and self.xml.total) or (self.scope == "xml" and self.plugins.total):
            raise ValueError("翻译统计超出了安装包的汉化范围。")
        if (
            not isinstance(self.notices, tuple)
            or len(self.notices) > len(_NOTICES)
            or any(not isinstance(item, str) or item not in _NOTICES for item in self.notices)
            or len(set(self.notices)) != len(self.notices)
        ):
            raise ValueError("安装包的审校提示无效。")

    @property
    def untranslated(self) -> int:
        return self.plugins.untranslated + self.xml.untranslated

    @property
    def failed(self) -> int:
        return self.plugins.failed + self.xml.failed


def _resolved(row: ReviewRow) -> bool:
    if not isinstance(row, ReviewRow) or not isinstance(row.source, str) or row.needs_review:
        return False
    if row.kind == "pair":
        if row.source == "keep":
            return row.translation == ""
        return (
            row.source == "manual"
            and isinstance(row.translation, str)
            and bool(row.translation.strip())
            and isinstance(row.candidates, tuple)
            and row.translation in row.candidates
        )
    return row.kind in ("plugin", "xml") and row.source in {
        "old",
        "history",
        "dictionary",
        "ai",
        "manual",
        "keep",
        "failed",
        "pending",
        "skipped",
    }


def _counts(review: ReviewReport, kind: str) -> FomodCoverage:
    counts = coverage(review, kind)
    translated = counts["total"] - counts["keep"] - counts["pending"]
    return FomodCoverage(counts["total"], translated, counts["keep"], counts["pending"], counts["failed"])


def _notice(message: str) -> str:
    return next(label for label, fragments in _NOTICES.items() if any(part in message for part in fragments))


def build_summary(review: ReviewReport, *, partial: bool = False) -> FomodSummary | None:
    """Summarize approved work only. The caller verifies the finished archive separately."""
    if (
        not isinstance(review, ReviewReport)
        or review.status != "published"
        or review.scope not in _SCOPES
        or type(partial) is not bool
        or not isinstance(review.rows, tuple)
        or not all(_resolved(row) for row in review.rows)
        or not isinstance(review.notices, tuple)
        or not all(isinstance(item, str) for item in review.notices)
    ):
        return None
    empty = FomodCoverage(0, 0, 0, 0, 0)
    return FomodSummary(
        scope=review.scope,
        plugins=_counts(review, "plugin") if review.scope != "xml" else empty,
        xml=_counts(review, "xml") if review.scope != "plugins" else empty,
        notices=tuple(dict.fromkeys(_notice(message) for message in review.notices)),
        partial=partial,
    )


def _read_counts(data: dict) -> FomodCoverage:
    if not isinstance(data, dict) or data.keys() != {field.name for field in fields(FomodCoverage)}:
        raise ValueError("安装包的翻译统计格式无效。")
    return FomodCoverage(**data)


def from_dict(data: dict) -> FomodSummary:
    """Read the exact local record shape without accepting free text or extra fields."""
    if not isinstance(data, dict) or data.keys() != {field.name for field in fields(FomodSummary)}:
        raise ValueError("安装包的审校记录格式无效。")
    notices = data["notices"]
    if not isinstance(notices, (tuple, list)) or len(notices) > len(_NOTICES):
        raise ValueError("安装包的审校提示无效。")
    return FomodSummary(
        scope=data["scope"],
        plugins=_read_counts(data["plugins"]),
        xml=_read_counts(data["xml"]),
        notices=tuple(notices),
        partial=data["partial"],
    )
