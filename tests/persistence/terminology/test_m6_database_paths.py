"""Exercise terminology SQLite connections under real temporary project roots."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3

import pytest

from tests.path_fixtures import deep_directory
from transbridge.filesystem_paths import extended_path, sqlite_uri
from transbridge.persistence.terminology import (
    StorageMode,
    TerminologyConnectionFactory,
    TerminologyPaths,
    TerminologyStorageReadOnlyError,
)
from transbridge.persistence.terminology.schema import SCHEMA_VERSION
from transbridge.persistence.v2.models import PathBoundaryError


@pytest.mark.parametrize(
    ("root_length", "prefix"),
    [
        (0, ""),
        pytest.param(187, "", id="254-chars"),
        pytest.param(197, "", id="264-chars"),
        pytest.param(171, "🌟" * 24, id="238-chars-262-utf16-units"),
        (270, ""),
    ],
)
def test_terminology_database_create_reopen_and_read_only(tmp_path: Path, root_length: int, prefix: str) -> None:
    root = deep_directory(tmp_path / prefix, root_length)
    paths = TerminologyPaths(root)
    factory = TerminologyConnectionFactory(paths)
    database = paths.database("project")

    created = factory.open("project")
    with closing(created.connection) as db:
        assert created.state.mode is StorageMode.CREATE
        assert created.path == database
        db.execute("CREATE TABLE sentinel(value TEXT)")
        db.execute("INSERT INTO sentinel VALUES ('初始')")
    assert extended_path(database).is_file()

    reopened = factory.open("project")
    with closing(reopened.connection) as db:
        assert reopened.state.mode is StorageMode.READ_WRITE
        assert db.execute("SELECT value FROM sentinel").fetchone()[0] == "初始"
        db.execute("UPDATE sentinel SET value = '已更新'")

    reader = TerminologyConnectionFactory(TerminologyPaths(extended_path(root, force=True)))
    opened = reader.open("project", writable=False)
    with closing(opened.connection) as db:
        assert opened.state.mode is StorageMode.READ_ONLY
        assert db.execute("SELECT value FROM sentinel").fetchone()[0] == "已更新"
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM sentinel")


@pytest.mark.skipif(os.name != "nt", reason="Windows drive and UNC syntax")
@pytest.mark.parametrize(
    ("root", "extended_root"),
    [("C:\\", "\\\\?\\C:\\"), ("\\\\server\\share\\", "\\\\?\\UNC\\server\\share\\")],
)
def test_windows_extended_path_threshold_counts_utf16_units(root: str, extended_root: str) -> None:
    # Pure path conversion only. No UNC share is accessed.
    short = Path(root) / ("🌟" * 24 + "x" * (239 - len(root) - 48))
    long = Path(f"{short}x")
    assert extended_path(short) == short
    assert extended_path(short, force=True) == Path(extended_root) / short.name
    expected = Path(extended_root) / long.name
    assert extended_path(long) == expected
    assert extended_path(expected) == expected


def test_missing_long_database_read_only_does_not_create_directories(tmp_path: Path) -> None:
    root = deep_directory(tmp_path, 270)
    factory = TerminologyConnectionFactory(TerminologyPaths(root))
    with pytest.raises(TerminologyStorageReadOnlyError, match="does not exist"):
        factory.open("project", writable=False)
    assert not extended_path(root).exists()


def test_long_database_directory_cannot_redirect_outside_root(tmp_path: Path) -> None:
    paths = TerminologyPaths(deep_directory(tmp_path, 270))
    link = extended_path(paths.database("project").parent)
    link.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    if os.name == "nt":
        import _winapi

        try:
            _winapi.CreateJunction(str(outside), str(link))
        except PermissionError as exc:
            pytest.skip(f"Junction creation is unavailable: {exc}")
    else:
        link.symlink_to(outside, target_is_directory=True)

    try:
        with pytest.raises(PathBoundaryError):
            TerminologyConnectionFactory(paths).open("project")
        assert not list(outside.iterdir())
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()


def test_long_database_migration_preserves_readable_backup(tmp_path: Path) -> None:
    paths = TerminologyPaths(deep_directory(tmp_path, 197))
    database = paths.database("project")
    extended_path(database).parent.mkdir(parents=True)
    with closing(sqlite3.connect(sqlite_uri(database), uri=True)) as legacy, legacy:
        legacy.execute("CREATE TABLE sentinel(value TEXT)")
        legacy.execute("INSERT INTO sentinel VALUES ('旧库')")

    migrated = TerminologyConnectionFactory(paths).open("project")
    with closing(migrated.connection) as db:
        assert migrated.state.schema_version == SCHEMA_VERSION
        assert db.execute("SELECT value FROM sentinel").fetchone()[0] == "旧库"
        backup = Path(db.execute("SELECT backup_path FROM migration_history").fetchone()[0])

    assert backup.parent == paths.backup_directory("project")
    with closing(sqlite3.connect(sqlite_uri(backup, mode="ro"), uri=True)) as original:
        assert original.execute("PRAGMA user_version").fetchone()[0] == 0
        assert original.execute("SELECT value FROM sentinel").fetchone()[0] == "旧库"
