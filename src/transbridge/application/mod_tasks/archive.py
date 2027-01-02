# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Archive actions for the workbench, using the desktop file and FOMOD policies."""

from contextlib import contextmanager, nullcontext
import filecmp
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from transbridge.fileops.archive import ArchiveCapabilityError, ArchiveExtractionError, ArchiveExtractor, pack
from transbridge.fileops.archive_policy import ArchiveBudget, ArchivePolicy, ArchivePolicyError
from transbridge.fileops.differ import diff_directories, normalize_root
from transbridge.fileops.filter_rules import FilterRules, filter_files
from transbridge.fomod.xml_fidelity import FomodXmlError, find_fomod_xml_files, parse_fomod_xml

from .paths import absolute_path, reject_link
from .types import Action, Result, TaskError

_PATH = {"type": "string", "minLength": 1, "maxLength": 4096, "description": "Absolute local path."}
_MEMBER = {"type": "string", "minLength": 1, "maxLength": 4096}
_LIMIT = 50
_PACK_FORMATS = ["zip", "7z"]
_CATEGORIES = ["added", "removed", "changed", "unchanged", "hash_reused", "hash_reprocessed", "kept", "stripped"]

ACTIONS: dict[str, Action] = {
    "archive.extract": Action(
        "Extract a ZIP, 7z or RAR archive into a new directory. Set reuse_empty to allow an existing empty directory.",
        {"archive_path": _PATH, "dest_dir": _PATH, "reuse_empty": {"type": "boolean", "default": False}},
        ("archive_path", "dest_dir"),
        inputs=("archive_path",),
        outputs=("dest_dir",),
    ),
    "archive.pack": Action(
        "Pack a directory outside the source directory. Infer ZIP or 7z from archive_path when fmt is omitted. "
        "Set overwrite to back up and replace an existing file, returning its backup_path.",
        {
            "src_dir": _PATH,
            "archive_path": _PATH,
            "fmt": {"type": "string", "enum": _PACK_FORMATS},
            "overwrite": {"type": "boolean", "default": False},
        },
        ("src_dir", "archive_path"),
        inputs=("src_dir",),
        outputs=("archive_path",),
    ),
    "archive.diff": Action(
        "Compare two extracted directories by relative path and file content. Return totals and up to "
        f"{_LIMIT} filenames per category. Read complete lists with archive.page.",
        {
            "old_dir": _PATH,
            "new_dir": _PATH,
            "skip_hash_exts": {
                "type": "array",
                "items": {"type": "string", "minLength": 1, "maxLength": 64},
                "maxItems": 256,
                "description": "Extensions to flag for review. Uses desktop defaults and still compares file contents.",
            },
        },
        ("old_dir", "new_dir"),
        write=False,
        inputs=("old_dir", "new_dir"),
    ),
    "archive.filter": Action(
        "Preview included and excluded archive paths without deleting files. Set fomod_dir to the extracted root "
        "to detect installer images referenced by FOMOD. Supply a custom rules file with rules_json. "
        f"Return up to {_LIMIT} filenames per category. Read complete lists with archive.page.",
        {
            "files": {"type": "array", "items": _MEMBER, "maxItems": ArchiveBudget().max_entries},
            "fomod_dir": _PATH,
            "rules_json": _PATH,
        },
        ("files",),
        write=False,
        inputs=("fomod_dir", "rules_json"),
    ),
    "archive.page": Action(
        "Read filenames from a completed archive.diff or archive.filter task. Follow next_offset until null.",
        {
            "task_id": {"type": "string", "minLength": 1},
            "category": {"type": "string", "enum": _CATEGORIES},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": _LIMIT},
        },
        ("task_id", "category"),
        write=False,
    ),
}


def _directory(value: str) -> Path:
    root = absolute_path(value)
    if not root.is_dir():
        raise TaskError("DIRECTORY_REQUIRED", "请选择已存在的目录。")
    return root


def _checked_tree(run, value: str, *, comparing: bool = False) -> Path:
    root = _directory(value)
    # The desktop differ infers a package root from parent metadata. Never widen the requested scope.
    if comparing and normalize_root(str(root)) != root:
        raise TaskError("ARCHIVE_ROOT_REQUIRED", "请直接指定要对比的 FOMOD 解包根目录。")

    def fail(exc):
        raise exc

    for directory, folders, files in root.walk(on_error=fail):
        run.check()
        for name in folders:
            reject_link(directory / name)
        for name in files:
            path = directory / name
            reject_link(path)
            if not path.is_file():
                raise TaskError("ARCHIVE_MEMBER_SPECIAL", "目录中含有特殊文件，请只保留普通文件。")
    return root


