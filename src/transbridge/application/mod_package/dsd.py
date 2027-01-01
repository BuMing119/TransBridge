# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare DSD patches relative to Skyrim's Data directory, without shipping the plugin."""

from collections.abc import Mapping
import json
from pathlib import Path
import re

from transbridge.application.io.migration_entry import dsd_record_key
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.fileops.archive_policy import ArchivePolicy, ArchivePolicyError

from .manifest import PackageMember
from .validation import PLUGIN_SUFFIXES, PackageError

DSD_DIRECTORY = "SKSE/Plugins/DynamicStringDistributor"


def _plugin_name(name: str) -> str:
    if not name or name != name.strip() or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise PackageError("请填写加载 DSD 补丁的插件文件名，例如 Demo.esp。")
    if Path(name).suffix.lower() not in PLUGIN_SUFFIXES:
        raise PackageError("DSD 插件名需要包含 .esp、.esm 或 .esl 扩展名。")
    try:
        return ArchivePolicy.normalize_member_name(name)
    except ArchivePolicyError as exc:
        raise PackageError("无法用这个插件名创建 DSD 文件夹。请检查插件文件名。") from exc


def dsd_member(
    path: Path,
    plugin_name: str,
    *,
    source_id: str = "",
    variant_id: str = "",
    scheme_id: str = "",
    project_id: str = "",
    artifact_sha256: str = "",
    variant_revision: int | None = None,
    scheme_revision: str = "",
) -> PackageMember:
    """The activation plugin may override records from several masters. Never infer it from form_id."""
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise PackageError("请选择已导出的 DSD JSON 文件。")
    return PackageMember(
        path,
        f"{DSD_DIRECTORY}/{_plugin_name(plugin_name)}/{path.name}",
        source_id=source_id,
        variant_id=variant_id,
        scheme_id=scheme_id,
        kind="dsd",
        project_id=project_id,
        artifact_sha256=artifact_sha256,
        variant_revision=variant_revision,
        scheme_revision=scheme_revision,
    )


def dsd_member_from_outcome(outcome: Mapping[str, object], *, plugin_name: str = "") -> PackageMember:
    """Keep the original output digest so manifest creation can reject a replaced JSON."""
    receipt = outcome.get("dsd")
    if outcome.get("status") != "succeeded" or not isinstance(receipt, Mapping):
        raise PackageError("所选文件未能导出为 DSD 补丁。请先重新导出 DSD JSON。")
    path = outcome.get("object_ref")
    digest = receipt.get("artifact_sha256")
    if not isinstance(path, str) or not path or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise PackageError("无法确认这份 DSD 补丁是否与导出时相同。请重新导出。")
    activation = receipt.get("plugin_name", "")
    if plugin_name and activation and plugin_name.casefold() != activation.casefold():
        raise PackageError(f"这份 DSD 补丁是从「{activation}」导出的。请填写该插件名。")
    return dsd_member(
        Path(path),
        activation or plugin_name,
        source_id=receipt.get("source_id", ""),
        variant_id=receipt.get("variant_id", ""),
        scheme_id=receipt.get("scheme_id", ""),
        project_id=receipt.get("project_id", ""),
        artifact_sha256=digest,
        variant_revision=receipt.get("variant_revision"),
        scheme_revision=receipt.get("scheme_revision", ""),
    )


def _validate_record(record: object) -> None:
    if not isinstance(record, dict) or not {"form_id", "type", "string"} <= record.keys():
        raise PackageError("缺少插件记录、文本类型或译文。请选择导出的 DSD JSON。")
    entry = TranslationEntry.from_dsd_dict(record)
    key = dsd_record_key(entry)
    if key is None:
        raise PackageError("无法确定原插件中的对应记录。请从原插件重新导出。")
    _plugin_name(key.form.partition("|")[2])
    if not re.fullmatch(r"[A-Z0-9_]{4} [A-Z0-9_]{4}", key.field):
        raise PackageError("无法识别文本类型。请从原插件重新导出。")
    if key.field == "GMST DATA" and not entry.editor_id.strip():
        raise PackageError("游戏设置缺少编辑器标识。请从原插件重新导出。")
    requires_index = key.field in entry.DSD_INDEX_TYPES or (key.field == "QUST CNAM" and not entry.original)
    if requires_index and "index" not in record:
        raise PackageError("缺少文本序号，无法确定要替换哪一句。请从原插件重新导出。")
    if entry.to_dsd_dict() != record:
        raise PackageError("含有不支持的内容。请从原插件或原始 DSD 补丁重新导出。")


def _unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise PackageError("DSD 补丁里有重复项，无法判断该用哪一项。请重新导出。")
    return record


def validate_dsd_member(path: Path, relative_path: str) -> None:
    """Check the exact JSON to be shipped, even for an explicitly selected local file."""
    parts = relative_path.split("/")
    if len(parts) != 5 or "/".join(parts[:3]) != DSD_DIRECTORY:
        raise PackageError("DSD 补丁的安装位置不正确。请检查插件名并重新选择补丁。")
    if parts[-1] != path.name or path.suffix.lower() != ".json":
        raise PackageError(f"DSD 补丁的文件名与「{path.name}」不同。请重新选择 JSON 文件。")
    _plugin_name(parts[-2])
    try:
        records = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_fields)
    except PackageError:
        raise
    except OSError as exc:
        raise PackageError(f"无法打开 DSD 补丁「{path.name}」。请检查文件位置和读取权限。") from exc
    except (ValueError, RecursionError) as exc:
        raise PackageError(f"无法读取「{path.name}」。请重新导出 UTF-8 编码的 DSD JSON。") from exc
    if not isinstance(records, list) or not records:
        raise PackageError(f"「{path.name}」里没有可用的 DSD 词条。请检查译文后重新导出补丁。")
    for index, record in enumerate(records, 1):
        try:
            _validate_record(record)
        except PackageError as exc:
            raise PackageError(f"DSD 补丁「{path.name}」第 {index} 条有误。{exc}") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise PackageError(f"DSD 补丁「{path.name}」第 {index} 条格式有误。请检查这条译文并重新导出。") from exc
