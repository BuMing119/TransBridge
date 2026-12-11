"""MainWindow composition ports used by background save test hosts."""

from types import SimpleNamespace

from transbridge.ui.main_window import MainWindow


class SaveWindowHost(SimpleNamespace):
    """Use the shell's real composition ports in lightweight save tests."""

    context = MainWindow.context
    workbench = MainWindow.workbench
    foreground_worker = MainWindow.foreground_worker
    project_open_worker = MainWindow.project_open_worker
    save_worker = MainWindow.save_worker
    workers = MainWindow.workers
    close_pending = MainWindow.close_pending