def _publish_new(staged: Path, target: Path):
    if absolute_path(target).exists():
        raise FileExistsError
    if os.name != "nt" and staged.is_file():
        target.hardlink_to(staged)
    else:
        staged.rename(target)


@contextmanager
def _new_output(run, target: Path):
    if target.exists():
        raise FileExistsError
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".tb_archive_") as workspace:
        staged = Path(workspace) / target.name
        yield staged
        run.check()
        _publish_new(staged, target)


def _stamp(target: Path) -> tuple[int, ...] | None:
    if not absolute_path(target).is_file():
        return None
    info = target.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def _pack_output(run, target: Path, *, overwrite: bool):
    if not overwrite or not target.exists():
        with _new_output(run, target) as staged:
            yield staged, None
        return
    original = _stamp(target)
    if original is None:
        raise FileExistsError
    backup = target.with_name(f".{target.name}.{uuid4().hex}.bak")
    with TemporaryDirectory(dir=target.parent, prefix=".tb_archive_") as workspace:
        saved = Path(workspace) / "original"
        staged = Path(workspace) / target.name
        shutil.copy2(target, saved)
        run.check()
        yield staged, backup
        run.check()
        # Compare actual bytes too, since an in-place edit may preserve both size and timestamp.
        if _stamp(target) != original or not filecmp.cmp(target, saved, shallow=False):
            raise TaskError("ARCHIVE_CHANGED", "原压缩包在打包期间发生变化，请核对后重试。")
        run.check()
        _publish_new(saved, backup)
        if _stamp(target) != original:
            raise TaskError("ARCHIVE_CHANGED", f"原压缩包在备份期间发生变化，未覆盖。备份位于 {backup}")
        try:
            staged.replace(target)
        except OSError as exc:
            raise TaskError("ARCHIVE_FILE_ERROR", f"无法替换原压缩包，请检查占用和权限。备份位于 {backup}") from exc


class _Progress:
    def __init__(self, run):
        self.run = run
        self.percent = -1

    @property
    def is_cancelled(self):
        return self.run.cancelled()

    def update(self, completed, total):
        percent = completed * 100 // total
        if self.percent != percent:
            self.percent = percent
            self.run.progress(f"正在处理压缩包 {completed}/{total}")


def _extract(run, params: dict) -> Result:
    archive = absolute_path(params["archive_path"])
    if not archive.is_file():
        raise TaskError("ARCHIVE_REQUIRED", "请选择要解包的压缩文件。")
    target = absolute_path(params["dest_dir"])
    progress = _Progress(run)
    # The extractor stages and validates the whole archive before removing a still-empty destination.
    reuse = params.get("reuse_empty") is True and target.exists()
    with nullcontext(target) if reuse else _new_output(run, target) as staged:
        result = ArchiveExtractor().extract(archive, staged, progress=progress.update, cancellation=progress)
    return Result({"dest_dir": str(target), "extracted_count": result.extracted_count})


def _pack(run, params: dict) -> Result:
    source = _checked_tree(run, params["src_dir"])
    target = absolute_path(params["archive_path"])
    suffix = target.suffix.casefold().removeprefix(".")
    fmt = params.get("fmt", suffix)
    if target.resolve().is_relative_to(source.resolve()):
        raise TaskError("ARCHIVE_PATH_UNSAFE", "请把压缩包保存到源目录外。")
    if fmt not in _PACK_FORMATS or suffix != fmt:
        raise TaskError("ARCHIVE_FORMAT_MISMATCH", "压缩包扩展名须为 .zip 或 .7z，并与指定的打包格式一致。")
    progress = _Progress(run)
    with _pack_output(run, target, overwrite=params.get("overwrite") is True) as (staged, backup):
        pack(str(source), str(staged), fmt=fmt, progress=progress.update, cancellation=progress)
    data = {"archive_path": str(target)}
    if backup is not None:
        data["backup_path"] = str(backup)
    return Result(data)


def _preview(data: dict) -> Result:
    full = {}
    for key, names in data.items():
        if not isinstance(names, list):
            continue
        page = []
        remaining = 4096
        for name in names[:_LIMIT]:
            remaining -= len(name)
            if remaining < 0:
                break
            page.append(name)
        if len(names) != len(page):
            full[key] = names
        data[key] = page
    # Only large snapshots occupy one of the queue's bounded private preview slots.
    return Result({**data, "truncated": bool(full)}, private=full, cleanup=full.clear if full else None)


