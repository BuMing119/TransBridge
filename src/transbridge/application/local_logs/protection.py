# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Direct, unlinked local log paths and process-scoped group leases."""

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import stat

LOCK_NAME = ".transbridge-lock"
READERS_NAME = ".transbridge-readers"


def _plain_stat(path: Path) -> os.stat_result:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("日志路径不能指向链接。", path)
    return metadata


def plain_file(path: Path) -> os.stat_result:
    metadata = _plain_stat(path)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise OSError("日志路径不是独立文件。", path)
    return metadata


def check_directory(root: Path, directory: Path, *, create: bool = False) -> None:
    parts = directory.relative_to(root).parts
    if ".." in parts:
        raise ValueError("日志路径超出指定范围。")
    current = root
    for part in ("", *parts):
        current /= part
        if create:
            current.mkdir(exist_ok=True)
        if not stat.S_ISDIR(_plain_stat(current).st_mode):
            raise NotADirectoryError(current)


@contextmanager
def _lock(path: Path, *, exclusive: bool) -> Iterator[None]:
    plain_file(path)
    if os.name == "nt":
        import _winapi

        share_read, open_existing, normal = 1, 3, 0x80
        handle = _winapi.CreateFile(
            str(path), _winapi.GENERIC_READ, 0 if exclusive else share_read, 0, open_existing, normal, 0
        )
        try:
            yield
        finally:
            _winapi.CloseHandle(handle)
    else:
        import fcntl

        with path.open("rb") as stream:
            fcntl.flock(stream.fileno(), (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            if not os.path.samestat(plain_file(path), os.fstat(stream.fileno())):
                raise OSError("日志锁已被替换。", path)
            yield


@contextmanager
def group_lock(directory: Path, *, create: bool = True) -> Iterator[None]:
    """Keep the writer lease between appends. Process death releases it."""
    check_directory(directory, directory)
    if create:
        for name in (LOCK_NAME, READERS_NAME):
            try:
                (directory / name).touch(exist_ok=False)
            except FileExistsError:
                plain_file(directory / name)
    with _lock(directory / LOCK_NAME, exclusive=True):
        yield


@contextmanager
def read_lock(directory: Path, *, exclusive: bool = False) -> Iterator[None]:
    """Allow concurrent viewers during live writes, and exclude cleanup."""
    path = directory / READERS_NAME
    try:
        plain_file(path)
    except FileNotFoundError:
        if exclusive:
            raise
        yield  # Legacy viewers and recovery inputs never create lease files.
    else:
        with _lock(path, exclusive=exclusive):
            yield
