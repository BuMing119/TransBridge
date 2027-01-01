# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One mutually exclusive coverage bucket per visible field."""

from collections import Counter

from .review import ReviewReport


def coverage(report: ReviewReport, kind: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for row in report.rows:
        if row.kind != kind:
            continue
        counts["total"] += 1
        if row.needs_review:
            counts["review"] += 1
        elif row.source == "keep":
            counts["keep"] += 1
        elif row.source in {"failed", "pending", "skipped"} or not row.translation:
            counts["pending"] += 1
            if row.source == "failed":
                counts["failed"] += 1
        else:
            counts[row.source] += 1
    return counts


def summary_text(report: ReviewReport | None) -> str:
    if report is None:
        return ""
    lines = [
        {
            "analysis": "预览完成，尚未生成安装包",
            "review": "请检查翻译结果，尚未生成安装包",
            "published": "已生成安装包",
        }[report.status]
    ]
    if report.diff:
        diff = dict(report.diff)
        changes = [
            f"{label} {diff[key]:,} 个"
            for key, label in (("added", "新增"), ("removed", "删除"), ("changed", "更改"))
            if diff.get(key)
        ]
        if changes:
            lines.append("文件变化    " + "    ".join(changes))
    for kind, title in (("plugin", "插件"), ("xml", "安装界面")):
        c = coverage(report, kind)
        if c["total"]:
            parts = [
                (c["old"] + c["history"], "沿用旧译"),
                (c["dictionary"], "词典"),
                (c["ai"], "AI 翻译"),
                (c["manual"], "手动确认"),
                (c["keep"], "保留原文"),
                (c["review"], "待确认"),
                (c["pending"], "未译"),
            ]
            summary = "   ".join(f"{label} {count:,}" for count, label in parts if count)
            if c["failed"]:
                summary += f"（含失败 {c['failed']:,} 条）"
            lines.append(f"{title} {c['total']:,} 条    {summary}")
    pairs = sum(r.kind == "pair" and r.needs_review for r in report.rows)
    if pairs:
        lines.append(f"还有 {pairs} 个插件需要选择旧版本")
    lines.extend(report.notices[:5])
    if len(report.notices) > 5:
        lines.append(f"另有 {len(report.notices) - 5} 项提示")
    return "\n".join(lines)
