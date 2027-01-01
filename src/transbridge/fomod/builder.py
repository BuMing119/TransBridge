# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD 输出组装：复用 fileops/filter_rules.py 过滤侵权资源，复制保留文件。"""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import shutil

from transbridge.fileops import FilterAction, FilterDecision, FilterRules
from transbridge.fomod.output_references import plan_output, source_inventory


def assemble_output(
    src_dir: str,
    dest_dir: str,
    rules: FilterRules | None = None,
    *,
    decisions: tuple[FilterDecision, ...] | None = None,
) -> dict:
    """将 src_dir 组装到 dest_dir：过滤侵权资源 + 复制保留文件。

    返回 {"kept_count": int, "stripped_count": int, "dest_dir": str}。
    """
    src = Path(src_dir)
    dest = Path(dest_dir)
    inventory = source_inventory(src)
    if decisions is None:
        decisions = plan_output(src, inventory, rules or FilterRules(), "all").decisions
    return assemble_inventory(src, dest, inventory, decisions)


def assemble_inventory(
    src: Path, dest: Path, inventory: Mapping[str, int], decisions: tuple[FilterDecision, ...]
) -> dict:
    """Use the freshly verified BuildStage inventory without repeating classification or traversal."""
    if len(decisions) != len(inventory) or {item.path for item in decisions} != inventory.keys():
        raise ValueError("filter decisions do not match the current source manifest")
    kept = [item.path for item in decisions if item.action is FilterAction.KEEP]
    dest.mkdir(parents=True, exist_ok=True)

    for rel in kept:
        sp = src / rel
        dp = dest / rel
        dp.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(sp, dp)  # 优先硬链接（零 I/O）
        except OSError:
            shutil.copy2(sp, dp)  # 跨卷回退复制

    return {"kept_count": len(kept), "stripped_count": len(decisions) - len(kept), "dest_dir": str(dest)}
