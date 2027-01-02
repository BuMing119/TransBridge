"""Private processes for the Windows cold-start test. Never discover an existing user window."""

import faulthandler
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
    from transbridge.ui.coordinators import agent_workspace, project_coordinator
    from transbridge.ui.shell.window_lifecycle import WindowLifecycle

    (root / f"started-{os.getpid()}").touch()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    application = QApplication([])
    paths.default_data_path = lambda: root / "settings"
    agent_workspace.documents_directory = lambda: root / "Documents"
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

    def request_exit():
        if not (root / "stop").exists():
            return
        # Submit one close request. Qt can keep pumping events while the window drains workers.
        timer.stop()
        faulthandler.dump_traceback_later(6, file=diagnostics)
        application.quit()

    timer = QTimer()
    timer.timeout.connect(request_exit)
    timer.start(50)
    QTimer.singleShot(60_000, application.quit)
    sys.argv = ["transbridge", "gui"]
    with (root / f"shutdown-{os.getpid()}.log").open("w") as diagnostics:
        try:
            runpy.run_module("transbridge.cli", run_name="__main__")
        finally:
            faulthandler.cancel_dump_traceback_later()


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
