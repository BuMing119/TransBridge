# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Archive actions for the workbench, using the desktop file and FOMOD policies."""

from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory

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

ACTIONS: dict[str, Action] = {
    "archive.extract": Action(
        "Extract a ZIP, 7z or RAR archive into a new directory and return the destination and file count.",
        {"archive_path": _PATH, "dest_dir": _PATH},
        ("archive_path", "dest_dir"),
        inputs=("archive_path",),
        outputs=("dest_dir",),
    ),
    "archive.pack": Action(
        "Pack a directory as ZIP (default) or 7z. Choose a new archive path outside the source directory.",
        {"src_dir": _PATH, "archive_path": _PATH, "fmt": {"type": "string", "enum": ["zip", "7z"], "default": "zip"}},
        ("src_dir", "archive_path"),
        inputs=("src_dir",),
        outputs=("archive_path",),
    ),
    "archive.diff": Action(
        "Compare two extracted directories by relative path and file content. Return totals and up to "
        f"{_LIMIT} filenames per category.",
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
        f"Return up to {_LIMIT} filenames per category.",
        {
            "files": {"type": "array", "items": _MEMBER, "maxItems": ArchiveBudget().max_entries},
            "fomod_dir": _PATH,
            "rules_json": _PATH,
        },
        ("files",),
        write=False,
        inputs=("fomod_dir", "rules_json"),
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


@contextmanager
def _new_output(run, target: Path):
    # The desktop backends may replace an existing file or empty folder. Publish only new outputs here.
    if target.exists():
        raise FileExistsError
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent, prefix=".tb_archive_") as workspace:
        staged = Path(workspace) / target.name
        yield staged
        run.check()
        if absolute_path(target).exists():
            raise FileExistsError
        if os.name != "nt" and staged.is_file():
            target.hardlink_to(staged)
        else:
            staged.rename(target)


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
    with _new_output(run, target) as staged:
        result = ArchiveExtractor().extract(archive, staged, progress=progress.update, cancellation=progress)
    return Result({"dest_dir": str(target), "extracted_count": result.extracted_count})


def _pack(run, params: dict) -> Result:
    source = _checked_tree(run, params["src_dir"])
    target = absolute_path(params["archive_path"])
    fmt = params.get("fmt", "zip")
    if target.resolve().is_relative_to(source.resolve()):
        raise TaskError("ARCHIVE_PATH_UNSAFE", "请把压缩包保存到源目录外。")
    if target.suffix.casefold() != f".{fmt}":
        raise TaskError("ARCHIVE_FORMAT_MISMATCH", "请让压缩包的文件扩展名与打包格式一致。")
    progress = _Progress(run)
    with _new_output(run, target) as staged:
        pack(str(source), str(staged), fmt=fmt, progress=progress.update, cancellation=progress)
    return Result({"archive_path": str(target)})


def _preview(data: dict) -> Result:
    truncated = False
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
        truncated |= len(names) != len(page)
        data[key] = page
    return Result({**data, "truncated": truncated})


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
        raise TaskError("UNKNOWN_ACTION", "无法识别这项压缩包操作。")
    except ArchivePolicyError as exc:
        raise TaskError(exc.diagnostic.code, "包内路径不安全或解包超出限制，请检查文件列表和大小。") from exc
    except ArchiveExtractionError as exc:
        run.check()
        raise TaskError(exc.code, "压缩包处理失败，请检查压缩包是否完整。") from exc
    except ArchiveCapabilityError as exc:
        raise TaskError("ARCHIVE_FORMAT_UNAVAILABLE", "当前环境无法处理该压缩格式，请改用 ZIP。") from exc
    except FomodXmlError as exc:
        raise TaskError(exc.code, "无法读取 FOMOD 安装配置，请检查 XML 文件。") from exc
    except FileExistsError as exc:
        raise TaskError("ARCHIVE_DESTINATION_EXISTS", "输出位置已存在，请另选新文件或新目录。") from exc
    except OSError as exc:
        raise TaskError("ARCHIVE_FILE_ERROR", "无法访问文件，请检查路径、读写权限和可用空间。") from exc