def _page(run, params: dict) -> Result:
    result = run.previous(params["task_id"], "archive.diff", "archive.filter")
    category = params["category"]
    names = result.private.get(category, result.data.get(category))
    if not isinstance(names, list):
        raise TaskError("INVALID_ARGUMENT", "请使用该归档任务返回的文件列表类别。")
    offset = int(params.get("offset", 0))
    limit = int(params.get("limit", _LIMIT))
    rows = []
    remaining = 512 * 1024  # Leave room for the task envelope even with long, escaped Unicode paths.
    for name in names[offset : offset + limit]:
        remaining -= len(json.dumps(name, ensure_ascii=False).encode("utf-8")) + 2
        if remaining < 0:
            break
        rows.append(name)
    end = offset + len(rows)
    return Result({"rows": rows, "total": len(names), "next_offset": end if end < len(names) else None})


def _diff(run, params: dict) -> Result:
    old = _checked_tree(run, params["old_dir"], comparing=True)
    new = _checked_tree(run, params["new_dir"], comparing=True)
    skip = set(params["skip_hash_exts"]) if "skip_hash_exts" in params else FilterRules().strip_exts
    result = diff_directories(str(old), str(new), skip_hash_exts=skip)
    run.check()
    return _preview(result.to_dict())


def _filter(run, params: dict) -> Result:
    files = [ArchivePolicy.normalize_member_name(name) for name in params["files"]]
    references = []
    if "fomod_dir" in params:
        root = _directory(params["fomod_dir"])
        for path in find_fomod_xml_files(root):
            run.check()
            xml = absolute_path(path)
            references.extend(parse_fomod_xml(xml.read_bytes()).resource_references)
    rules_path = absolute_path(params["rules_json"]) if "rules_json" in params else None
    if rules_path and not rules_path.is_file():
        raise TaskError("FILTER_RULES_INVALID", "请选择已存在的 JSON 过滤规则文件。")
    try:
        rules = FilterRules.from_json(str(rules_path)) if rules_path else FilterRules()
        kept, stripped = filter_files(files, rules, references=references)
    except (ValueError, TypeError, AttributeError) as exc:
        raise TaskError("FILTER_RULES_INVALID", "无法读取过滤规则，请检查 JSON 内容和范围。") from exc
    run.check()
    return _preview({"kept": kept, "stripped": stripped, "summary": {"kept": len(kept), "stripped": len(stripped)}})


def execute(run, action: str, params: dict) -> Result:
    run.check()
    try:
        if action == "archive.extract":
            return _extract(run, params)
        if action == "archive.pack":
            return _pack(run, params)
        if action == "archive.diff":
            return _diff(run, params)
        if action == "archive.filter":
            return _filter(run, params)
        if action == "archive.page":
            return _page(run, params)
        raise TaskError("UNKNOWN_ACTION", "无法识别这项压缩包操作。")
    except ArchivePolicyError as exc:
        raise TaskError(exc.diagnostic.code, "包内路径不安全或解包超出限制，请检查文件列表和大小。") from exc
    except ArchiveExtractionError as exc:
        run.check()
        if exc.code == "ARCHIVE_DESTINATION_NOT_EMPTY":
            raise TaskError(exc.code, "解包目标目录已有文件，请选择空目录或新目录。") from exc
        if exc.code == "ARCHIVE_DESTINATION_EXISTS":
            raise TaskError(exc.code, "解包位置已有同名文件，请另选新目录。") from exc
        raise TaskError(exc.code, "压缩包处理失败，请检查压缩包是否完整。") from exc
    except ArchiveCapabilityError as exc:
        raise TaskError("ARCHIVE_FORMAT_UNAVAILABLE", "当前环境无法处理该压缩格式，请改用 ZIP。") from exc
    except FomodXmlError as exc:
        raise TaskError(exc.code, "无法读取 FOMOD 安装配置，请检查 XML 文件。") from exc
    except FileExistsError as exc:
        raise TaskError("ARCHIVE_DESTINATION_EXISTS", "输出位置已存在，请另选新文件或新目录。") from exc
    except OSError as exc:
        raise TaskError("ARCHIVE_FILE_ERROR", "无法访问文件，请检查路径、读写权限和可用空间。") from exc
