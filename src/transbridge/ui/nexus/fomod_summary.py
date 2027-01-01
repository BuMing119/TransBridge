# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Show only the translation work captured when the FOMOD archive was produced."""

from transbridge.application.nexus.fomod import FomodCoverage, FomodSummary

_SCOPE = {"all": "插件和安装界面", "plugins": "仅插件", "xml": "仅安装界面"}


def package_brief(summary: FomodSummary) -> str:
    parts = ["FOMOD", _SCOPE[summary.scope]]
    if summary.untranslated:
        parts.append(f"未译 {summary.untranslated:,} 条")
    if summary.partial:
        parts.append("部分完成")
    elif summary.notices:
        parts.append(f"{len(summary.notices):,} 项提醒")
    return " · ".join(parts)


def _coverage(counts: FomodCoverage) -> str:
    if not counts.total:
        return "没有可翻译的文字"
    parts = [f"已翻译 {counts.translated:,} / {counts.total:,} 条"]
    if counts.kept:
        parts.append(f"保留原文 {counts.kept:,} 条")
    if counts.untranslated:
        failed = f"（含失败 {counts.failed:,} 条）" if counts.failed else ""
        parts.append(f"未译 {counts.untranslated:,} 条{failed}")
    return " · ".join(parts)


def coverage_rows(summary: FomodSummary) -> tuple[tuple[str, str], ...]:
    rows = [("汉化范围", f"FOMOD · {_SCOPE[summary.scope]}")]
    if summary.scope in {"all", "plugins"}:
        rows.append(("插件", _coverage(summary.plugins)))
    if summary.scope in {"all", "xml"}:
        rows.append(("安装界面", _coverage(summary.xml)))
    return tuple(rows)


def review_notices(summary: FomodSummary) -> tuple[str, ...]:
    if summary.partial:
        return ("安装包已生成，但有步骤未完成。", *summary.notices)
    return summary.notices
