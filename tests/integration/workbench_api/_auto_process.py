"""Private processes for the Windows cold-start test. Never discover an existing user window."""

import os
from pathlib import Path
import runpy
import socket
import sys
import traceback


def _offline(*_args, **_kwargs):
    raise AssertionError("This desktop fixture may not use the network")


def _gui(root):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    from transbridge.bootstrap import build_runtime
    from transbridge.config import paths
    from transbridge.config.llm import LLMConfig
    from transbridge.config.paratranz import ParatranzConfig
    from transbridge.config.paratranz_credentials import UnavailableCredentialStore
    from transbridge.ui import app
    from transbridge.ui.coordinators import codex_launch, project_coordinator
    from transbridge.ui.shell.window_lifecycle import WindowLifecycle

    (root / f"started-{os.getpid()}").touch()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    application = QApplication([])
    paths.default_data_path = lambda: root / "settings"
    codex_launch.documents_directory = lambda: root / "Documents"
    project_coordinator.workspace_path = lambda: root / "ws.json"
    WindowLifecycle.restore_state = lambda _self: None
    ParatranzConfig.create_or_load = lambda: ParatranzConfig(
        environment={}, credential_store=UnavailableCredentialStore()
    )
    LLMConfig.load_from_file = lambda **_: LLMConfig()
    app.build_runtime = lambda _config: build_runtime({
        "persistence_v2_root": root / "projects",
        "ui_config_path": root / "config.ini",
        "translation_memory_root": root / "dictionary",
    })
    timer = QTimer()
    timer.timeout.connect(lambda: application.quit() if (root / "stop").exists() else None)
    timer.start(50)
    QTimer.singleShot(60_000, application.quit)
    sys.argv = ["transbridge", "gui"]
    runpy.run_module("transbridge.cli", run_name="__main__")


def _main(root, namespace, *args):
    from transbridge.sdk import _discovery, _startup

    _discovery._local_data = lambda: root / "local"
    _startup._PREFIX = rf"Local\TransBridge.Test.{namespace}"
    os.environ.update(LOCALAPPDATA=str(root / "local"), APPDATA=str(root / "roaming"))
    socket.getaddrinfo = socket.socket.connect = _offline
    if args == ("gui",):
        os.chdir(root)
        try:
            _gui(root)
        except Exception:
            (root / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
        finally:
            (root / f"exit-{os.getpid()}").touch()
        return
    # Keep CreateProcess and the real GUI entry point. Install test paths in the child
    # before it constructs any services or publishes a discovery record.
    program, *flags = _startup._gui_command()
    assert flags == ["-I", "-m", "transbridge.cli", "gui"]
    _startup._gui_command = lambda: [program, "-I", __file__, str(root), namespace, "gui"]
    sys.argv = ["transbridge.sdk", *args]
    runpy.run_module("transbridge.sdk", run_name="__main__")


if __name__ == "__main__":
    _main(Path(sys.argv[1]), *sys.argv[2:])
