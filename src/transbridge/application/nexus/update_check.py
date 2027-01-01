# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compare evidence within one Nexus file chain, independently of display names."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re

from .contracts import FileVersion


@dataclass(frozen=True, slots=True)
class ChainStatus:
    status: str
    latest: FileVersion | None
    reason: str = ""


def _position(version: FileVersion) -> Decimal:
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", version.position):
        raise ValueError("Missing or invalid chain position")
    return Decimal(version.position)


def _ordered(versions: tuple[FileVersion, ...]) -> tuple[FileVersion, ...]:
    if len(versions) == 1:
        return versions
    positions = [_position(version) for version in versions]
    if len(set(positions)) != len(positions):
        raise ValueError("Conflicting positions")
    return tuple(version for _, version in sorted(zip(positions, versions, strict=True)))


def _later(current: FileVersion, previous: FileVersion) -> bool:
    if not current.uploaded_at and not previous.uploaded_at:
        return True
    try:
        return datetime.fromisoformat(current.uploaded_at) > datetime.fromisoformat(previous.uploaded_at)
    except (TypeError, ValueError):
        # An absent timestamp on one side, mixed offsets or malformed dates
        # cannot corroborate a successor (files can be moved within a chain).
        return False


def compare_chain(
    file_id: str,
    versions: tuple[FileVersion, ...],
    *,
    version_id: str = "",
    version: str = "",
    previous_head: str = "",
) -> ChainStatus:
    """Require a surviving baseline, a unique order and corroborating upload dates.

    The service can insert historical versions and move existing ones. A
    disappeared or reordered head needs verification even if a remaining
    version happens to equal the project's original adaptation.
    """
    if not versions:
        return ChainStatus("待核实", None, "这个文件还没有可用的版本。")
    if not file_id or any(item.file_id != file_id or not item.version_id or not item.version for item in versions):
        return ChainStatus("待核实", None, "文件或版本对不上，请到官网查看。")
    if len({item.version_id for item in versions}) != len(versions):
        return ChainStatus("待核实", None, "版本列表中有重复项，请稍后重试。")
    try:
        ordered = _ordered(versions)
    except (TypeError, ValueError, InvalidOperation):
        return ChainStatus("待核实", None, "无法判断哪个版本更新，请到官网查看。")
    latest = ordered[-1]
    by_id = {item.version_id: item for item in ordered}
    if latest.category in {"archived", "removed", "old_version", "unknown"}:
        return ChainStatus("待核实", latest, "最新版本可能已归档或移除，请到官网查看。")
    if previous_head and previous_head != latest.version_id:
        previous = by_id.get(previous_head)
        if previous is None or not _later(latest, previous):
            return ChainStatus("待核实", latest, "上次看到的版本已不在列表中，或作者换回了旧版。")
    if any(not _later(latest, item) for item in ordered[:-1]):
        return ChainStatus("待核实", latest, "上传时间和版本顺序对不上，请到官网查看。")
    if not version_id:
        return ChainStatus("未确认", latest, "请确认你汉化的是哪一版。")
    base = by_id.get(version_id)
    if base is None or not version or base.version != version:
        return ChainStatus("待核实", latest, "找不到之前确认的版本，请检查文件和版本号。")
    if latest.version_id == version_id:
        return ChainStatus("已适配", latest)
    if any(item.version == latest.version for item in ordered[:-1]):
        return ChainStatus("待核实", latest, "作者重新上传了同一版本号的文件，请对比内容。")
    return ChainStatus("有更新", latest)
