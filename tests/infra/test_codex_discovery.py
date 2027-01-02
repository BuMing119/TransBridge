"""Codex desktop discovery in GUI and terminal environments."""

import os
from pathlib import Path

import pytest

from transbridge.infra.codex_app_server import discovery


def _install(directory: Path, name: str = "codex.exe") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    binary = directory / name
    binary.touch()
    binary.chmod(0o755)
    return binary


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setattr(discovery.sys, "platform", "win32")
    monkeypatch.setattr(discovery, "_windows_package_roots", lambda: ())
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    return tmp_path


@pytest.mark.parametrize("standalone_first", [True, False])
def test_desktop_path_priority(windows, monkeypatch, standalone_first):
    standalone = _install(windows / "programs/bin")
    bundled = _install(windows / "WindowsApps/OpenAI.Codex_new/app/resources")
    folders = [standalone.parent, bundled.parent] if standalone_first else [bundled.parent, standalone.parent]
    monkeypatch.setenv("PATH", os.pathsep.join(f'"{directory}"' for directory in folders))

    def denied():
        raise PermissionError("package query unavailable")

    monkeypatch.setattr(discovery, "_windows_package_roots", denied)
    assert discovery.cli_candidates() == (str(bundled), str(standalone))


def test_gui_discovers_registered_package_and_standalone_without_path(windows, monkeypatch):
    root = windows / "custom install location"
    bundled = _install(root / "app/resources")
    standalone = _install(windows / "Local/Programs/OpenAI/Codex/bin")
    monkeypatch.setattr(discovery, "_windows_package_roots", lambda: (windows / "stale", root))
    assert discovery.cli_candidates() == (str(bundled), str(standalone))
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (standalone.parent, bundled.parent, standalone.parent))))
    assert discovery.cli_candidates() == (str(bundled), str(standalone))


def test_falls_back_to_standalone_in_path_order_and_ignores_current_directory(windows, monkeypatch):
    project = windows / "untrusted"
    _install(project)
    _install(project / "bin")
    monkeypatch.chdir(project)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", "bin", str(project)]))
    assert discovery.cli_candidates() == ()

    first = _install(windows / "standalone-a")
    second = _install(windows / "standalone-b")
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (second.parent, project, first.parent))))
    assert discovery.cli_candidates() == (str(second), str(first))


def test_mac_desktop_bundle_precedes_standalone(tmp_path, monkeypatch):
    monkeypatch.setattr(discovery.sys, "platform", "darwin")
    monkeypatch.setattr(discovery, "_desktop_directories", lambda: ())
    standalone = _install(tmp_path / "bin", "codex")
    bundled = _install(tmp_path / "Codex.app/Contents/Resources", "codex")
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (standalone.parent, bundled.parent))))
    assert discovery.cli_candidates() == (str(bundled), str(standalone))
