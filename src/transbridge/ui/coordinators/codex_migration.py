# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Copy a project's original Codex workspace into an unpublished, empty directory."""

from pathlib import Path
import shutil
import stat

from transbridge.filesystem_paths import extended_path


def _is_directory(path: Path) -> bool:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"旧工作区含有链接或联接点，请手动检查后重试。\n{path}")
    if stat.S_ISDIR(metadata.st_mode):
        return True
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError(f"旧工作区含有硬链接或特殊文件，请手动检查后重试。\n{path}")
    return False


def copy_legacy_workspace(root: Path, project_id: str, destination: Path) -> None:
    """Preserve the original directory, including user-edited guides and custom files."""
    segment = project_id.encode().hex()
    if not segment or len(segment) > 240:
        return
    source = extended_path(root / "Codex" / f"project-{segment}", force=True)
    # Check ancestors top-down before inspecting anything inside a potential junction.
    for folder in (*reversed(source.parents), source):
        try:
            if not _is_directory(folder):
                raise ValueError(f"旧工作区路径被文件占用，请手动检查后重试。\n{folder}")
        except FileNotFoundError:
            return

    destination = extended_path(destination.resolve(strict=True), force=True)
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("新旧工作区路径重叠，请检查文档目录的位置。")
    pending = [(source, destination)]
    while pending:
        current, target = pending.pop()
        for item in current.iterdir():
            copy = target / item.name
            if _is_directory(item):
                copy.mkdir()
                pending.append((item, copy))
            else:
                with item.open("rb") as reader, copy.open("xb") as writer:
                    shutil.copyfileobj(reader, writer)
                shutil.copystat(item, copy)
